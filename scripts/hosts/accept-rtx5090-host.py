#!/usr/bin/env python3
"""WSL-side bounded acceptance window with an independent restoration watchdog.

All durable state is private to --workspace. Restoration is lock-protected and
safe to invoke independently of route success: begin makes every change under the
same lock, and no action changes the host before begin or after a recorded
restoration. --dry-run has no effects.
"""
import argparse
import base64
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def write_atomic(path, text):
    """Restoration parses these records back: write the whole text beside ``path``, then swap it
    in, so a failed or interrupted write leaves the previous file and no temporary."""
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.partial')
    try:
        with temporary.open('x') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def free_space_record(path, minimum_free_gib):
    """Measure the containing filesystem even before a private directory exists."""
    path = Path(path)
    while not path.exists():
        path = path.parent
    free = shutil.disk_usage(path).free
    minimum = minimum_free_gib * 1024 ** 3
    if free < minimum:
        raise RuntimeError(f'insufficient free space: {free} bytes available; {minimum} required')
    return {'utc': now(), 'free_bytes': free, 'minimum_free_bytes': minimum}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def documented_host_names(release, artifact_name='qwen3_8_27b.ninfer'):
    """Checkpoint directory and model file that docs/QUICKSTART.md section 3 creates for a release.

    v0.17 and later isolate the host store by product release; v0.13-v0.16 retain their
    historical shared name. The container mount target is a separate profile binding.
    tests/test_stock_client_harness.py binds this to the current guide."""
    major, minor, patch = (int(part) for part in release.removeprefix('v').split('.'))
    if (major, minor) >= (0, 17):
        suffix = f'v{major}{minor:02d}' + (f'-{patch}' if patch else '')
        return 'checkpoints-' + suffix, ('qwen3_8_27b-v3.ninfer'
                                         if artifact_name == 'qwen3_8_27b.ninfer' else artifact_name)
    if (major, minor) >= (0, 13):
        return 'checkpoints-v013', 'qwen3_8_27b-v3.ninfer'
    return 'checkpoints', 'qwen3_8_27b.ninfer'


def install_linux_client(distribution, asset, home):
    assert distribution['distribution_kind'] == 'upstream-release', 'stock upstream client required'
    asset_sha256 = digest(asset)
    assert asset_sha256 == distribution['asset_sha256'], 'published client asset checksum mismatch'
    # Linux has no fenced install block: use the guide's pinned raw binary URL and hash.
    assert asset_sha256 == distribution['binary_sha256'], 'upstream client asset is not the expected binary'
    launcher = home / '.local/bin/omp'
    launcher.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(asset, launcher)
    launcher.chmod(0o755)
    assert digest(launcher) == distribution['binary_sha256'], 'installed client binary checksum mismatch'
    return {'method': 'documented-url-and-sha256', 'fenced_block': False,
            'asset_url': distribution['asset_url'], 'asset_sha256': asset_sha256,
            'binary_sha256': digest(launcher), 'mode': '0755'}


