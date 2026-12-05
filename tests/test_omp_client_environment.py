"""Removal is gated by the owned worker or an actual sharing violation, not a timer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import omp_client_environment as client


class ProofHomeTests(unittest.TestCase):
    def setUp(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.home = Path(parent.name) / "proof"
        self.home.mkdir()
        self.file = self.home / "open-file"
        self.file.touch()
        self.locked = PermissionError(13, "sharing violation", str(self.file))
        self.locked.winerror = 32

    def cleanup(self, timeout=60):
        client._remove_client_home(self.home, "omp", "omp/19.4.4", timeout)

    def test_inherited_daemon_and_app_roots_do_not_escape_the_home(self):
        overrides = {key: "outside" for key in ("OMP_DAEMON_DIR", "OMP_DAEMON_TCP", "PI_CONFIG_DIR",
                    "PI_CODING_AGENT_DIR", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")}
        with patch.dict(os.environ, overrides):
            env = client.client_environment("omp/19.4.4", self.home)
            self.assertFalse(env.keys() & overrides.keys())
            self.assertEqual(env["USERPROFILE"], env["HOME"])
            self.assertEqual(env["HOME"], str(self.home))

    def test_removal_retries_sharing_violations_until_the_tree_is_gone(self):
        real_remove = shutil.rmtree
        failures = [self.locked, self.locked]
        def remove(path):
            if failures:
                raise failures.pop()
            return real_remove(path)
        with patch.object(shutil, "rmtree", remove), patch.object(client.time, "sleep"):
            self.cleanup()
        self.assertFalse(self.home.exists())

    def test_timeout_identifies_locked_file_and_retains_home(self):
        with patch.object(shutil, "rmtree", side_effect=self.locked), \
             patch.object(client, "_windows_blockers", return_value=""), \
             self.assertRaisesRegex(TimeoutError, "cleanup blocked: .*open-file.*retained"):
            self.cleanup(timeout=0)
        self.assertTrue(self.file.exists())

    def test_permission_denial_is_not_a_transient_lock(self):
        with patch.object(shutil, "rmtree", side_effect=PermissionError("access denied")), \
             self.assertRaisesRegex(PermissionError, "access denied"):
            self.cleanup(timeout=0)

    def test_live_daemon_is_not_killed_or_unlinked_on_timeout(self):
        runtime = self.home / ".omp/run/daemon"
        runtime.mkdir(parents=True)
        (runtime / "daemon.db").touch()
        with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as child:
            try:
                board = subprocess.CompletedProcess([], 0, json.dumps({"daemon": {"pid": child.pid}}))
                with patch.object(subprocess, "run", return_value=board), \
                     self.assertRaisesRegex(TimeoutError, f"daemon PID {child.pid} still holds"):
                    self.cleanup(timeout=0)
                self.assertIsNone(child.poll())
                self.assertTrue(self.file.exists())
            finally:
                child.stdin.write(b"\n")
                child.stdin.close()

    @unittest.skipUnless(os.name == "nt", "POSIX can remove an open file")
    def test_real_open_file_blocks_until_child_exits(self):
        script = "import sys; f=open(sys.argv[1], 'rb'); print('open', flush=True); sys.stdin.read()"
        with subprocess.Popen([sys.executable, "-c", script, str(self.file)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), b"open")
                # The child cannot exit before we have actually hit the Windows sharing
                # violation. Release it then, independent of the test runner's speed.
                real_remove = shutil.rmtree
                def remove(path):
                    try:
                        real_remove(path)
                    except OSError as error:
                        self.assertEqual(error.winerror, 32)
                        child.stdin.close()
                        raise
                with patch.object(shutil, "rmtree", remove):
                    self.cleanup(timeout=10)
                self.assertTrue(child.stdin.closed)
                self.assertFalse(self.home.exists())
            finally:
                child.stdin.close()