def windows_environment(probe, runtime=Path('/run/WSL')):
    """Environment that starts Windows processes through a live WSL interop relay.

    A distro first started by a boot-time S4U task keeps a root relay that cannot start Windows
    processes (microsoft/WSL#8643; a boot-time supervisor can start it that way after every boot),
    and a process outside every wsl.exe session - an sshd child, the detached watchdog - falls
    back to that relay: each call fails "Invalid argument". v0.9.0's first RTX 5090 window
    restored production and then lost its hold release to it. Use this process's own relay when
    it is live, else the newest session relay that starts the probe."""
    own = os.environ.get('WSL_INTEROP')
    relays = sorted(runtime.glob('*_interop'), key=lambda path: path.lstat().st_mtime, reverse=True)
    candidates = ([own] if own else []) + [str(path) for path in relays if str(path) != own]
    for relay in candidates:
        environment = dict(os.environ, WSL_INTEROP=relay)
        try:
            probed = subprocess.run([str(probe), '/c', 'exit 0'], env=environment, capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probed.returncode == 0:
            return environment
    raise RuntimeError('no WSL interop relay starts a Windows process; tried: ' + (', '.join(candidates) or 'none'))


def probe_selector(model_id):
    """The Linux structured client's selector for the probe: the provider its fragment declares (its key
    file is ninfer-beta.key) and the model the driver takes from the candidate's documented provider
    step. The probe assumes no lane, so neither may come from a default (omp-ninfer#98)."""
    return ['--provider', 'ninfer-beta', '--model', 'ninfer-beta/' + model_id]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--action', required=True, choices=('space', 'preflight', 'begin', 'restore', 'watchdog', 'host-route', 'setup', 'identity', 'linux-live', 'linux-outage', 'beta-start', 'beta-stop'))
    for name in ('workspace', 'release', 'candidate', 'windows-workspace', 'production-image'):
        p.add_argument('--' + name, required=True)
    p.add_argument('--production', default='ninfer-5090-v070p')
    p.add_argument('--window-dir', required=True, help='Private directory containing the host window.sh')
    p.add_argument('--restore-after-seconds', type=int, default=3000, help='Independent watchdog delay; reserve restoration time inside the total envelope')
    p.add_argument('--minimum-free-gib', type=int, default=60)
    p.add_argument('--model-id', help="Model the Linux structured client requests, from the candidate's documented provider step; required by the actions that start the client probe")
    p.add_argument('--dry-run', action='store_true')
    a = p.parse_args()
    if not 1 <= a.minimum_free_gib <= 1048576:
        p.error('--minimum-free-gib must be between 1 and 1048576')
    if a.action in ('preflight', 'linux-live', 'linux-outage') and not a.model_id:
        p.error('--action ' + a.action + ' starts the client probe and requires --model-id')
    if a.dry_run:
        print(json.dumps({'status': 'dry-run', 'action': a.action, 'effects': 'none',
                          'client_install': {'profile': 'linux-docker-local', 'method': 'documented-url-and-sha256',
                                             'fenced_block': False, 'launcher': '$HOME/.local/bin/omp', 'mode': '0755'},
                          'restoration': ['remove beta', 'window.sh restore', 'WSL and Windows health', 'original key and checkout', 'own hold only']}))
        return
    if a.action == 'preflight':
        # Restoration must be able to release the Windows hold before any host preparation.
        windows_environment('/mnt/c/Windows/System32/cmd.exe')
    root = Path(a.workspace).expanduser().resolve()
    home = Path.home()
    clone = root / 'candidate'
    checkout = home / 'omp-ninfer'
    key = home / '.config/omp-ninfer/api-key'
    logs = home / '.local/state/omp-ninfer'
    checkpoint_directory, _ = documented_host_names(a.release)
    checkpoints = home / '.local/share/omp-ninfer' / checkpoint_directory
    def pin_helper():
        manifest_path = clone / 'releases' / a.release / 'manifest.json'
        if not manifest_path.is_file() or 'spec_cost_table' not in json.loads(manifest_path.read_bytes()):
            return None
        scripts = clone / 'scripts'
        for name in ('runtime_spec_cost.py', 'spec_cost_pins.py'):
            if not (scripts / name).is_file():
                raise ValueError(f'candidate release requests a spec cost table, but its checkout lacks scripts/{name}')
        return scripts / 'runtime_spec_cost.py'

    def window_directories():
        directories = [('logs', logs), ('checkpoints', checkpoints)]
        if (helper := pin_helper()) is not None:
            sys.path.insert(0, str(helper.parent))
            from runtime_spec_cost import staging_directory
            directories.append(('spec-cost', staging_directory(checkpoints)))
        return directories

    def candidate_model():
        manifest = json.loads((clone / 'releases' / a.release / 'manifest.json').read_text(encoding='utf-8'))
        _, name = documented_host_names(a.release, manifest['components']['model']['artifact_name'])
        return home / '.local/share/omp-ninfer' / name
    os.environ['PATH'] = '/usr/bin:/bin:/usr/local/bin:/usr/lib/wsl/lib:' + os.environ.get('PATH', '')
    def save(name, value):
        write_atomic(root / name, json.dumps(value, indent=2) + '\n')
    def run(argv, timeout=60, env=None):
        # Children never read this script's stdin: run over ssh, it is the operator's terminal,
        # which never ends, and a client that inherits it waits for it before it starts.
        r = subprocess.run([str(s) for s in argv], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="strict", timeout=timeout, env=env)
        if r.returncode:
            raise RuntimeError('command failed: ' + str(argv[0]) + ' (exit ' + str(r.returncode) + '): ' + r.stderr[-1200:])
        return r.stdout.strip()
    def logged(name, argv, timeout, env=None):
        with (root / name).open('w', encoding='utf-8') as log:
            r = subprocess.run([str(s) for s in argv], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, env=env)
        assert r.returncode == 0, name + ' failed: exit ' + str(r.returncode)
    def inspect(name):
        return json.loads(run(['docker', 'inspect', '--format', '{{json .}}', name]))
    def health(port):
        with urllib.request.urlopen('http://127.0.0.1:' + str(port) + '/health', timeout=10) as r:
            assert r.status == 200
            return json.load(r)
    def ps(action):
        quote = lambda s: "'" + str(s).replace("'", "''") + "'"
        text = "& ([scriptblock]::Create([IO.File]::ReadAllText(" + quote(a.windows_workspace + '\\accept-windows-client.ps1') + "))) -Action " + action + " -Workspace " + quote(a.windows_workspace) + " -Release " + quote(a.release) + " -Candidate " + quote(a.candidate)
        environment = windows_environment('/mnt/c/Windows/System32/cmd.exe')
        return run(['/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', base64.b64encode(text.encode('utf-16le')).decode()], 90, environment)
    def baseline():
        d = inspect(a.production)
        assert d['Config']['Image'] == a.production_image and d['State']['Running'] and d['HostConfig']['RestartPolicy']['Name'] == 'unless-stopped', 'production baseline changed'
        assert health(18088)['status'] == 'ok'
        assert run(['git', '-C', checkout, 'status', '--porcelain']) == '', 'original checkout dirty'
        assert not subprocess.run(['docker', 'inspect', 'omp-ninfer-beta'], capture_output=True).returncode == 0, 'beta container already exists'
        routes = window_directories()
        for label, path in routes:
            if label == 'spec-cost':
                pin_source = path.resolve()
                for mount in d['Mounts']:
                    source = Path(mount['Source']).resolve()
                    assert not (source.is_relative_to(pin_source) or pin_source.is_relative_to(source)), \
                        'candidate pin directory overlaps an active production mount'
        directories = {}
        for path in (key.parent, home / '.local/share/omp-ninfer', logs.parent.parent, logs.parent,
                     *(path for _, path in routes)):
            try:
                metadata = path.stat()
            except FileNotFoundError:
                directories[str(path)] = {'exists': False}
            else:
                directories[str(path)] = {'exists': True, 'mode': metadata.st_mode & 0o777,
                                          'atime_ns': metadata.st_atime_ns, 'mtime_ns': metadata.st_mtime_ns}
        return {'started_utc': now(), 'checkout': run(['git', '-C', checkout, 'rev-parse', 'HEAD']), 'branch': run(['git', '-C', checkout, 'rev-parse', '--abbrev-ref', 'HEAD']),
                'production_image': d['Config']['Image'], 'production_image_id': d['Image'], 'restart': d['HostConfig']['RestartPolicy']['Name'],
                'mounts': d['Mounts'], 'health': health(18088), 'key_sha256': digest(key),
                'directories': directories}
    locked = False
    @contextlib.contextmanager
    def restore_lock():
        # Restoration and every window change take this lock, so neither runs inside the other:
        # a restoration that starts during begin (the watchdog at its deadline, or the driver's
        # restore after its begin call timed out) waits, then undoes all of begin. Reentrant in
        # this process: begin's failure path restores under the lock begin already holds, where
        # a second flock on a new descriptor would deadlock.
        nonlocal locked
        if locked:
            yield
            return
        with (root / 'restore.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            locked = True
            try:
                yield
            finally:
                locked = False
    def require_open_window():
        # Only a later restoration undoes a change: none follows a change made before begin, and
        # every restoration after the recorded one is a no-op. Checked under the lock, so it never
        # passes while a restoration runs; an action already running when one starts is not stopped.
        with restore_lock():
            assert (root / 'baseline.json').exists(), 'window not begun; host unchanged'
            assert not (root / 'restoration.json').exists(), 'window already restored; host unchanged'
    def restore():
        with restore_lock():
            if (root / 'restoration.json').exists():
                previous = json.loads((root / 'restoration.json').read_text(encoding="utf-8"))
                assert not previous.get('retained_window_created_parents'), 'window-created parents retained; restoration proof failed'
                return
            if not (root / 'baseline.json').exists():
                baseline()
                ps('Release')
                save('restoration.json', {'completed_utc': now(), 'production_untouched': True, 'own_hold_released': True})
                return
            b = json.loads((root / 'baseline.json').read_text(encoding="utf-8"))
            result = {'started_utc': now()}
            subprocess.run(['docker', 'rm', '-f', 'omp-ninfer-beta'], capture_output=True, timeout=120)
            d = inspect(a.production)
            already_healthy = False
            if d['State']['Running'] and d['Config']['Image'] == b['production_image'] and d['HostConfig']['RestartPolicy']['Name'] == 'unless-stopped':
                try:
                    already_healthy = health(18088).get('status') == 'ok'
                except Exception:
                    pass
            if not already_healthy:
                logged('production-restore.log', ['bash', Path(a.window_dir) / 'window.sh', 'restore'], 480)
            for _ in range(60):
                try:
                    if health(18088).get('status') == 'ok':
                        break
                except Exception:
                    pass
                time.sleep(2)
            d = inspect(a.production)
            result.update({'health': health(18088), 'image': d['Config']['Image'], 'same_image': d['Config']['Image'] == b['production_image'] and d['Image'] == b['production_image_id'],
                           'restart': d['HostConfig']['RestartPolicy']['Name'], 'running': d['State']['Running'], 'mounts': d['Mounts'], 'checkpoint_mount_retained': sorted(d['Mounts'], key=lambda v: v['Destination']) == sorted(b['mounts'], key=lambda v: v['Destination'])})
            assert result['same_image'] and result['running'] and result['restart'] == 'unless-stopped' and result['health']['status'] == 'ok' and result['checkpoint_mount_retained'], 'production restoration proof failed'
            # Rename original directories back intact. New route state remains private.
            for label, path in window_directories():
                original = root / ('original-' + label)
                if original.exists():
                    if path.exists():
                        path.rename(root / ('window-' + label))
                    original.rename(path)
                elif not b['directories'][str(path)]['exists'] and path.exists():
                    path.rename(root / ('window-' + label))
            if (root / 'original-api-key').exists():
                if key.exists():
                    key.unlink()
                (root / 'original-api-key').rename(key)
            result['documented_key_restored'] = digest(key) == b['key_sha256']
            target = b['checkout'] if b['branch'] == 'HEAD' else b['branch']
            run(['git', '-C', checkout, 'checkout', '-q', target])
            result['checkout'] = run(['git', '-C', checkout, 'rev-parse', 'HEAD'])
            result['branch'] = run(['git', '-C', checkout, 'rev-parse', '--abbrev-ref', 'HEAD'])
            result['checkout_restored'] = result['checkout'] == b['checkout'] and result['branch'] == b['branch'] and run(['git', '-C', checkout, 'status', '--porcelain']) == ''
            retained_parents = []
            for path, metadata in sorted(b['directories'].items(), key=lambda v: len(Path(v[0]).parts), reverse=True):
                if metadata['exists']:
                    os.chmod(path, metadata['mode'])
                    os.utime(path, ns=(metadata['atime_ns'], metadata['mtime_ns']))
                elif Path(path).exists():
                    # Only an empty window-created parent may be removed; never recurse
                    # into state another owner added during the window.
                    try:
                        Path(path).rmdir()
                    except OSError:
                        retained_parents.append(path)
            result['retained_window_created_parents'] = retained_parents
            result['documented_directories_restored'] = not retained_parents
            assert result['documented_key_restored'] and result['checkout_restored']
            result['beta_absent'] = subprocess.run(['docker', 'inspect', 'omp-ninfer-beta'], capture_output=True).returncode != 0
            assert result['beta_absent']
            result['windows_release'] = ps('Release')
            result['completed_utc'] = now()
            result['window_seconds'] = round(time.time() - b['start_epoch'], 3)
            save('restoration.json', result)
            assert result['documented_directories_restored'], 'window-created parents retained; restoration proof failed'
    env = dict(os.environ, DOCKER_CONFIG=str(root / 'anonymous-docker'))
    def check_free_space():
        # Docker's writable layers may be on a different filesystem from the WSL
        # workspace and bind-mounted checkpoint store. Read its existing container,
        # without creating a container or pulling an image to perform the check.
        volumes = {name: free_space_record(path, a.minimum_free_gib)
                   for name, path in (('workspace', root), ('checkpoints', checkpoints))}
        docker_command = ['docker', 'exec', a.production, 'df', '-Pk', '/']
        try:
            free = int(run(docker_command).splitlines()[-1].split()[3]) * 1024
        except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, IndexError) as exc:
            raise RuntimeError('free-space measurement failed: ' + ' '.join(docker_command)) from exc
        minimum = a.minimum_free_gib * 1024 ** 3
        if free < minimum:
            raise RuntimeError(f'insufficient Docker free space: {free} bytes available; {minimum} required')
        volumes['docker'] = {'utc': now(), 'free_bytes': free, 'minimum_free_bytes': minimum}
        return volumes
    space = check_free_space() if a.action in ('space', 'preflight') else None
    if a.action == 'space':
        print(json.dumps({'action': a.action, 'status': 'passed', 'free_space': space}))
        return
    if a.action == 'preflight':
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        save('free-space-preflight.json', space)
        if not clone.exists():
            run(['git', 'clone', '-q', 'https://github.com/alphastorm/omp-ninfer.git', clone], 180)
            run(['git', '-C', clone, 'checkout', '-q', a.candidate])
        assert run(['git', '-C', clone, 'rev-parse', 'HEAD']) == a.candidate and not run(['git', '-C', clone, 'status', '--porcelain'])
        logged('candidate-verification.log', [sys.executable, clone / 'scripts/verify_release.py', '--release', a.release, '--require-installable'], 120)
        bundle = root / 'host-bundle'
        if not bundle.exists():
            run([sys.executable, clone / 'scripts/documented_route.py', 'bundle', '--lane', 'rtx5090-container-host', '--output', bundle])
        comp = json.loads((clone / 'compatibility.json').read_text(encoding="utf-8"))
        profile = next(v for v in comp['profiles'] if v['id'] == 'linux-docker-local')
        runtime, dist = profile['runtime'], profile['client_distribution']
        dockerconfig = root / 'anonymous-docker'
        dockerconfig.mkdir(exist_ok=True)
        assert not list(dockerconfig.iterdir()), 'anonymous Docker configuration is not empty'
        logged('anonymous-runtime-pull.log', ['docker', 'pull', runtime['image_reference']], 600, env)
        image = inspect(runtime['image_reference'])
        model = candidate_model()
        assert model.stat().st_size == runtime['model_bytes'] and digest(model) == runtime['model_sha256']
        asset = root / dist['asset_url'].rsplit('/', 1)[-1]
        if not asset.exists():
            run(['curl', '--fail', '--location', '--silent', '--show-error', '--output', asset, dist['asset_url']], 300)
        linuxhome = root / 'linux-home'
        linuxhome.mkdir(exist_ok=True)
        clientenv = dict(os.environ, HOME=str(linuxhome), XDG_DATA_HOME=str(linuxhome / '.local/share'), XDG_CONFIG_HOME=str(linuxhome / '.config'), XDG_BIN_HOME=str(linuxhome / '.local/bin'))
        launcher = linuxhome / '.local/bin/omp'
        installation = install_linux_client(dist, asset, linuxhome)
        logged('linux-preflight.log', [sys.executable, root / 'omp-client-probe.py', '--release', a.release, '--candidate', a.candidate, '--phase', 'preflight', '--output', root / 'linux-structured', '--binary', launcher, '--clone', clone, '--platform', 'linux-x64-wsl2', '--profile', 'linux-docker-local', *probe_selector(a.model_id)], 90, clientenv)
        save('host-preflight.json', {'status': 'passed', 'completed_utc': now(), 'baseline': baseline(), 'runtime_image': runtime['image_reference'], 'runtime_repo_digests': image['RepoDigests'], 'model_sha256': digest(model), 'client_install': installation, 'client_asset_sha256': installation['asset_sha256'], 'client_binary_sha256': installation['binary_sha256'], 'wsl_environment_preserved': True, 'windows_interop_started_process': True})
    elif a.action == 'begin':
        # Baseline, watchdog and every host change, through stopped production, under the lock.
        with restore_lock():
            assert not (root / 'baseline.json').exists(), 'window already attempted; no implicit retry'
            assert not (root / 'restoration.json').exists(), 'window already restored; host unchanged'
            assert 0 < a.restore_after_seconds <= 3000
            save('free-space-begin.json', check_free_space())
            b = baseline(); b['start_epoch'] = time.time(); b['restore_deadline_epoch'] = time.time() + a.restore_after_seconds
            save('baseline.json', b)
            with (root / 'watchdog.log').open('w', encoding='utf-8') as log:
                command = [sys.executable, __file__, *sys.argv[1:]]
                command[command.index('begin')] = 'watchdog'
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            save('watchdog.json', {'pid': process.pid, 'restore_deadline_epoch': b['restore_deadline_epoch']})
            try:
                key.rename(root / 'original-api-key')
                for label, path in window_directories():
                    if b['directories'][str(path)]['exists']:
                        path.rename(root / ('original-' + label))
                    path.mkdir(mode=0o700, parents=True)
                run(['git', '-C', checkout, 'fetch', '-q', str(clone), a.candidate], 90)
                run(['git', '-C', checkout, 'checkout', '-q', '--detach', a.candidate])
                logged('stop-production.log', ['bash', Path(a.window_dir) / 'window.sh', 'stop-production'], 180)
            except BaseException:
                restore()
                raise
    elif a.action == 'watchdog':
        b = json.loads((root / 'baseline.json').read_text(encoding="utf-8"))
        while time.time() < b['restore_deadline_epoch']:
            if (root / 'restoration.json').exists():
                return
            time.sleep(5)
        restore()
    elif a.action == 'restore':
        restore()
    elif a.action == 'host-route':
        require_open_window()
        logged('host-route.log', ['bash', clone / 'scripts/hosts/run-documented-route.sh', root / 'host-bundle', clone, root / 'host-route.json'], 1200, env)
    elif a.action == 'setup':
        # Explicit completion-window setup, not another documented-route acceptance.
        # Reuse the original documented key only inside this same trusted host boundary.
        require_open_window()
        shutil.copy2(root / 'original-api-key', key)
        logged('beta-setup.log', [clone / 'examples/manual-tunnel/start-ninfer.sh',
               '--model', candidate_model(),
               '--api-key-file', key, '--log-dir', logs, '--checkpoint-dir', checkpoints], 1200, env)
        save('setup.json', {'status': 'passed', 'kind': 'published launcher setup; no route runner invoked', 'candidate': a.candidate, 'completed_utc': now()})
    elif a.action == 'identity':
        d = inspect('omp-ninfer-beta')
        image = inspect(d['Image'])
        binary = run(['docker', 'exec', 'omp-ninfer-beta', 'sha256sum', '/usr/local/bin/ninfer-serve']).split()[0]
        request = urllib.request.Request('http://127.0.0.1:18089/v1/ninfer/status', headers={'Authorization': 'Bearer ' + key.read_text(encoding="utf-8").strip()})
        with urllib.request.urlopen(request, timeout=15) as r:
            status = json.load(r)
        save('runtime-observed.json', {'timestamp': now(), 'configured_image': d['Config']['Image'], 'repo_digests': image['RepoDigests'], 'image_id': d['Image'], 'binary_sha256': binary, 'served': status})
    elif a.action in ('beta-start', 'beta-stop'):
        require_open_window()
        helper = pin_helper() if a.action == 'beta-start' else None
        run(['docker', 'start' if a.action == 'beta-start' else 'stop', 'omp-ninfer-beta'], 150)
        if a.action == 'beta-start':
            for _ in range(150):
                try:
                    if health(18089).get('status') == 'ok':
                        break
                except Exception:
                    pass
                time.sleep(2)
            assert health(18089)['status'] == 'ok'
            if helper is not None:
                logged('beta-restart-pin.log', [sys.executable, helper, 'check-route', '--release', a.release,
                       clone, 'http://127.0.0.1:18089/v1/ninfer/status', key], 30)
    else:
        linuxhome = root / 'linux-home'
        agent = linuxhome / '.omp/agent'
        agent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not (agent / 'models.yml').exists():
            shutil.copyfile(clone / 'examples/manual-tunnel/models.fragment.yml', agent / 'models.yml')
            shutil.copyfile(clone / 'examples/manual-tunnel/fail-closed.yml', agent / 'config.yml')
            shutil.copyfile(key, agent / 'ninfer-beta.key')
            os.chmod(agent / 'ninfer-beta.key', 0o600)
        clientenv = dict(os.environ, HOME=str(linuxhome), XDG_DATA_HOME=str(linuxhome / '.local/share'), XDG_CONFIG_HOME=str(linuxhome / '.config'), XDG_BIN_HOME=str(linuxhome / '.local/bin'))
        phase = 'live' if a.action == 'linux-live' else 'outage'
        logged('linux-' + phase + '.log', [sys.executable, root / 'omp-client-probe.py', '--release', a.release, '--candidate', a.candidate, '--phase', phase, '--output', root / 'linux-structured', '--binary', linuxhome / '.local/bin/omp', '--clone', clone, '--platform', 'linux-x64-wsl2', '--profile', 'linux-docker-local', '--key-file', agent / 'ninfer-beta.key', *probe_selector(a.model_id)], 850, clientenv)
    print(json.dumps({'action': a.action, 'status': 'passed', 'workspace': str(root)}))


if __name__ == '__main__':
    main()
