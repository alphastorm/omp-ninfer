# Releases

Oh My Pi (coding-agent client) connects through OMP NInfer (qualified appliance and release layer)
to NInfer (inference engine) serving Qwen3.8 27B (served model). OMP NInfer versions the integrated
product; component repositories keep their own versions and tags, and the product manifest binds
the exact combination.

**On this page:** [Current release](#current-release) ·
[Upgrading from the previous release](#upgrading-from-the-previous-release) ·
[Channels](#channels) · [How a release is cut](#how-a-release-is-cut) ·
[Release records](#release-records)

## Current release

`v0.21.0` (published 2026-12-05) is the GitHub `Latest` public release, superseding `v0.20.0`
(2026-11-17).

- **Client:** Updates unmodified stock Oh My Pi from `18.20.2` to `19.4.4` on macOS arm64 (preview),
  Windows x64, and Linux x64 under WSL2
  ([client upgrade review](measurements/2026-12-05-omp-1944-client-upgrade-review.json)). Shared
  cross-process client request limits (`providers.maxInFlightRequests`) require a reachable stock
  OMP daemon; without it, each client process enforces the configured limit on its own, as `18.20.2`
  always did. System instructions and the advertised `read` tool changed.
- **Runtimes, model, and serving configurations:** All three GPU runtimes (`v0.7.0-qwen38-5090-beta.9`,
  `v0.8.0-qwen38-4090-beta.5`, and `v0.8.0-qwen38-3090-beta.5`, all from NInfer source `ca4c3917`),
  the shared Qwen3.8 27B model container v3 (`81f924d4`), and their serving configurations and
  reviewed client fragments carry unchanged from the previous release. This release makes no new
  runtime performance, quality, or durability measurement claim.
- **Checkpoint stores:** On RTX 5090, `v0.21.0` uses isolated host store `checkpoints-v021` mounted
  at `/checkpoints-v013`; keep `checkpoints-v020` and older stores untouched for rollback. Native
  Windows lanes keep their existing `beta.5` installations and checkpoint roots with no migration.

Every documented route and both native Windows public installs passed acceptance on the published
components ([documented-route acceptance](../releases/v0.21.0/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.21.0/acceptance/composed-external-installation.json),
[RTX 4090 public install](../releases/v0.21.0/acceptance/rtx4090-public-install.json),
[RTX 3090 public install](../releases/v0.21.0/acceptance/rtx3090-public-install.json)).

[Download `v0.21.0`](https://github.com/alphastorm/omp-ninfer/releases/tag/v0.21.0) ·
[Release notes](../releases/v0.21.0/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.21.0/manifest.json) · [Current release facts](FACTS.md#current-release) ·
[Changelog](../CHANGELOG.md)

## Upgrading from the previous release

Upgrade from `v0.20.0` to `v0.21.0` by updating the pieces you run:

1. **Tag and verification.** Clone tag `v0.21.0` and run
   `python3 scripts/verify_release.py --require-ready` (`py -3 scripts\verify_release.py --require-ready`
   on Windows). Install only from a tag that passes.
2. **Client.** Keep a copy of your installed `18.20.2` binary (Windows `omp.exe`, macOS and Linux
   `omp`) so rollback does not depend on re-downloading it. Verify the stock `19.4.4` binary's
   SHA-256 against [`client-components.json`](../releases/v0.21.0/qualification/client-components.json)
   ([19.4.4 review](measurements/2026-12-05-omp-1944-client-upgrade-review.json)) before replacing
   it as [client setup](QUICKSTART.md#omp-18186-client) describes. Keep the reviewed model fragments
   and `fail-closed.yml`, clear `PI_OPENAI_STATEFUL`, and do not run `omp update`.
3. **RTX 5090 container.** Inside WSL2 on the host, stop the `v0.20.0` container with
   [`examples/manual-tunnel/stop-ninfer.sh`](../examples/manual-tunnel/stop-ninfer.sh) from your
   `v0.20.0` checkout. The container image (`v0.7.0-qwen38-5090-beta.9`, digest `dc89893b`) is
   unchanged. Create the `checkpoints-v021` host directory
   ([host preparation](QUICKSTART.md#3-prepare-the-model-and-key-on-the-inference-host)) and
   [start `v0.7.0-qwen38-5090-beta.9`](QUICKSTART.md#4-start-ninfer-on-the-inference-host) with
   [`examples/manual-tunnel/start-ninfer.sh`](../examples/manual-tunnel/start-ninfer.sh) from the
   `v0.21.0` checkout; keep `checkpoints-v020`, `checkpoints-v019`, `checkpoints-v018`,
   `checkpoints-v017`, `checkpoints-v013`, and the legacy `checkpoints` store untouched for
   rollback, and replay client transcripts rather than importing checkpoint generations into
   `checkpoints-v021`.
4. **RTX 4090 and RTX 3090.** Keep an existing matching `beta.5` installation, key, and checkpoint
   roots: there is no native runtime or store migration for this upgrade. For a clean setup, stop
   the other native lane on shared port `18082` and follow the
   [RTX 4090 route](QUICKSTART.md#native-windows-rtx-4090-release-lane) or
   [RTX 3090 route](QUICKSTART.md#native-windows-rtx-3090-release-lane). Rolling back only Oh My Pi
   does not require a native runtime rollback.
5. **Rollback.** On RTX 5090, stop the `v0.21.0` container with
   [`examples/manual-tunnel/stop-ninfer.sh`](../examples/manual-tunnel/stop-ninfer.sh) from your
   `v0.21.0` checkout first, then restart `v0.20.0` against `checkpoints-v020` using the
   [`v0.20.0` guide](https://github.com/alphastorm/omp-ninfer/blob/v0.20.0/docs/QUICKSTART.md), your
   saved `18.20.2` client binary, and your `v0.20.0` checkout. On native Windows, restoring only the
   saved `18.20.2` client binary requires no native runtime rollback.

Native owners staying on `v0.10.0` keep the
[`v0.10.0` guide](https://github.com/alphastorm/omp-ninfer/blob/v0.10.0/docs/QUICKSTART.md).

## Channels

| Channel | Meaning | Recorded baseline |
| --- | --- | --- |
| Public release | Published exact profiles with stated limitations and non-claims | `v0.21.0`, published 2026-12-05 (`Latest`); predecessor `v0.20.0` (2026-11-17) |

Prereleases never take GitHub `Latest`; `Latest` always points at the current public release.

## How a release is cut

The committed `releases/<version>/plan.json` declares the release identities, carried or re-cut
components, support posture and decisions. `scripts/release.py` validates the plan and creates
the ordered commits that advance the manifest from `draft` through `candidate` to `ready`.
Commit groups do not publish. The separate `cut` command defaults to a native component dry-run;
its explicit `--publish` requires founder authorization. Product publication remains a different
founder-run command. Maintainer terms are defined below and in the [glossary](FACTS.md#glossary):

1. [Release state transition](#release-state-transition) — `draft`, `candidate`, and `ready` rules.
2. [Candidate freeze](#candidate-freeze) — freeze client, runtime, model, and receipt bytes.
3. [Next native release sequencing](#next-native-release-sequencing) — native gates and SBOM.
4. [External-install acceptance](#external-install-acceptance) — clean client and route smoke.
5. [Cut procedure](#cut-procedure) — check the plan, run `candidate`, collect fresh acceptance,
   then run `finalize` through the [cut stages](#cut-stages).
6. [Release notes](#release-notes) — pin the client, cut native components,
   [add a lane](#adding-a-lane), and what notes may claim.
7. [After publication](#after-publication) — date the changelog, update the living pages, and
   append records on `main`.

## Release state transition

Each `releases/<version>/manifest.json` has three valid states:

### `draft`

- incomplete external artifact fields may be null;
- `publication.blockers` must be non-empty;
- installation scripts validate the static contract but refuse to start a release; and
- no README may describe it as installable.

### `candidate`

- every upstream OMP binary, NInfer OCI/SBOM, model, source, and configuration identity required
  for installation is immutable and published;
- the upstream OMP release provenance and per-platform binary hashes are verified by
  `scripts/verify_release.py`;
- `publication.blockers` remains non-empty and the qualification still records that external
  installation has not passed;
- `python3 scripts/verify_release.py --require-installable` passes; and
- maintainers may run the external-install acceptance from that exact commit, but no product tag
  or public-release readiness claim exists yet.

### `ready`

- exact upstream OMP release version, source commit, and per-platform binary URL/size/hash;
- digest-pinned NInfer OCI reference, manifest digest, SBOM URL/hash, source, and binary hash;
- exact Qwen artifact URL/revision/size/hash;
- qualification summary URL/hash matching checked-in bytes;
- external installation passed from public URLs on the supported topology;
- no remaining publication blockers;
- release-neutral wording in tracked Markdown outside `releases/` before the
  frozen candidate becomes a tag; and
- `python3 scripts/verify_release.py --require-ready` passes.

`--require-ready` rejects case-insensitive `unreleased`, `publication pending`,
`publication remains` or `ready candidate` on a line naming the selected product version
in every tracked Markdown file outside `releases/`, or in the quickstart's first blockquote
banner even without a version. It also rejects release work described as `pending`, in any
position, on such a line, anywhere in the quickstart's prose outside fenced code, and in any string
of the release's manifest, compatibility authority or qualification. The server's pending-request
timeout and the native build receipt's recorded `hardware-pending` state are product terms, not
release state.
Markdown errors name `file:line`; JSON errors name the field.
A version-and-scope banner such as v0.10.0's stays true before and after publication;
published evidence under `releases/` is not subject to this living-docs check.
The qualification's G4 review summary (`observed_gates.g4_review`, the release-review ledger) must
pin its ledger's bytes and restate the ledger's closed status and approval, and its
documented-route acceptance summary must restate the routes evidence the composition binds.
From v0.20.0, `--check-pins` also binds what the ledger says was reviewed: the product review
subject, and each later epoch's, must lie in this release's own history, from the commit that added
its plan through the route candidate, and an included runtime council or native component review
must name the source commit of a component the release ships.

From v0.20.0 the public ledger also changes what it carries. Reviewer prose stays in the private
review records, which the ledger binds by digest; each published finding keeps only its id,
severity and confidence, and the accountable lead's disposition rows explain it. `review_ledger.py`
refuses, rather than edits, operator-written text (scope sentence, closures, follow-up, disposition
rows and the composition review) when any word contains a slash, backslash, tilde, percent or
dollar sign, except links into the project's GitHub organization: write file and path references
as links or in words. The builder also refuses a review section whose selected reviewer result is
missing or whose review record, focused receipt or epoch record lacks a closed status, and an epoch
whose record names a different review than its directory.

`ready` means the package is technically cuttable. It does not grant authority to create repositories,
push commits/tags, upload images/assets, publish a GitHub release, or modify the Homebrew tap.
Authorization for those external effects remains separate and bounded.

## Candidate freeze

Before the final external-install smoke, freeze these bytes together:

1. upstream OMP release binaries for Windows x64, Linux x64 and macOS arm64;
2. NInfer OCI manifest and every referenced platform blob;
3. NInfer SBOM;
4. Qwen artifact revision;
5. profile JSON and fail-closed/provider fragments;
6. product qualification summary;
7. every declared native runtime package, source archive, SBOM, installer/controller, and
   qualification receipt; and
8. product manifest.

Changing executable code, the model, server arguments, OMP state semantics, transport, security
boundary, or support claim invalidates dependent evidence and requires a new candidate. Editing a
mutable tag or rebinding an old qualification to new bytes is prohibited.

Root `profiles/`, `compatibility.json`, and the generated public matrix (`docs/COMPATIBILITY.md`)
stay byte-identical until `rebind_release.py --stage lane` promotes the candidate's server shape and
per-lane protocol boundaries (`runtime_contracts`); the
[v0.13.0 migration](#v0130-server-shape-and-profile-migration) is the precedent.

## Next native release sequencing

Native Windows releases close shared native-Windows correctness before variant-specific builds or
GPU leases:

1. land checkpoint deletion, protected state, bearer-secret ACLs, GPU ownership, packaging, and
   receipt logic once on a shared native-Windows base branch;
2. freeze and independently review that source candidate before compiling, and close every P1/P2
   finding at source level;
3. run the shared failure matrix up front: cross-session LRU during DELETE, quota GC, NULL DACL,
   raced/precreated/reparse roots, retained-secret ACL after real upgrade/rollback, non-default state
   roots, malformed nvidia-smi output, and SPDX inclusion in SHA256SUMS;
4. make every generated fault harness enumerate its substituted components; security claims require
   exact shipped scripts and real Windows effective-access tests;
5. schema-validate qualification receipts and prove package, SPDX SBOM, scripts, checksums, and final
   sidecar form one closed identity set; and
6. only then derive 3090/4090 packages and run hardware once, in this order: neutral build, package
   and security verification, GPU protocol/restart/performance/OMP gates, then receipt-only closure
   review.

The sequence prevents shared correctness classes from being discovered after variant binaries and
hardware evidence are already frozen.

### Canonical native protocol evidence

A native lane's `releases/<version>/qualification/<lane>.json` is the
`ninfer_windows_release_qualification` receipt that the runtime fork's canonical orchestrator
(`tools/qualification/qualify_native.py`) stages from its own phase receipts. The release tree
copies it unchanged; nothing in this repository composes one. The orchestrator consumes the
runtime's actual `tools/smoke/agent_protocol.py` schema 2 product result, not an authored
per-check map. The raw `ninfer_agent_protocol_smoke` payload has `contract: product`,
`status_identity_verified: true`, `authenticated_session_identity: true`, reuse paths,
Responses lifecycle results and Chat/Responses structured-output results. It has no legacy
`identity`, `status` or `checks` fields.

Both normal and reduced-budget runs retain their actual phase receipts in `protocol` and
`protocol_under_pool_pressure`. Each wrapper keeps its real phase status, the evidence file hash
recorded when the phase ran and nested raw `.protocol`; the normal wrapper also retains observed
HTTP identity/runtime and GPU attestation. Nothing manufactures a status/check count inside the
canonical payload.

Same-session reuse must select `private_endpoint`, `private_input_replay` or `private_long_anchor`.
An isolated session must select `root` or `shared_stable_prefix`: that is a private-session
reuse miss, not a promise of zero public-prefix reuse. Both schema-output oracles, completed
Responses turns/forks, isolation HTTP statuses, parent deletion and surviving descendants must
pass; a passed phase label cannot hide a failed canonical result.

Schema 4 native configuration records shared `host_context_mib` / exact `host_context_bytes`,
extra `device_state_slots`, admission headroom and strict-origin policy. Pressure records its
actual smaller shared Host budget while retaining the profile's extra device slots; it does not
recreate `host_state_slots`, separate host-KV budgets or a fixed authored check count.
Native components from v0.7.0 must satisfy these protocol gates in `verify_release.py`.
Immutable older native receipts stay valid under their real older component tags, not by
relabeling their legacy fields as new-runtime evidence.

`verify_release.py` binds each lane receipt to its manifest row: source, server, configuration and
model identities; package filename, SHA-256 and size; SPDX and support-asset hashes; and the
dependency inventory and outer `SHA256SUMS` hashes, which receipts of v0.7.0 components always
record. A qualified receipt must pass every deterministic gate it records, and an evidence section
that records its own status must agree with its gate. v0.7.0 components record all eight gates:
protocol, pressure protocol, long session, persistence, rollback, state security, golden
equivalent and C1. Rollback is either `not_applicable` with zero directions for the first release
of a lineage, or passed in both directions through a named predecessor.

### Native dependency SBOM

For a new native package, generate the additional CycloneDX 1.5 JSON inventory with
`scripts/generate_native_sbom.py` before the component cut. Supply the unpacked package through
`--package-dir`, its build source tree through `--source-dir`, the exact `--source-commit`,
and `--vcpkg-lock`, `--cuda-inventory`, `--third-party-inventory` and `--output` files.
For the rebased native packages, also pass the actual `runtime-redist.json` through
`--runtime-inventory`; the native package wrapper requires this input.
The default manifest is the source tree's `vcpkg.json` (override: `--vcpkg-manifest`) and the
default runtime executable is `bin/ninfer-serve.exe` (override: `--runtime-binary`).

The resolved vcpkg lock input is a build-owner snapshot, not vcpkg's filesystem mutex file:
it records the manifest's `builtin-baseline` and a `packages` array containing each resolved
package's `name`, exact `version`, SPDX `license` expression, `dependencies` name array
(including transitive and build dependencies) and `dlls` array of the package-relative paths of
the DLLs the native package ships from that port (`[]` for a port that ships none). Collect
versions from the installed vcpkg tree, each port's DLLs from its installed file list
(`vcpkg_installed/vcpkg/info/<port>_<version>_<triplet>.list`) and licenses from the
corresponding pinned port metadata, rather than treating version constraints in the manifest as
installed versions. The CUDA input's `dlls` array records each package-relative
DLL `path`, exact `version` from its version metadata, and HTTPS `eula` URL. The vendored input's
`sources` array records every top-level `third_party/` directory's relative `path`, component
`name`, exact `version`, SPDX `license` expression and relative `license_file`. The generator's
help includes the input schemas; missing versions, licenses, files or dependency edges fail
instead of producing a partial inventory. Every DLL in the package must belong to exactly one
CUDA, runtime or vcpkg entry, and each vcpkg component lists its DLLs as nested `file`
components with their package path and SHA-256.

The runtime inventory records `dlls` entries with package `bin/` basenames, `component`
(`msvc-crt` or `directstorage`), actual file `version`, `bytes` and `sha256`. Its `licenses`
map binds each component's named license to an HTTPS `url` or an evidence `file` relative to the
inventory's directory; DirectStorage also records its paired NuGet `package_version` and
`package_sha256`. The generator verifies the installed DLL byte counts/hashes, exact packaged
CRT/DirectStorage coverage and confined license files, then records the inventory and license
digests. It does not infer versions/licenses, label these Microsoft DLLs as CUDA, or publish
private evidence paths. Components and dependency edges remain deterministic.

Publish the dependency inventory alongside, not instead of, the existing SPDX file SBOM.
Its canonical filename is `<native-package-stem>.cdx.json`; the original file inventory remains
`<native-package-stem>.spdx.json`. The closed outer set has **10 hashed entries / 11 files**
including `SHA256SUMS`: package, inner checksums, SPDX, CycloneDX, source archive, build receipt,
installer, controller, GPU-owner controller and state-protection helper. The build receipt binds
`dependency_sbom.name`, `sha256`, `format: CycloneDX-1.5` and generator/input digests.
Cut preflight checks the actual CycloneDX header, source commit and server hash, a dependency
graph that reaches every component from the server, and one SHA-256-bound component for every
DLL in the package archive; renaming SPDX or cutting an identity-only document does not satisfy
it. `bind_native_variant.py` derives dependency pins from the same checksum set.
When staging a product release that carries that native component,
`scripts/stage_release.py` accepts paired, repeatable
`--sbom-dependency-url VARIANT=URL` and `--sbom-dependency-sha256 VARIANT=SHA256` arguments.
Each pair binds `sbom_dependency_url` and `sbom_dependency_sha256` on the selected
`components.ninfer_variants` row without changing package, model or existing SPDX pins.
The URL must name that row's canonical dependency asset in its component release; attach pins
only after binding the final native component. Omitted arguments retain an already-bound inventory
for an unchanged component. The verifier accepts historical components before v0.7.0 without
dependency pins, but requires the separate canonical inventory and its outer checksum entry on
rebased v0.7.0 components. Partial, malformed, renamed or cross-release pairs fail even in a draft.

## External-install acceptance

The external-install acceptance gate uses clean isolated macOS arm64, Windows x64, and Linux x64
client roots plus the separately qualified runtime identities. It downloads the public clients and
compatibility authority, then binds the result into the `ready` manifest and qualification summary
before the product tag. The gate proves:

- all three published client archive and installed binary checksums plus exact OMP version;
- exact served model artifact hash;
- digest-pinned NInfer image, binary hash, and authenticated identity;
- Windows local-loopback, Linux local-loopback (under WSL2), and manual macOS SSH tunnel client paths;
- explicit fail-closed OMP provider resolution;
- text/tool, image (on the RTX 5090 lane), stateful follow-up, and OMP exit/resume;
- disconnected-tunnel failure with no cloud answer;
- clean owned-runtime stop/restore while retaining user data; and
- exact native 3090/4090 package and qualification bindings.

The external smoke qualifies the installation composition; it does not repeat CUDA numerical or
performance qualification without a concrete runtime change.

The composer and ready gate bind the nested native public-install observation's downloaded package
hash/size and installed server/configuration hashes to the candidate variant, not just the outer
receipt's authored runtime row. Only `clone-and-verify` may be recorded as an explained substitution;
every other documented block must pass. Arbitrary client error strings become `client-error` SHA-256
records in public platform/native observations; retain the original capture privately. Host-helper
Python source, including decoded string literals, is included in the public privacy scan.

The RTX 5090 acceptance driver requires explicit `--wsl-host`, `--windows-host`,
`--route-ssh-destination` and private WSL `--window-dir` inputs; its WSL helper also requires
`--window-dir`. It has no operator-specific host/account/home defaults. Native public-install smoke
fails on controller errors or a mismatched observed baseline and restores a start it owns, including
after smoke failure. An owned Stop failure fails the receipt explicitly; an already-running
incumbent is never stopped by that cleanup. A failed Windows hold acquisition removes only the hold
whose exclusive creation it completed, including ownership-save/ACL failures.

The guards in the previous paragraph are proven by host-free regression tests, not by fresh hardware
acceptance.

## Cut procedure

Use the driver rather than copying release-specific scripts or choosing pin SHAs by hand:

```sh
python3 scripts/release.py plan init --release "$release"
python3 scripts/release.py plan check --release "$release"
python3 scripts/release.py status --release "$release"
python3 scripts/release.py next --release "$release"
# For each re-cut native lane, complete the component cut described below.
python3 scripts/release.py candidate --release "$release"
# Run the reviews and acceptance windows from the guide candidate printed by status.
python3 scripts/release.py finalize --release "$release" \
  --window-root "$window_root" --reviews "$reviews" --values "$values" --as-of "$date"
python3 scripts/release.py publish --release "$release" --preflight --pr "$pr"
```

Before starting a live cut, `python3 scripts/release.py rehearse` proves the full post-hardware
path with synthetic, host-free evidence in a disposable local clone of HEAD. It refuses dirty or
shallow repositories, removes the clone's origin and uses no network. `--keep DIR` retains the
clone outside the source repository for inspection; otherwise it is removed. `--suite` additionally
runs the contract suite inside the ready clone, checking that tests do not assume which release
is current.

The rehearsal initializes a carry-all next-minor plan, creates valid notes, runs the same candidate
and finalization pipeline as a real cut, and supplies the shared acceptance fixtures. If the real
guide retarget tool identifies an unbound evidence link, the rehearsal reports replacing just that
Markdown link with its label, in the clone only. Success requires all eight groups, the strict
ready/pin gate and two negative byte-change probes (audit and pinned evidence), each restored
afterwards. Every step reports elapsed seconds and the first failing step stops the run.

The plan is the release's first commit. `plan init` derives a carry-all plan from the latest ready
GA release and the root authority's platform postures, validates it, then creates
`chore(release): plan <version>` with a `Release:` trailer. This opening commit is not one of the
eight step groups. Initialization refuses an existing plan or any dirty tree.
For author review before that opening commit, use `plan init --release "$release" --no-commit`,
edit the seeded JSON non-interactively, then run `plan commit --release "$release"`. The latter
validates the author's edits and refuses any other dirty path. Plain `plan init` performs these
same two steps without pausing; the rehearsal uses that unattended path.
Use repeatable `--recut COMPONENT=TAG@COMMIT40` and `--decision ID:KIND:SHA256`, or
`--client-tag TAG` for an updated client, to declare changes at initialization. Any later authored
plan changes must be committed explicitly before `candidate`; untracked or modified plans refuse
with `plan commit` guidance. Schema 1 has artifact type
`omp_ninfer_release_plan`, the GA `release` and `predecessor`, a `client` with `upstream_tag`
and disposition `carried` or `updated`, and a `components` array. Component ids are the closed set
`rtx5090-container`, `rtx4090-windows-native`, `rtx3090-windows-native`; each binds disposition
`recut` or `carried`, `release_tag` and a full `source_commit`. `platforms` maps exactly the
authority's profile ids to `qualified` or `preview`. `decisions` binds each decision's `id`,
`kind` (`component-cut`, `scope` or `waiver`) and SHA-256. Carried identities must match the ready
predecessor, re-cut tags must be new, and an existing manifest must agree with the plan.
Required `limitations` is a possibly empty list of unique, nonempty, trimmed release-level
limitation sentences. The author reviews this list before the opening commit. Initialization
seeds predecessor sentences, printing each dropped provenance claim or generated component sentence;
the aggregate owns the generated provenance and neutral evidence sentence, not the author.
No absolute paths or private markers belong in a plan.

For each re-cut native lane, write its component notes and run:

```sh
python3 scripts/release.py cut --release "$release" --lane "$lane" \
  --bundle "$bundle" --runtime-dir "$runtime_dir" --notes-file "$component_notes"
# Only after the founder authorizes this component's publication:
python3 scripts/release.py cut --release "$release" --lane "$lane" \
  --bundle "$bundle" --runtime-dir "$runtime_dir" --notes-file "$component_notes" \
  --publish --authorization "$authorization"
```

The default command runs only the native cutter's dry-run and prints the publication and grant it
would require. `--publish` requires the authorization file's SHA-256 in a committed plan decision
with `kind: component-cut` and id `cut-<lane>` (for example `cut-rtx3090`); it runs dry-run again in
the same invocation before publishing. Lane, version, beta, source and checksums are derived from
the plan and validated bundle. Repeat `--asset ROLE=PATH` for an external package; the driver
materializes closed assets with bounded, atomic copies, not links to mutable source files.
An existing public tag is never published again: matching bytes are authenticated, differing bytes
refuse with public and bundle digests. The authenticated publication record and private cut paths
stay under ignored `.release-state`; `candidate` reuses the lane's bundle, asset and publication
inputs. `status` says `recorded` from the local file without accessing the network; `next` explains
re-verification with `native_publication.py --check`, which re-reads the public bytes.
This component authorization is not product publication authority: the product remains a separate
founder-run publication after the ready gate and publication preflight.

Supply private inputs as arguments to `candidate`, not as plan fields:

- A re-cut container requires `--stage-input JSON`, `--lane-receipt rtx5090=PATH` and
  `--runtime-publication JSON`. The stage-input object uses `stage_release.py` option names with
  underscores instead of hyphens; source/archive/SBOM/image metadata and local source/checksum
  files come from the cut. The driver always takes the release tag and source commit from the
  plan. Relative file options resolve beside this JSON. A carried container derives its staging
  arguments from the predecessor and refuses a new runtime-publication record.
- A re-cut container also requires `--runtime-artifacts JSON`, `--runtime-build-identity JSON`
  and `--runtime-rc JSON`. Supply the retained anonymous asset-authentication record, the packaged
  build identity and the completed runtime qualification record. The aggregate verifies their
  component identity and asset closure before replacing the predecessor copies and binding the
  new receipts. Archive size comes from the authenticated asset record. A changed base requires
  `--runtime-base JSON`; otherwise the predecessor's exact base receipt must match the current
  publication receipt. These inputs are refused for a carried runtime.
- Instead, `candidate --runtime-handoff DIR` verifies a closed runtime handoff and expands those
  three inputs to absolute private paths. It refuses mixed raw arguments, mismatched plan identity
  or predecessor, extra files, and incorrect sizes/hashes. The handoff uses schema
  `omp-ninfer.rtx5090-handoff/1`, a filename-keyed `files` object and exactly the three parsed
  `driver_arguments` pairs; arbitrary arguments are never forwarded.
  The additional runtime evidence arguments above remain separate from that three-pair handoff.
- For a Qwen4 DFlash2 pin, capture once on the selected RTX 5090, before freezing the comparison.
  Use `scripts/capture_rtx5090_spec_cost.py --help` with the candidate's immutable OCI digest,
  source and executable hashes, exact model file and base RTX 5090 template, and the release's
  checkpoint seccomp profile. The independent hardware custody value is the SHA-256 of the
  canonical NVIDIA GPU UUID (`GPU-` plus the lowercase UUID, no newline). The capture uses a
  fresh private output directory, a disposable key and checkpoint store, and a temporary
  loopback port. It requires the candidate image to support durable serving with the template
  unchanged.
- Use the same staging arguments with `--spec-cost-table PATH --spec-cost-capture PATH
  --render-pin-profiles NEW_DIRECTORY` and no lane receipt to render the pinned configuration
  and both route profiles. This preview does not stage or change a release. Use its output hashes
  for the comparison candidate subject and its directory as `model_change_qualification.py
  --pin-root`. Use `model_change_qualification.tools(pinned=True)` for the reducer hashes.
  Freeze the resulting comparison plan digest as `rtx5090-model-change-plan` of kind `scope`
  in the release plan. Do not capture again after freezing.
- Qualify by importing those exact bytes strictly in fresh processes. With managed lifecycle
  configuration, set `spec_cost_table` to `path` (a private `<sha256>/table.json`),
  `sha256`, and `on_refusal: error`. Preserve the profile's resource limits. Retain the
  authenticated engine pin outcome in both `evidence/server.json` and each screen receipt as
  `spec_cost_table`: `state`, `expected_sha256`, `loaded_sha256`, `costs_pinned`, `on_refusal`,
  and `refusal_reason`. Pass the expected table and independently measured hardware SHA-256
  values to `qualify_rtx5090_profile.py` along with its restart command. Include the capture,
  table and pre-pin template in the hash-closed handoff; the stage-input fields are
  `spec_cost_capture`, `spec_cost_table` and `lane_template`. The two client routes share one
  release-local pin. Neither a capture receipt nor a passing adaptive boot substitutes for
  an observed strict import.
- The documented launcher remains strict; neither candidate installs nor acceptance use
  `--production`. A ready-release operator can select `--production` to permit a typed NInfer
  pin refusal. The launcher still verifies the release, model, image and serving identity.
  Its startup result distinguishes `unpinned`, `loaded` and `degraded`; degraded keeps the
  expected SHA-256 and refusal reason, with no loaded SHA-256. Restart retries the original
  requested pin from the dedicated read-only bind. Do not edit the checked-in pin to repair
  a live service.
- Each re-cut native lane requires `--bundle LANE=DIR` and
  `--native-publication LANE=JSON`; repeat per lane. External package files use
  `--asset ROLE=PATH` when the bundle declares them. Carried native lanes take neither bundle
  nor publication input.
- An updated client requires `--client-component JSON`, passed to the stager's
  `--omp-component`. Optional `--notes PATH` supplies the release's completed publication notes;
  optional profile/deployment options belong in the stage-input object.
- A carried client defaults to the predecessor's public `qualification/client-components.json`
  when no explicit descriptor is supplied. This resets every platform for fresh acceptance;
  a missing predecessor descriptor refuses instead of preserving accepted platform state.
- `finalize --notes PATH` replaces those notes in the compose commit when acceptance results
  complete them. Without this argument, finalization keeps the staged notes. A resumed compose
  attempt reuses its recorded notes input and reruns the tools with its current bytes.
- `--measurement-prefix PREFIX` selects public measurement filenames; it must contain no private
  identifiers. `--as-of DATE` is the acceptance completion date, not an inferred current date.

When the window root contains `window-state.json`, finalization selects each manifest-declared
lane's accepted attempt from that index. The index must bind this release and the guide candidate;
every accepted entry must be `passed` or `retired`. All attempt directories must exist, use relative
POSIX paths and stay inside the window root, including after symlink resolution. The collector
receives explicit `--lane-dir` arguments for accepted attempts and `--corrected-attempt` arguments
for every earlier `spent-failed` attempt of that lane. Older windows without an index keep their
original root layout.

Index mode also passes the pre-window and final native census and client-file paths from
`native_census`, and the accepted RTX 5090 attempt's `production_restoration` file. These
relative POSIX paths must name files inside the window root after symlink resolution. An
accepted native lane requires all four census paths; an accepted RTX 5090 attempt requires
its production-restoration path. Before and final census paths, and before and final
client-file paths, must identify different files; missing or aliased inputs refuse before collection.

The driver remembers private input paths only in ignored `.release-state/<version>.json`, written
atomically, and keeps authenticated component records under `.release-state/<version>/`.
The input-state file is a cache, not authority: first-parent commits with `Release:` and
`Release-Step:` trailers determine completed groups, and `Pins:` trailers bind the earlier group
commits. Rerunning a completed group makes no commit. An interrupted group's complete outputs are
never committed without rerunning its tools in the current invocation. Only that group's declared
paths are restored on resume, except for the guide, which is always retargeted in place. Every
group's first attempt except the guide refuses dirty declared paths: commit or discard those edits
explicitly; `stage` and `compose` also accept notes through `--notes`. Only an attempt the driver
already started may restore its partial outputs on resume. Authored guide edits are inputs and
ride only the guide commit; they are never restored away, even after interruption. If an interrupted
stage left its committed plan missing, the driver restores HEAD's plan bytes before loading it.
Before committing a group, the driver refuses file mode changes to existing tracked paths.
Foreign dirty paths and rewritten recorded history are refused.

Both commands run their verifier gates and the contract suite. `--no-suite` skips only the suite,
never installability, lint, ready or pin checks. A missing tool is an error, never a skipped step.
`publish --preflight` wraps the publication script without its live flag: it does not authorize or
perform publication. `ready` remains a technical state, not an external-effect grant.

The verifier resolves predecessors from **ready GA manifests**, not the newest
GA-named directory. Published product releases use `status: ready`; neither
`publication.authorized` nor a published component makes a held product candidate
an eligible predecessor.

When the RTX 5090 source archive URL changes, staging requires both
`--source-archive PATH` and `--checksums PATH`. It verifies the source archive against
`--source-archive-sha`, derives `source_archive_bytes` and `checksums_sha256` from
those local bytes, and requires exactly one matching SHA256SUMS entry each for
the binary archive (`--archive-sha`) and its SPDX SBOM (`--sbom-sha`). Current
published RTX 5090 sets list those two assets, not the separately published source
archive. If a `runtime-source-<source-commit8>.tar.gz` entry is present in an older
combined checksum set, it must match `--source-archive-sha`. Missing required entries,
malformed or duplicate entries, mismatched hashes and stale predecessor metadata
are refused before copying the release tree. An unchanged source URL keeps its
metadata when those arguments are omitted. Profile templates retain checkpoint
contract fields and derive `require_origin_auth` from
`--session-checkpoint-require-origin-auth`.

Staging clears predecessor `observed_gates` (including waivers) and removes the
predecessor receipt-audit file and `receipt_audit` binding: neither describes this
successor's evidence. Explicit
successor gate observations may be supplied through `--prepared-draft`; fresh
composition authors its audit. Staging regenerates the stock-client descriptor
from the successor manifest and platform rows, without claiming client acceptance.

`verify_release.py` byte-checks carried native quality/fit bindings even when no
observed gate names them. It also checks retained receipt-audit `staged_sha256`
entries and all three stock-client descriptor identities against the manifest and
compatibility authority. Stock descriptors do not compare mutable compatibility URL metadata.

Waivers must bind their lane's current component and their release-local file. New parity waivers
([agent-probe parity gate](PERFORMANCE.md#agent-probe-parity-gate)) must name the release, retain
exactly one failed restore/sibling position and rule, and match the complete failed set and
measurements in a same-release, hash-bound contract-2 `p16-agent-parity/2` raw verdict. A TTFT
waiver cannot also waive a cache-gap failure, or vice versa. Its
`raw_verdict.evidence_sha256["agent-verdict.json"]` must equal the observed parity gate's bound
verdict hash.

The product `candidate` field is not required while route acceptance is pending:
gates and waivers are authored before the candidate commit exists. Once
`documented_route_acceptance.candidate_commit` is recorded, the waiver must bind
that exact commit. This permits the documented pre-cut authoring sequence without
transferring a predecessor's waiver or changing its lane subject.

Supported new waiver shapes are deliberately narrow:

- Each `waived` list contains exactly one position and names its exact verdict `job`:
  `restore` / `sibling`, or that probe followed by `-run-<digits>`. The job, position,
  label, measured values and sole failed rule must all match the retained verdict.
- Restore supports position 3 `restore_0` or position 4 `restore_1`; sibling supports
  position 1 `base`. The waived rule is the `/2` TTFT bound or cached-minus-prompt rule.
- The bound verdict must have exactly one failing position and one failed metric.
  Verdicts with multiple failing positions or both TTFT and cache-gap failure are
  unsupported, even when separate waiver files are supplied.
- New `*_speed_waiver` records are unsupported. Only the exact historical speed
  waivers in the [release records](#release-records) retain their original scope. Unsupported
  shapes fail closed.

### Cut stages

Each row is one commit with a fixed Conventional Commit subject and release/step trailers.
`candidate` runs the first three rows; `finalize` requires the guide commit and runs the rest.

| Group | Tools and binding |
| --- | --- |
| `stage` | Stage from the ready predecessor; aggregate `admit` validates bundles and derives release-decision-bound proofs; bind each re-cut native lane; draft rebind; aggregate `compose`; draft rebind; receipt audit `lane-stage --prune-unbound` removes and logs unbound predecessor copies. Root authority and profiles remain on the predecessor. |
| `lane-pin` | `rebind_release.py --stage lane` pins to the **stage commit** holding final lane receipts, promotes the root authority, profiles and launcher pins, and changes `draft` to `candidate`, not `ready`. |
| `guide` | `retarget_guide.py` retargets the guide once from predecessor identities to plan identities. This commit is the **candidate** for every review and acceptance window. Run installability, lint-ready with pins, and the suite before the windows. |
| `compose` | Collect window evidence, build the review ledger naming the guide candidate, compose real route/platform acceptance, then rebind. Only the composer makes the release `ready` and clears its blockers. |
| `platform-pin` | Pin to the **compose commit** containing platform receipt bytes, then rebind. This changes the compatibility hash and therefore the composed acceptance bytes. |
| `acceptance-pin` | Pin to the **platform-pin commit**, the first commit containing those final composed acceptance bytes. |
| `audit` | Generate the `composed-final` receipt audit **after the acceptance pin**, updating its qualification binding before that summary is pinned. |
| `manifest-pin` | Pin to the **audit commit** holding final qualification, compatibility and variant receipts. Run ready with pins during this step and again at HEAD, then the suite. |

An upstream-release client is copied wholesale from its platform row at the lane pin before
consuming a root `status:candidate` marker (client-unbound-by-named-release). Fork and non-promoted
markers remain; never hand-clear guards.

Four separate pins are necessary because writing a commit-pinned URL changes the referring
file's bytes: a file cannot name its own not-yet-created commit. Every pin argument comes from
the earlier group's trailers, never an operator-provided SHA. The driver uses explicit
`git add -- <paths>` and never squashes, rebases, pushes or publishes. Do not rewrite these commits
when landing the release: publication fast-forwards them intact.

The ready/pin gate reads every pinned URL from local git history, checks its recorded SHA-256 and
requires each pin to be an ancestor of HEAD. A locally resolvable side-branch pin is not publication
evidence. It also rejects stale release-state wording in tracked Markdown outside `releases/`.
Keep that prose neutral before freezing the candidate; the whole guide remains hash-bound through
acceptance. CI repeats the ready/pin gate on the release tag with full history. Living
CHANGELOG/RELEASES/BENCHMARKS/FACTS/README pages change once, [after publication](#after-publication),
not during staging or finalization. Release-local notes are checked at the candidate and may gain
acceptance results through `finalize --notes` before the compose commit.

### Guarded completion of a partial product publication

`scripts/hosts/publish-product-release.sh` defaults to a no-effect preflight. Normal publication
still refuses an existing tag or GitHub release. If a founder-owned publication failed **after the
tag push**, repeat its exact `--release`, `--commit` and `--pr` arguments with
`--complete-existing --dry-run`. Completion requires remote `main` and the peeled remote tag to
resolve to that exact commit, the original PR head/base and green checks to match (the PR may now be
merged), and the clean exact-commit ready/pin verifier to pass again. The script reads only the
pull request's check rollup: it does not query the push-to-`main` or tag CI runs, so confirm that
those runs are green on the same SHA before `--publish`.

Only after that preflight may the founder replace `--dry-run` with `--publish`. Completion never
pushes `main` or a tag and never creates a local tag. It creates the missing release with the
commit's own notes, or marks an already matching non-draft, non-prerelease release Latest. An
existing release must name the same tag and target that commit (or `main`, already proved identical).
Latest is checked after the effect. A different/missing remote tag, advanced main or mismatched
release is refused for operator diagnosis, never repaired implicitly. Agents must not execute live
publication or completion; fake Git/GitHub fixtures cover these failure and recovery transitions.

## Release notes

The OMP client is not built or published here. From v0.8.0 a release pins an unmodified upstream
Oh My Pi release binary per platform: `scripts/stage_release.py --omp-component` stages the
upstream provenance and the darwin-arm64, windows-x64 and linux-x64 binaries, whose raw hashes must
equal their asset hashes, and `scripts/verify_release.py` checks every binding. Client acceptance
is never inherited from a predecessor release.

Both native runtime lanes use `scripts/hosts/cut-ninfer-4090-component.sh --lane rtx3090|rtx4090` after the
lane's canonical native qualification (`tools/qualification/qualify_native.py` in the runtime
fork). The default mode checks that the outer `SHA256SUMS` closes and verifies the asset
directory, that the package build receipt and the lane specification at the commit name the same
release and source, that the source archive's tar stream is byte-identical to `git archive` of
the commit, that the dependency CycloneDX maps every packaged DLL in a component graph rooted at
the server, and that neither the tag nor the release exists. `--publish` needs the founder's approval of the cut: it
pushes the component tag and creates one prerelease with the closed set; binding it into a
product release stays `scripts/bind_native_variant.py`. The component tag must name the package
filename's version and beta: `v0.7.0-qwen38-4090-beta.3` for
`ninfer-rtx4090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx4090.tar.gz`. The verifier also
requires a native package's outer set to list the bound source archive.

The historical cutter and `accept-rtx4090-route.{py,ps1}` filenames each remain the single
implementation for both native lanes. Omit `--lane` / `-Lane` to select RTX 4090;
RTX 3090 requires an explicit lane. Both lanes require the Python driver's explicit `--host`;
lane identity never selects a physical SSH destination or a host-appliance hold.
It uses state root `C:/ProgramData/NInfer/qwen38-3090-native`, task
`NInfer-Qwen38-3090-Native` and a stopped 370 W owner baseline, not the RTX 4090's 450 W
baseline. Host-specific required hold files are explicit, repeatable `--require-hold WINDOWS_PATH`
arguments, forwarded to PowerShell's `-RequiredHoldPaths`; the default is none. A host with a
container appliance must pass its actual pause hold explicitly. The two-GPU native host has no
container appliance and requires no such marker: never create one to satisfy lane identity.
Existing host-state hold files and all existing local-supervisor pause markers are still
snapshotted and audited, even when not required. A missing optional host-state directory or
staging directory is not an installation prerequisite. Do not run a window with inference
processes, a listener on the shared native port 18082 or an outstanding GPU lease.

Acceptance snapshots record missing mutable directories as `exists: false`, not as an
operator preparation requirement. At begin, the driver preserves only existing originals
and creates its own log, checkpoint, hold-state or documented staging directory as needed.
Restoration returns existing originals and their metadata, retains window artifacts only
inside the private workspace, and restores absence for directories the window created.
It never applies ACLs or timestamps to an originally absent path, removes an empty created
parent only when safe, and audits both directory presence and existing ACLs. Required model
and API-key files remain pre-existing, identity-checked inputs; this contract does not
generate replacement credentials or bypass installation prerequisites.
If another owner writes into a window-created parent, Linux restoration retains that path,
finishes key/checkout checks and releases the Windows hold, saves a failed directory proof,
then reports failure. Re-reading that proof still fails; it never deletes the other owner's
state. Windows hold receipts start with `hold_created: false`, claim ownership only after
exclusive file creation succeeds, and remove a hold only when that claim is true.

### Adding a lane

The steps for a new lane follow the
[completed v0.9.1 RTX 3090 addition](#completed-v091-rtx-3090-addition-and-future-lane-procedure),
which keeps the full commands as a worked example. Obtain real qualification and package-build
receipts plus the complete asset directory for the lane; never infer a package hash or a hardware
result.

1. Publish the lane's component prerelease (`scripts/hosts/cut-ninfer-4090-component.sh`; its
   `--publish` needs the founder's approval of the cut), then stage the product release with `scripts/stage_release.py`,
   `--keep-deployment-profile`, and the predecessor's `client-components.json` as
   `--omp-component`, leaving the existing lanes' component pins and deployment profiles intact.
2. Commit the lane receipt under `releases/<version>/qualification/`. Run
   `scripts/bind_native_variant.py --release <version> --lane <lane> --add`, which checks the
   receipt and the supplied `SHA256SUMS` before it writes anything and creates the compatibility
   and qualification-composition rows in canonical order. Then run
   `scripts/rebind_release.py --release <version> --draft`.
3. Commit the bindings and run
   `scripts/rebind_release.py --release <version> --pin <receipt-commit> --stage lane`. Update the
   existing routes' product pins and the current-release prose without changing their component
   pins, and freeze the candidate only after those edits are committed.
4. On the lane's host, from the clean candidate clone, run
   `scripts/hosts/accept-native-public-install.ps1` (`-CandidateClone` and `-ClientBinary` are
   observed provenance, not manifest-derived labels). Then run
   `scripts/hosts/accept-rtx4090-route.py` with `--mode dry-run`, then `preflight`, then once with
   `accept`.
5. Run all five documented routes fresh (`rtx5090-container-host`, `rtx5090-macos-client`,
   `rtx5090-windows-client`, `rtx4090-native`, `rtx3090-native`); no predecessor-route acceptance
   is carried forward. Compose with `compose_route_acceptance.py`, commit the acceptance, and
   advance `rebind_release.py` through `--stage platform`, `--stage acceptance`, and
   `--stage manifest`, committing between stages and taking each `--pin` from the commit that
   holds that stage's input evidence. Finish with
   `python3 scripts/verify_release.py --release <version> --require-ready --check-pins`.

### What release notes must and must not say

Release notes must lead with the exact support boundary and manual topology, then link the manifest,
qualification summary, quickstart, security model, and known limitations. Do not claim:

- “first stateful Responses” or “first persistent KV cache”;
- automatic container restart, multi-GPU inference, concurrent serving across both native lanes, or
  multi-tenant support;
- structured JSON-schema output on a runtime that lacks it, or unattended RTX 3090 role activation;
- support response-time guarantees or other SLAs;
- universal GPU performance; or
- benchmark values not present in the public qualification summary.

Use “OMP NInfer” for the product and repository.

## After publication

Publication does not change the tagged tree: the tag keeps `[Unreleased]` in `CHANGELOG.md` and its
pre-publication wording. Once the release is GitHub `Latest`, edit these pages on `main`. No other
page names a release.

| Page | Edit |
| --- | --- |
| `README.md` | Proof paragraph, download link, the six lane numbers and their receipt links, the per-lane difference sentence, the clone-tag step, the decode badge value, the receipts-figure alt text, the support line |
| `BRAND.md` | The README header copy, byte for byte |
| `docs/FACTS.md` | Every section that names the release: the status line, "Current release", "Models" when the artifact changes, the manifest link in "Privacy and security boundary", the "Measured proof" table, "Where the history lives" |
| `docs/RELEASES.md` | "Current release", "Upgrading from the previous release", the "Channels" row; one new record directly under `## Records` |
| `docs/BENCHMARKS.md` | "Current qualified results"; one new record at the top of "Historical measurements" |
| `docs/UPSTREAM.md` | "Current positions"; one new binding record directly under `## Records` |
| `ROADMAP.md` | The "Current release" line, receipt links and open trackers in "Remaining work", one new "Shipped" row |
| `docs/PERFORMANCE.md` | "Current state", only when a lane's kernel or schedule configuration changed |
| `CHANGELOG.md` | Move the entries from `[Unreleased]` under the version heading with the actual ISO 8601 release date, open a new `[Unreleased]`, and update the comparison and tag links ([Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/)). Never date an unpublished version |
| `llms.txt` and `site/llms.txt` | The summary block and the tagged links under "Release authorities"; the two files stay byte-identical |
| `site/**/*.html` | Release, date, numbers and tagged links |
| `assets/benchmarks.html` | The release label and the six numbers, then re-render `assets/benchmarks.png` as `BRAND.md` describes |

Publication tools preserve regions between balanced, non-nested `<!-- records -->` and `<!-- /records -->` comment lines in every page, plus Markdown from `## Records` to the end of the page.

`python3 scripts/flip_docs.py --from <previous> --to <release>` makes the identity edits in these
pages from the two releases' manifests: the release, the client version, component tags and
digests. It then lists what still needs an author: results paragraphs, the new records, and any
evidence link the new release does not bind. `--check` reports drift without writing.

Then search the living pages for the previous release, client version, and component tags. Only
records and links pinned to an earlier tag may keep them.

Three rules keep the records stable. A record is added, never edited: the predecessor's record is
not marked superseded, because "Channels" names the current release. A new release gets one record
in this page, with its summary and its component identities together. Every heading inside a new
record contains its version or date, so it cannot take an older record's anchor.

Never edited at publication: `docs/QUICKSTART.md` (its bytes are bound to the release's acceptance
evidence and change only when the next release's guide is prepared), `docs/COMPATIBILITY.md`
(generated), and the release-neutral pages `docs/ARCHITECTURE.md`, `docs/SECURITY.md`,
`SECURITY.md`, `docs/DECISION_GUIDE.md`, `docs/RELATED_WORK.md`, `docs/TROUBLESHOOTING.md`,
`CONTRIBUTING.md` and `examples/fleet/README.md`. `tests/test_docs.py` fails if the current
release, client version or a component tag appears in one of them, and if any link names an anchor
that does not exist.

## Incidents and precedents behind these rules

Dated notes moved out of the procedure above. Each subsection names the rule it sits behind.

### Client distribution history

Behind [Channels](#channels):

- The historical fork client used separate `omp-beta` and stable `omp` Homebrew casks through
  v0.7.4.
- v0.10.0 introduced upstream OMP 18.4.10 binaries and no client cask; v0.11.0 and v0.12.0 pinned
  stock OMP 18.8.7, v0.12.1 pinned 18.10.1, and v0.12.2 pinned 18.12.1; `v0.13.0` through `v0.14.0`
  pinned stock OMP 18.12.6, `v0.15.0` through `v0.16.0` pinned stock OMP 18.14.0, `v0.16.2` pinned
  stock OMP 18.15.0, `v0.17.0` pinned stock OMP 18.18.6, `v0.18.0` pinned stock OMP 18.18.7,
  `v0.19.0` pinned stock OMP 18.20.0, `v0.20.0` pinned stock OMP 18.20.2, and current `v0.21.0`
  pins stock OMP 19.4.4.

<!-- records -->

### v0.13.0 server shape and profile migration

Behind [Candidate freeze](#candidate-freeze):

When a release changes the server CLI shape (as `v0.13.0` did for `/checkpoints-v013`, the shared
`--host-context-mib` budget, and mandatory `--session-checkpoint-require-origin-auth` with
configuration hash `751d22dc`), `stage_release.py --profile-template-dir profiles/v0.13.0` binds the
cut's binary, model, configuration, and client identities into release-local profile copies. That
new server shape is promoted to the root `profiles/` and `compatibility.json` only by
`rebind_release.py --stage lane`; editing identities alone cannot migrate the checkpoint mount or
the unified Host budget.

Staging also incorporates the release-local protocol boundaries (`runtime_contracts`) into the
compatibility authority so that container capabilities (such as JSON-schema structured output and
128-character tool names on the rebased RTX 5090 lane) remain distinct from carried native package
limits. Never edit the immutable predecessor to make the root matrix match a candidate: root
authority, public matrix, and live profiles stay byte-identical until the lane-pin cut.

<!-- /records -->

### Native sequencing notes

Behind [Next native release sequencing](#next-native-release-sequencing):

- **First run of the sequence:** The RTX 3090 parity candidate first exercised this sequence end
  to end with one checkpointed command: preflight, neutral build, private-path scan, deterministic
  package, managed install, protocol, 64K, restart, rollback, security, OMP, C1, receipt, and 370 W
  restoration.
- **Canonical native protocol evidence:** In `v0.13.1`, both rebased native lanes supply passed
  canonical schema 2 product payloads at full and reduced shared Host budgets.
- **Native dependency SBOM:** No published `v0.13.1`, `v0.13.0`, or historical release pin is
  changed by this tooling.

### External-install acceptance notes

Behind [External-install acceptance](#external-install-acceptance):

- **Deferred rows:** Two [#128](https://github.com/alphastorm/omp-ninfer/issues/128) rows remain
  deferred: P4 retains the long-action/restoration design choice in
  [#109](https://github.com/alphastorm/omp-ninfer/issues/109); P13's native QUICKSTART operate
  blocks remain unchanged under the founder's native-documentation freeze.

### Cut procedure notes

Behind [Cut procedure](#cut-procedure):

- **Receipt-audit scope:** Dropped audit entries and superseded composition hashes are historical
  observations, not retained-byte claims; early v0.13.x audits used pre-replacement snapshots.
- **Waiver projections:** Original v0.16.x projections without complete release/candidate or
  raw-position bindings retain only their exact historical bytes and scope, including the held
  v0.16.1 records; they confer no successor acceptance.

### Release notes precedents

Behind [Release notes](#release-notes):

- **Absent-directory snapshots:** The absent-directory correction was a successor to the frozen
  v0.12.0 acceptance candidate, not part of that candidate. PR #82's ordering rule required
  publication first: merging it earlier would have changed the exact commit that the completed
  release acceptance names.

<!-- records -->

### Completed v0.9.1 RTX 3090 addition and future lane procedure

Behind [Adding a lane](#adding-a-lane):

The RTX 3090 addition is complete: v0.9.1 accepted all five documented routes on candidate
`c55185dd`, with the published package `da1d62f2` and all three hosts restored.
[Lane qualification](../releases/v0.9.1/qualification/rtx3090.json) ·
[Documented routes](../releases/v0.9.1/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.9.1/acceptance/composed-external-installation.json).

The commands below retain the completed v0.9.0-to-v0.9.1 cut as a worked example, not an
instruction to republish it. For a future lane, substitute its release, candidate, lane, component
identities, state root and fresh workspaces while preserving the composer, rebind and verification
sequence. Obtain real qualification and package-build receipts plus the complete asset directory for
that lane; never infer a package hash or hardware result. The v0.9.1 component uses source
`f08309da3cc1d4226d127b7c9ce22267d12070cc` (v0.9.0's RTX 5090 source `e20060b6` plus the controller
fix that lets a rollback launch a predecessor whose config predates `context_cache.host_kv_mib`),
tag `v0.6.2-qwen38-3090-beta.1` and package
`ninfer-rtx3090-native-v0.6.2-beta.1-windows-x86_64-cuda13.3-rtx3090.tar.gz`. `ASSETS` must name a
verified local copy of the complete component asset directory.

```sh
export NINFER_RUNTIME_DIR=/path/to/ninfer-checkout
export ASSETS=/path/to/verified-package-a NOTES=/path/to/component-notes.txt
SUMS_SHA=$(shasum -a 256 "$ASSETS/SHA256SUMS" | cut -d' ' -f1)
bash scripts/hosts/cut-ninfer-4090-component.sh --lane rtx3090 --version v0.6.2 \
  --commit f08309da3cc1d4226d127b7c9ce22267d12070cc --assets "$ASSETS" \
  --checksums-sha "$SUMS_SHA" --notes-file "$NOTES" --dry-run
# After the founder approves this cut: repeat that command with --publish instead of --dry-run.
```

After publication, stage the next product release with the existing lanes' component pins
and deployment profiles intact. In the worked example, v0.9.0 is the predecessor, not the current
release. Passing the existing stock-client descriptor resets client/route acceptance without
changing the OMP binary. Its predecessor-pin warnings are expected because OMP remains 18.4.0; do
not use `--require-clean-client` to demand a different client identity.

```sh
python3 - <<'PY'
import json, subprocess, sys
from pathlib import Path
n = json.loads(Path('releases/v0.9.0/manifest.json').read_text())['components']['ninfer']
flags = {
    '--release-tag': n['release_tag'], '--source-tag': n['source_archive_url'].split('/')[-2],
    '--source-commit': n['source_commit'], '--binary-sha': n['server_binary_sha256'],
    '--archive-sha': n['binary_archive_sha256'], '--source-archive-sha': n['source_archive_sha256'],
    '--sbom-sha': n['sbom_sha256'], '--image-digest': n['oci_manifest_digest'],
    '--runtime-receipt-release': n['runtime_receipt_release'],
    '--archive-name': n['binary_archive_url'].split('/')[-1],
}
subprocess.run([sys.executable, 'scripts/stage_release.py', '--from', 'v0.9.0', '--release', 'v0.9.1',
                '--keep-deployment-profile', '--omp-component',
                'releases/v0.9.0/qualification/client-components.json',
                *[arg for pair in flags.items() for arg in pair]], check=True)
PY
cp "$QUALIFICATION_RECEIPT" releases/v0.9.1/qualification/rtx3090.json
git add releases/v0.9.1
git commit -m 'chore(release): stage v0.9.1 with native 3090 qualification'
python3 scripts/bind_native_variant.py --release v0.9.1 --lane rtx3090 --add \
  --maximum-context-tokens 131072 --qualification-commit "$(git rev-parse HEAD)" \
  --tag v0.6.2-qwen38-3090-beta.1 --checksums "$ASSETS/SHA256SUMS" \
  --receipt "$ASSETS/package-build-receipt.json"
python3 scripts/rebind_release.py --release v0.9.1 --draft
```

Every bind, a rebind of an existing lane as well as `--add`, runs the verifier's native-row checks
against the lane receipt already in the release tree and the supplied `SHA256SUMS` before it writes
anything; only then does it check that set into the release tree and write the manifest. `--add`
also creates the release compatibility and qualification-composition rows in canonical order.
Without it a missing row remains an error. The root authority and existing lanes are untouched.
Commit the bindings, then run
`rebind_release.py --release v0.9.1 --pin <receipt-commit> --stage lane`.
At that cut update the existing routes' product pins to v0.9.1 and the current-release prose; do not
change their component pins. Freeze the candidate only after those edits are committed.

On the authorized RTX 3090 host, run the public-asset check from the clean candidate clone.
`-CandidateClone` must identify the checkout that actually executed the documented route, and
`-ClientBinary` must identify the same stock OMP binary that route invoked. The example assumes that
binary is installed in this acceptance home's `LOCALAPPDATA`; pass its retained path if the route
used another location. These inputs are observed provenance, not manifest-derived identity labels.

```powershell
.\scripts\hosts\accept-native-public-install.ps1 -Lane rtx3090 `
  -CandidateClone (Get-Location).Path -ClientBinary "$env:LOCALAPPDATA\OMP\omp.exe" `
  -ManifestPath .\releases\v0.9.1\manifest.json `
  -ExpectedSums .\releases\v0.9.1\qualification\rtx3090-windows-native.SHA256SUMS `
  -StateRoot C:/ProgramData/NInfer/qwen38-3090-native `
  -Workspace C:/acceptance/rtx3090-public-install -ReceiptPath C:/acceptance/rtx3090-public-install.json
```

For documented acceptance, use a fresh same-volume remote workspace and the exact state hash and
temporary previous-release id from the stopped hardware qualification baseline. Run the same driver
arguments with `--mode dry-run`, then `preflight`, then once with `accept`.

For a host that actually needs a container pause hold, add
`--require-hold C:/ProgramData/OMP/windows-hosts/state/container-host-paused` to all three
invocations. Omit it on a native-only host; required holds are never inferred from the lane.

```sh
python3 scripts/hosts/accept-rtx4090-route.py --lane rtx3090 --release v0.9.1 \
  --candidate "$CANDIDATE" --host "$RTX3090_HOST" --workspace "$LOCAL_WINDOW" \
  --remote-workspace C:/acceptance/rtx3090-route \
  --expected-state-sha256 "$STATE_SHA" --temporary-previous "$PREVIOUS_RELEASE" --mode dry-run
```

Run all five documented routes fresh; no predecessor-route acceptance is carried forward.
`compose_route_acceptance.py --release v0.9.1 --candidate "$CANDIDATE" --as-of "$AS_OF"` also takes
`--measurement-prefix "$PREFIX" --evidence "$EVIDENCE"` and five `--route LANE=PATH` arguments:
`rtx5090-container-host`, `rtx5090-macos-client`, `rtx5090-windows-client`, `rtx4090-native` and
`rtx3090-native`. Evidence needs separate `rtx4090` and `rtx3090`
preparation/observations/limitations, with real public-install and behavior/restoration results. It
writes both native public-install receipts and refuses missing lanes or an accepted route also
listed as deferred. Commit the acceptance, then perform the existing `--stage platform`,
`--stage acceptance` and `--stage manifest` pin dance, committing between stages and taking each pin
from the commit containing that stage's input evidence. Finish with:

```sh
python3 scripts/verify_release.py --release v0.9.1 --require-ready --check-pins
```

<!-- /records -->

<a id="release-records"></a>
## Records

Everything below this heading is a dated record, preserved as published. Records are append-only:
a new record is added and an old one is not edited. For what is true today, read the sections
above and the [canonical facts](FACTS.md#current-release).

## v0.21.0 — stock OMP 19.4.4 with unchanged GPU lanes

Published **2026-12-05** (`2026-12-05T10:53:36Z`, annotated tag `v0.21.0` →
`6aa833ce646029d76494670fc2a44ebf4db92473`, GitHub release ID `470240652`) as GitHub `Latest`,
succeeding `v0.20.0` (published 2026-11-17, tag `c673a7da5c65bdea6bcb51568a62372308dffa2c`).
Unmodified upstream Oh My Pi **19.4.4** replaces **18.20.2** on macOS arm64 (preview), Windows x64,
and Linux x64 under WSL2. All three GPU runtime components, the shared Qwen3.8 27B model container
v3 `81f924d4` (`20,437,521,664` bytes, revision `1cbd84e7`), and their serving configurations carry
unchanged from `v0.20.0` at NInfer source `ca4c39179921e85defa9141db5fff7c2b05d7136` on upstream
`Neroued/ninfer` master `64d10fbf`:

- RTX 5090 container `v0.7.0-qwen38-5090-beta.9`: image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:dc89893b90db89fe44b9605c4adca76ec5eb2a9dd314c68f284fa2fcbbe47ca6`,
  server `06c73e9800b1911e89f0cbf825324f767dcdc4abfd4a497f51fc031b5e3d69b8`, unchanged profile
  `qwen38-5090-v0.13.0` and config
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host store
  `checkpoints-v021` mounted at container path `/checkpoints-v013`.
- Native Windows RTX 4090 `v0.8.0-qwen38-4090-beta.5`: package
  `89f14b7b7b3b340c9afb7c37f97722b23f3dbbc122b809789c1685ff12fb111c` (`992,174,594` B), server
  `61e24366b103a89ae0d8ce2ad30a012fe6fab7cf70de1afdf8d1abd12acf4863`, config
  `0851d97937e45ccbe3233cc2e71f480f7797ed106c39e46bba3a5614dda12d2b`, build profile
  `native-v0.8.0-beta.5-rtx4090`.
- Native Windows RTX 3090 `v0.8.0-qwen38-3090-beta.5`: package
  `873bbba30f9d63f3d43e4e93222b846ee7a451d23eefadcee2838612de8753b9` (`1,011,129,509` B), server
  `2734d0e2583d67bafca35cbf498feafda9fd47dbef58c758a27da1dc5d59e158`, config
  `af98423ff7f3eca5c2621ab08a1e2b39f311a0af9eb7d91c1786882012037c46`, build profile
  `native-v0.8.0-beta.5-tc-rtx3090`.

**Qualification in v0.21.0:** All three runtimes are carried byte-identical from `v0.20.0`; the
[`v0.20.0` qualification](../releases/v0.20.0/qualification.json) records the original component
measurements for those exact runtime bytes, and `v0.21.0` makes no new runtime performance, quality,
or durability measurement claim.

The [release notes](../releases/v0.21.0/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.21.0/qualification/client-components.json) (`92375331`) select
upstream release `469595507` (`2026-12-04T19:07:14Z`), commit
`a9fcb2a51bc7fc9f35796d872ade47c9298e114e`, tree `f83adc2b5f70f65be432be8fffb2fdc18a0bf31c`:

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `833562269` | 292505904 | `6a1e00c7cfc55019e4dd064ce34e13743f3425d16dba672d035441e683571e5b` |
| Windows x64 | `omp-windows-x64.exe` / `833562270` | 321485568 | `1d45dcd283fb75bff3582f1d7b0bfc3a9ceaa8da67a8ca3c8999342e3a1dfd78` |
| Linux x64 | `omp-linux-x64` / `833562263` | 316377264 | `4dd0a99606debdb0cc3bf374583ef687216cf977837d06c6d3cc998ce550f9f6` |

The [18.20.2→19.4.4 review](measurements/2026-12-05-omp-1944-client-upgrade-review.json)
(`d1f32cc4`, [#203](https://github.com/alphastorm/omp-ninfer/pull/203)) covers 7,286 upstream
commits across 18 stable releases (`18.20.2` through `19.4.4`). The reviewed model fragments and
`examples/manual-tunnel/fail-closed.yml` are unchanged; shared cross-process client request limits
now require a reachable stock OMP daemon (falling back to per-process limits without it), and system
instructions and the advertised `read` tool changed. On **2026-12-05**, frozen candidate
`c35c05eda9669ae773e7c37b7ae7f747b28db0c2` passed all five documented block sets (**2/10/5/7/7;
31/31 blocks**), three stock-client platform checks, both native post-route campaigns and anonymous
public installs, and independent restoration (`437.007 s` RTX 5090 hold, `538.745 s` RTX 4090
window, `1,469.7 s` RTX 3090 window; on RTX 3090: `0` HTTP `503` responses, `0` transient retries,
`5` HTTP `200` fanout responses, `2` committed compactions, and two-request subagent and session
overlap of `31.815 s` and `20.924 s` inside
[`rtx3090-public-install.json`](../releases/v0.21.0/acceptance/rtx3090-public-install.json)).
Acceptance does not separately prove shared queueing through the stock daemon. The closed product
council (`CR-20261205T051912Z-1919cbfc-product`, reviewing guide candidate `1919cbfc`, before the
two stock-19.4.4 acceptance-tooling fixes in
[#211](https://github.com/alphastorm/omp-ninfer/pull/211) and
[#213](https://github.com/alphastorm/omp-ninfer/pull/213) and the verifier link fix in
[#214](https://github.com/alphastorm/omp-ninfer/pull/214) before tagging `6aa833ce`; deferred
product residuals in
[#207](https://github.com/alphastorm/omp-ninfer/issues/207)–[#210](https://github.com/alphastorm/omp-ninfer/issues/210))
binds the [review ledger](../releases/v0.21.0/review/runtime-ledger.json) (`c34f000a`). Promoting an
existing production deployment to these components is a separate operator decision and is not part
of this release. See the [notes](../releases/v0.21.0/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.21.0/manifest.json),
[qualification](../releases/v0.21.0/qualification.json),
[route receipts](../releases/v0.21.0/acceptance/documented-routes.json),
[composition](../releases/v0.21.0/acceptance/composed-external-installation.json), and
[restoration](measurements/v0210-acceptance-restoration.json).

## v0.20.0 — tool-call delimiter recovery, split-free warm prefill, and stock OMP 18.20.2

Published **2026-11-17** (annotated tag `v0.20.0` → `c673a7da5c65bdea6bcb51568a62372308dffa2c`,
GitHub release ID `448683196`) as GitHub `Latest`, succeeding `v0.19.0` (published 2026-11-13, tag
`571b0789e6e0d38cf09996163da45f46cac1a65d`). All three runtime components were re-cut for this
release from one fork source on upstream `Neroued/ninfer` master `64d10fbf`:
`ca4c39179921e85defa9141db5fff7c2b05d7136`, which is fork `main` `8d0018ac` plus forks
[#131](https://github.com/alphastorm/ninfer/pull/131), [#132](https://github.com/alphastorm/ninfer/pull/132),
[#133](https://github.com/alphastorm/ninfer/pull/133), [#134](https://github.com/alphastorm/ninfer/pull/134),
[#135](https://github.com/alphastorm/ninfer/pull/135) and
[#137](https://github.com/alphastorm/ninfer/pull/137).

- RTX 5090 container `v0.7.0-qwen38-5090-beta.9`: image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:dc89893b90db89fe44b9605c4adca76ec5eb2a9dd314c68f284fa2fcbbe47ca6`
  on reused base `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
  / `runtime-base-a87de361-20261103`, server
  `06c73e9800b1911e89f0cbf825324f767dcdc4abfd4a497f51fc031b5e3d69b8`, archive
  `4ada5a1a3a4f602a9d4d9407b4c18c3625ea63ed4ce39191a1149b2c9a8b42f1` / `580,025,682` B, source
  archive `runtime-source-ca4c3917.tar.gz` on tag `v0.7.0-qwen38-5090-source.9`
  `3bcfa8ffc42eee643845fab0eec829021b4c79d7f904fca1c5d2e4966668643a`, image receipt release
  `v0.7.0-qwen38-5090-runtime-beta.9`, unchanged profile `qwen38-5090-v0.13.0` and config
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host store
  `checkpoints-v020` mounted at container path `/checkpoints-v013`.
- Native Windows RTX 4090 `v0.8.0-qwen38-4090-beta.5`: package
  `89f14b7b7b3b340c9afb7c37f97722b23f3dbbc122b809789c1685ff12fb111c` (`992,174,594` B), server
  `61e24366b103a89ae0d8ce2ad30a012fe6fab7cf70de1afdf8d1abd12acf4863`, config
  `0851d97937e45ccbe3233cc2e71f480f7797ed106c39e46bba3a5614dda12d2b`, build profile
  `native-v0.8.0-beta.5-rtx4090`. No RTX 4090 `beta.4` component was published; that name is
  retired.
- Native Windows RTX 3090 `v0.8.0-qwen38-3090-beta.5`: package
  `873bbba30f9d63f3d43e4e93222b846ee7a451d23eefadcee2838612de8753b9` (`1,011,129,509` B), server
  `2734d0e2583d67bafca35cbf498feafda9fd47dbef58c758a27da1dc5d59e158`, config
  `af98423ff7f3eca5c2621ab08a1e2b39f311a0af9eb7d91c1786882012037c46`, selected build profile
  `native-v0.8.0-beta.5-tc-rtx3090`.
- The shared container version 3 model `81f924d4` (`20,437,521,664` bytes, revision `1cbd84e7`) is
  unchanged.

**Runtime changes in v0.20.0:** The unconstrained Qwen tool-call parser, reached only by requests
that opt into unconstrained tool calls, recovers calls whose argument values contain a literal
closing parameter tag or an unmatched parameter opener (durable parser codec `qwen-parser/2`).
Chat-template markers no longer force prefill or Replay chunk boundaries, in line with upstream
`77418cfec` ([fork #134](https://github.com/alphastorm/ninfer/pull/134); durable identity codec
`qwen-identity/2`). The vendored xgrammar takes upstream NInfer commit `8e464812`
([fork #137](https://github.com/alphastorm/ninfer/pull/137)). The RTX 4090 package gains the bounded
pressure-save retries of [fork #122](https://github.com/alphastorm/ninfer/pull/122). Checkpoints
written by earlier releases are refused as `Incompatible/FingerprintMismatch`, so each saved
session prefills once after the upgrade; an earlier binary refuses the new checkpoints the same
way.

**Qualification in v0.20.0:** The RTX 5090 exact-source release-candidate batch passed all 12
phases; on the published image the lane gate measured **192.90 tok/s** decode and an exact cold
130,048-token retrieval in **56.62 s**
([`rtx5090.json`](../releases/v0.20.0/qualification/rtx5090.json) `0b61cc36`). Only `1/80`
determinism and `23/84` counted-role outputs matched the sealed `beta.8` incumbent, so the
1,120-prompt `EXP-085` screen ran and passed (secret-leak ratio `1.0386`, upper bound `1.0888`
against `1.1`). Both native lanes passed all 15 managed native phases on the exact shipping
packages; neither held identity-first (`0/80` determinism outputs byte-identical), so each ran and
passed the 1,120-prompt screen (RTX 4090 `0.9857` / `1.0265`, RTX 3090 `1.0365` / `1.0849`). RTX 4090
measured **252.74 tok/s** `C1` decode and **83.45 s** retrieval
([`rtx4090.json`](../releases/v0.20.0/qualification/rtx4090.json) `5c189f86`) and **174.6 tok/s**
weighted over the 84-case speed suite, `0.999` of its incumbent; RTX 3090 measured
**226.33 tok/s** and **188.32 s**
([`rtx3090.json`](../releases/v0.20.0/qualification/rtx3090.json) `8b801b7c`) and **155.8 tok/s**
weighted, `1.006` of its incumbent.
Card parity passed unwaived at `83/83` positions on both lanes, and the upgrade receipts cover a
running upgrade, a forced-start rollback and an interrupted-install repair from RTX 4090 `beta.3`
and RTX 3090 `beta.4`.

The [release notes](../releases/v0.20.0/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.20.0/qualification/client-components.json) (`0f92e915`) select
upstream release `445558988` (`2026-11-14T20:08:51Z`), commit
`7c49c11aa5bbaf3f418406583096168ad5b8c6dc`, tree `bc176229265a781c3b502673566328bcb473466c`:

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `748638313` | 224277648 | `e2de0974ce581bfcf2044ea795c712fa240fdf8304f7bdb4b3d81b154d2b57fc` |
| Windows x64 | `omp-windows-x64.exe` / `748638314` | 252504064 | `6dbb8ac30106f163fcb61d818e6756799a816cb58d63fc3e11a0d7af56abfb90` |
| Linux x64 | `omp-linux-x64` / `748638308` | 288860336 | `f34cfa57311ed67a45f01bb1a21519cad4d74875d181316f00fa0cd6a4abcaaa` |

The [18.20.0→18.20.2 review](measurements/2026-11-16-omp-18202-client-upgrade-review.json)
(`cc01239b`) covers 552 upstream commits, including 18.20.1. On **2026-11-17**, frozen candidate
`f9b95b820f2b87d2ec82d1994ed244df5253af6f` passed all five documented block sets (**2/10/5/7/7;
31/31 blocks**), three stock-client platform checks, both native post-route campaigns and anonymous
public installs, and independent restoration (`416.888 s` RTX 5090 hold, `516.099 s` RTX 4090
window, `2,023.852 s` RTX 3090 window; on RTX 3090: `0` HTTP `503` responses, `0` transient
retries, `5` HTTP `200` fanout responses, `2` committed compactions, and two-request subagent and
session overlap of `29.186 s` and `16.436 s` inside
[`rtx3090-public-install.json`](../releases/v0.20.0/acceptance/rtx3090-public-install.json)). The
closed engine council (`CR-20261116T051524Z-ca4c3917`, residuals in
[fork #138](https://github.com/alphastorm/ninfer/issues/138)) and product council
(`CR-20261117T112545Z-f9b95b82-product`, residuals in
[#196](https://github.com/alphastorm/omp-ninfer/issues/196)) bind the
[review ledger](../releases/v0.20.0/review/runtime-ledger.json) (`533b89e1`). Promoting an existing
production deployment to these components is a separate operator decision and is not part of this
release. See the [notes](../releases/v0.20.0/NINFER_RELEASE_NOTES.md),
[route receipts](../releases/v0.20.0/acceptance/documented-routes.json), and
[composition](../releases/v0.20.0/acceptance/composed-external-installation.json).

## v0.19.0 erratum, 2026-11-14 — component provenance wording in five acceptance strings

Five descriptive strings in the published `v0.19.0` evidence describe the runtime components
incorrectly. The manifest, the receipts, every hash and every pin are correct and unaffected; the
tagged tree is not edited.

| File | Field | Published wording | Fact (`releases/v0.19.0/manifest.json`) |
| --- | --- | --- | --- |
| `releases/v0.19.0/qualification.json` | `documented_route_acceptance.scope` | "both newly cut beta.4 native public installs"; "the current one-source N cuts" | Only the RTX 3090 native was cut for this release (`v0.8.0-qwen38-3090-beta.4`). The RTX 4090 native is `v0.8.0-qwen38-4090-beta.3`, carried unchanged from v0.18.0. |
| `releases/v0.19.0/acceptance/composed-external-installation.json` | `client.note` | "all three runtime components were rebuilt from one N source" | The three components bind three source commits: RTX 5090 `41f89b31`, RTX 3090 `15c3e395`, RTX 4090 `48c8ac46`. |
| `releases/v0.19.0/acceptance/composed-external-installation.json` | `mode` | "new beta.4 native packages" | One new native package (RTX 3090 beta.4). |
| `releases/v0.19.0/acceptance/composed-external-installation.json` | `runtime_qualification.rtx4090-windows-native.scope` | "Current exact-source published beta.4 component qualification"; "restored promoted canonical instance" | The RTX 4090 component is the carried beta.3 with its v0.18.0 qualification; it was not promoted in this release. |
| `releases/v0.19.0/acceptance/documented-routes.json` | `mode` | "both promoted beta.4 native lanes" | Both native lanes were restored after their windows; only the RTX 3090 lane is beta.4. |

The [v0.19.0 release notes](../releases/v0.19.0/NINFER_RELEASE_NOTES.md) and the v0.19.0 record
below state the carried RTX 4090 component and the two cut sources correctly. One review
disposition in `releases/v0.19.0/review/runtime-ledger.json` also mentions
`v0.8.0-qwen38-{3090,4090}-beta.4` component notes; it was written before the RTX 4090 cut was
withdrawn, and no RTX 4090 beta.4 component was published.

The five strings were written by a private evidence collector copied from the previous release
with its identifiers substituted; no check read them. From the next release the composer
generates each component's provenance from the manifests, the collector writes no provenance
prose, and the verifier refuses evidence prose that makes a provenance claim of its own.

## v0.19.0 — bounded pressure saves, RTX 3090 beta.4, and stock OMP 18.20.0

Published **2026-11-13** (annotated tag `v0.19.0` → `571b0789e6e0d38cf09996163da45f46cac1a65d`) as
GitHub `Latest`, succeeding `v0.18.0` (published 2026-11-12, tag
`248953aa5764eaa3dbae6280a53a66a7a4f87c53`). The release binds two fork sources with identical
serving source plus one carried native component on upstream `Neroued/ninfer` master `64d10fbf`:
RTX 5090 `v0.7.0-qwen38-5090-beta.8` from `41f89b310b443481db5917a01a2b45e49f85e723` (fork `main`
`8b3f498f` bounded pressure saves plus a test-only fixture correction and the native `beta.4`
identity bump; image
`ghcr.io/alphastorm/ninfer-runtime@sha256:c3ec151b992b4989c850a856aebaa463b5bf5728a60aa084906888ce40db6b71`
on reused base `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
/ `runtime-base-a87de361-20261103`, server
`147da36b05c2795fb50bb0a38f9756f782f0b05ae08e4fed34a3f58b56c2eec0`, archive
`1cff1d73a3d77e0affb53524f75b9be537d955217fff0e4cb0a5577edf9d3378` / `580,050,352` B, source archive
`runtime-source-41f89b31.tar.gz` on tag `v0.7.0-qwen38-5090-source.8`
`79ca0fbab6496c7a02010dee594a3bd3ee96065b4283df254a29e6c688c73674`, image receipt release
`v0.7.0-qwen38-5090-runtime-beta.8`, profile `qwen38-5090-v0.13.0`, config
`751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host store
`checkpoints-v019` mounted at container path `/checkpoints-v013`), re-cut native Windows RTX 3090
`v0.8.0-qwen38-3090-beta.4` from descendant `15c3e3959c0a6167f799e9383482ec4e03db9cad` (adding only
the native qualification managed-`C1` power-check fix and corrected Windows release note in
[fork #126](https://github.com/alphastorm/ninfer/pull/126); package
`62b9effd87c63e22af76b46171ea34d8b45ed55eed113b2f1be8fd24aab7a785`, server
`2c25588ec5772562ecfe95d25d9221097f85ab67ee51f2a57c70790a55f6f180`, config
`6e4c6fc23946aa1bcbcb165779744853376a44c31406f4b994f96ace7ab62930`, selected build profile
`native-v0.8.0-beta.4-tc-rtx3090`), and **carried unchanged** native Windows RTX 4090
`v0.8.0-qwen38-4090-beta.3` from `v0.18.0` (source `48c8ac4644322f024b5c3bd5b657af5874567251`,
package `ac41700ac2bb9fb171188f35e73481cfd9f1140c5781320b1e6304ee760d7166`, server `a5266ae6`,
config `b71a2cff`, build profile `native-v0.8.0-beta.3-rtx4090`, keeping its byte-identical
`v0.18.0` component qualification; it does **not** include bounded pressure saves and re-cuts with
the next engine freeze). The shared container version 3 model `81f924d4` (`20,437,521,664` bytes,
revision `1cbd84e7`) is unchanged.

**Bounded pressure-save refusal and same-profile identity-first rule:**
[Fork #122](https://github.com/alphastorm/ninfer/pull/122) bounds an unsettled pressure save on RTX
5090 `beta.8` and RTX 3090 `beta.4` to six retries or 10 seconds when refused for a retryable reason
(`capacity` — full volume or filesystem quota `ENOSPC`, `EDQUOT`, Windows errors `112`, `39`, `1295`
— `io`, or `stale_tag`), emitting one `pressure` / `abandoned` receipt and releasing its
continuation instead of latching admission behind the outstanding save; store-quota refusals
(`--session-checkpoint-quota-mib`, reason `quota`) are terminal on the first refusal without retries
and emit only `save` / `refused` / `quota` (deferred coordinator residuals sit in
[fork #123](https://github.com/alphastorm/ninfer/issues/123), and native harness diagnostic gaps in
[fork #127](https://github.com/alphastorm/ninfer/issues/127)). Under
[#171](https://github.com/alphastorm/omp-ninfer/pull/171) and
[`native-identity-decision.json`](../releases/v0.19.0/qualification/native-identity-decision.json)
(`856ac8d2`), RTX 3090 `beta.4` `tc` passed same-profile identity-first admission against sealed
published `beta.3` `tc` (`80/80` sealed determinism and `84/84` complete-ABBA speed cases
byte-identical at weighted `0.9997` / min `0.9975` in
[`rtx3090-windows-native.identity-proof.json`](../releases/v0.19.0/qualification/rtx3090-windows-native.identity-proof.json)
`a0e9086b` and [`rtx3090-speed.json`](../releases/v0.19.0/qualification/rtx3090-speed.json)
`a9df66a1`). Product PRs [#163](https://github.com/alphastorm/omp-ninfer/pull/163)–[#170](https://github.com/alphastorm/omp-ninfer/pull/170)
and [#174](https://github.com/alphastorm/omp-ninfer/pull/174) enforce `60 GiB` window and `10 GiB`
public-install free-space floors, fail native acceptance windows on HTTP `503`, checkpoint write
errors, or incomplete/refusing `Stop`, retire passed window checkpoint stores with
`retirement.json`, write
recovery journals atomically, keep restoration running across evidence-write failures, revalidate
resolved `--checkpoint-dir` paths, and report RTX 5090 restoration only when it ran.

The [release notes](../releases/v0.19.0/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.19.0/qualification/client-components.json) (`e4195af5`) select
upstream release `443638329` (`2026-11-12T23:40:30Z`), commit
`c308970263ae13744ea15ab67302e3dac840e266`, tree `ba890953dd69eb4bf73bb7233bbe50ccfacd6912`:

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `741515219` | 223369360 | `2b1309b06a743ae939708f939b63f75c7a436ed08c7953309f0e387e0c793ead` |
| Windows x64 | `omp-windows-x64.exe` / `741515221` | 251502592 | `1b6c7bda8241bc7d948495539f90ec47e6f30d1fec72b6ee097a67a1fc8d8e48` |
| Linux x64 | `omp-linux-x64` / `741515208` | 287484080 | `c8694be8c6e6a1f45e3636dd8a8e9eaa78878ad629a89000b403ec5e456d3f89` |

`SHA256SUMS.txt` is asset `741515226`, `844` bytes, SHA-256
`eb25eb06cc07d57eeb654c4e41cd0b05d19c49d1fe24d6851ed213e5d1f0614a`
([18.18.7→18.20.0 review](measurements/2026-11-13-omp-18200-client-upgrade-review.json) `78b72e46`,
`1,140` commits / `1,063` changed paths). On **2026-11-13**, frozen candidate
`6b22f219c7298db4b8fa5c2bc7bb33eb7a37799f` passed all five documented block sets (**2/10/5/7/7;
31/31 blocks**), three stock-client platform checks, both native campaigns and anonymous public
installs, audited checkpoint-store retirement, and independent restorations on their first attempts
without a waiver (`402.128 s` RTX 5090 hold, `517.0 s` RTX 4090 window, `1,339.4 s` RTX 3090 window;
on RTX 3090: `0` HTTP `503` responses, `0` queue timeouts, `0` checkpoint write errors, complete
managed `Stop` with `0` refused sessions, `5/5` HTTP `200` on four-way `C2` fanout, and `2/2`
committed compactions in proof `9759ea5f` inside
[`rtx3090-public-install.json`](../releases/v0.19.0/acceptance/rtx3090-public-install.json)). Closed
runtime council (`CR-20261113T063918Z-41f89b31`),
focused native delta review, and product council (`CR-20261113T192727Z-6b22f219-product`) bind the
[review ledger](../releases/v0.19.0/review/runtime-ledger.json) (`2b43fc7a`); deferred product
follow-ups are tracked in [#176](https://github.com/alphastorm/omp-ninfer/issues/176). See the
[notes](../releases/v0.19.0/NINFER_RELEASE_NOTES.md),
[route receipts](../releases/v0.19.0/acceptance/documented-routes.json), and
[composition](../releases/v0.19.0/acceptance/composed-external-installation.json).

## v0.18.0 — unified engine native re-cut and stock OMP 18.18.7

Published **2026-11-12** (annotated tag `v0.18.0` → `248953aa5764eaa3dbae6280a53a66a7a4f87c53`),
succeeding `v0.17.0` (published 2026-11-10, tag
`97dea2f00bce385e7fb80c4fddeb38a8f5897385`, GitHub release ID `440594229`); superseded by `v0.19.0`
on 2026-11-13. All three runtime lanes
bind one frozen fork engine commit `F4` (`48c8ac4644322f024b5c3bd5b657af5874567251` in
`alphastorm/ninfer`, stacked on fork `main` `b871996a` / `F3` `e0971faf` on upstream
`Neroued/ninfer` master `64d10fbf`): RTX 5090
`v0.7.0-qwen38-5090-beta.7` (tag commit `48c8ac4644322f024b5c3bd5b657af5874567251`, image
`ghcr.io/alphastorm/ninfer-runtime@sha256:496195ecd6cf1f50fcd9dc62cf7b51787f599cc2b196e194baf050c4b149e119` on base
`ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3` / `runtime-base-a87de361-20261103`, server
`804ef8ac6d062dc8da8784ba3f52e5cece2178a5f5bc46cb2c7bc1d3e8937fe3`, archive `823d9357f90051564068a8504695a0ec57eb4016681bfd83097f453fcf9eb6ae` /
`580,020,196` B, source archive `runtime-source-48c8ac46.tar.gz`
on tag `v0.7.0-qwen38-5090-source.7` `7ced9ab1d163e7ac7220752790cc09a53e6863ecbb2fdaf81e4f1d422a67b33d`, image receipt release
`v0.7.0-qwen38-5090-runtime-beta.7`, profile `qwen38-5090-v0.13.0`, config
`751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host store `checkpoints-v018` mounted at container path
`/checkpoints-v013` to match the container server's `--session-checkpoint-dir` flag) and rebuilt
native Windows RTX 3090 / RTX 4090 `v0.8.0-qwen38-{3090,4090}-beta.3` (tag commits
`48c8ac4644322f024b5c3bd5b657af5874567251` / `48c8ac4644322f024b5c3bd5b657af5874567251`, packages
`bf1ceaa9eb522a8c8d9372bec475d6e4e4666e6a995302cd20035e80ae3e5edd` / `ac41700ac2bb9fb171188f35e73481cfd9f1140c5781320b1e6304ee760d7166`, servers
`e571328699be41d90eff8743d94da26e8f587e48bc32f618013625af7ad0bfe0` / `a5266ae676305cc56086df6d3b8dc8968be110b3cf0eb7b18147adafc2f66d22`, configs
`674d52609e22de54a5db20001e25fdd97cd600d498551ecfe48efa53964fc3ac` / `b71a2cff25d671703106474d86fe6a808dc803db28703b6fd7740013fcfee278`, build profiles
`native-v0.8.0-beta.3-tc-rtx3090` / `native-v0.8.0-beta.3-rtx4090`). The shared
container version 3 model `81f924d4` (`20,437,521,664` bytes, revision `1cbd84e7`) is unchanged.

The runtime delta brings `v0.17.0`'s `F3` bounded resume/fresh admission, pressure-work waits,
serving robustness, and host-NFC changes to both native lanes and adds `F4`'s fork fixes across all
three lanes: Device-staged durable checkpoint export when the Host arena is full
([fork #89](https://github.com/alphastorm/ninfer/issues/89), folding
[#84](https://github.com/alphastorm/ninfer/issues/84);
[PR #109](https://github.com/alphastorm/ninfer/pull/109) `3213508fe`), off-worker export/import
prepares held to an operation-free boundary with budget-free `>= 100 ms`-spaced pressure-busy
retries ([PR #111](https://github.com/alphastorm/ninfer/pull/111) `33088ad2c`), bounded `K = 4`
fresh-admission priority at context-operation boundaries
([fork #102](https://github.com/alphastorm/ninfer/issues/102);
[PR #108](https://github.com/alphastorm/ninfer/pull/108) `6ec05f211`; proxy-GPU
engineering oracle across `3/3` warm-history pairs: arrival source wait `44.576 / 45.030 / 44.999 s`
→ `0.000 s`, client TTFT `44.970 / 45.219 / 45.190 s` → `0.131 / 0.133 / 0.288 s`, `111/111` reuse,
`0` HTTP `503`, `1.0251× / 1.0211× / 1.0261×` long-prefill wall, `6/6` greedy parity), native
controller GPU-owner lease restoration on a refused `Stop`, removal postconditions, junction
containment, exact-byte package archiving, and the four-key `beta.3` variant allowlist
([PR #107](https://github.com/alphastorm/ninfer/pull/107) `2454c0629`,
[#91](https://github.com/alphastorm/ninfer/pull/91),
[#87](https://github.com/alphastorm/ninfer/issues/87),
[#90](https://github.com/alphastorm/ninfer/issues/90)), upstream malformed tool-history regression
vectors ([PR #106](https://github.com/alphastorm/ninfer/pull/106) `92209112`), and the `Group64`
`A8` build-profile configure guard and Apache-2.0 kernel attribution
([PR #112](https://github.com/alphastorm/ninfer/pull/112) `fd95455df`).

**Bound release selections:**

- `F4` includes the default-`OFF` `sm_86`/`sm_89` small-T tensor-core verify kernel

  ([PR #104](https://github.com/alphastorm/ninfer/pull/104) `03b477c33` / preview `d534923c`,

  `T=8/16`), guarded by `-tc` in `NINFER_BUILD_PROFILE` and attributed to `ashalliants/ninfer-3090`

  `4a178c4b1fd78555b5efd9b07d10d5b1946ca3ad`. Only the RTX 3090 `tc` profile enables it

  ([release notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md)).
- Selected native profiles `native-v0.8.0-beta.3-tc-rtx3090` (RTX 3090,
  `powered`, `466586d9ad2ae334b4430e5e55569d0b05af2d6207134af21d558530146350c9`,
  weighted `1.537x` / min `1.350x`) and
  `native-v0.8.0-beta.3-rtx4090` (RTX 4090,
  `powered`, `531c5ed1c67bef4e88f266ae991cd358b2c5740e373238fcfc9fd1f358320d28`,
  weighted `1.000x` / min `0.999x`) ship under the
  bound selection decision and `qualification/native-speed-decision.json`
  (`26ce10a37d2e45c27dae0e33db71829f723bb899bb85311eb68178494cb4adf3`); identity evidence is in the
  [release notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md).
- RTX 5090 cadence-only prefill pacing remains default-off (`--prefill-stall-budget-ms 0
  --decode-rounds-per-prefill 0`) in `qwen38-5090-v0.13.0` (configuration SHA-256 `751d22dc`)
  after failing 3 of 6 preregistered bars
  ([release notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md)).

**Excluded candidates and disclosed residuals:** `sm_120` `Group64` `A8` prefill
([PR #105](https://github.com/alphastorm/ninfer/pull/105) `93348eb9`, closed unmerged) was killed
at the `K1` cold-L2 prefill-speed prescreen (`0.784860×` at `512`-token pass width and `0.983623×`
at `1,024`-token pass width, below the `1.00×` kill bar); restricted tool-argument copy drafting
(`+5.2439%` to `+7.6563%` for `Mode A` and `+4.7949%` to `+7.3278%` for `Mode B` at `m = 4.631`
baseline committed tokens per neural round; `+6.6167%` to `+9.6008%` and `+6.4980%` to `+10.1177%`
at rebased `m = 3.875` across `2,998` turns, below the `+15%` session-decode bar) is not shipped.
The request-level HTTP `503` half of [fork #89](https://github.com/alphastorm/ninfer/issues/89) did
not reproduce on the proxy GPU (`3` fixtures) or the pre-cut default RTX 3090 probe; on the
selected `beta.3` RTX 3090 `C2` `tc` lane, it reproduced in acceptance only under host
system-drive exhaustion in attempt 2 and did not reproduce with free space in attempt 3
(`2` committed compactions in `747.00` s,
zero HTTP `503` responses, compaction receipt
`cfa89628`), while its pressure-save deferral residual and the
[Neroued/ninfer#434](https://github.com/Neroued/ninfer/issues/434) per-rotation fresh-window
consumption while a pressure save is outstanding or no lane is free remain recorded in
[fork #89](https://github.com/alphastorm/ninfer/issues/89) and
[fork #103](https://github.com/alphastorm/ninfer/issues/103).

The [release notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.18.0/qualification/client-components.json) (`210660f4`)
select upstream release `440868478` (`2026-11-10T20:23:32Z`), commit
`e325ffc73ab86e03bdd20a91b77d8e2b3964c906`, tree `9ba2abe1f1dd7c64b8d3f99dc0e41d689d96886c`:

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `732828892` | 221982864 | `0cecaac781d3c37f32ff7ecf3b6ba94842e7f058358e4748d5071d772f0aa4df` |
| Windows x64 | `omp-windows-x64.exe` / `732828893` | 250108928 | `4a6e39ea34633e03d07a1543ba30842362311f920341378433aa31b6c1404491` |
| Linux x64 | `omp-linux-x64` / `732828896` | 286136496 | `ea6c216feb260a3766a591760aad06bdc608efd5c632912603f5ccb41b0a4bb1` |

`SHA256SUMS.txt` is asset `732828898`, `844` bytes, SHA-256
`9a33908bc535d1fdc28997cd26f3056fb581558f8b0e812988ffd486f0112606`. The
[18.18.6→18.18.7 review](measurements/2026-11-11-omp-18187-client-upgrade-review.json) (`64`
commits / `145` changed paths) records that on Windows (`process.platform === "win32"`), `18.18.7`
changes the rendered `bash` tool description sent to the model when `bash` is advertised and
updates `cmd`/MSYS path dispatch, while `scripts/hosts/omp-client-probe.py` invokes `omp` with
`--tools read` and does not separately probe `bash` or `edit` beyond the `31`-block route
acceptance. Component cuts and current qualification passed; runtime and product councils closed
by disposition. On 2026-11-12, candidate `2a735da0367214b35a325f61865fb47f0ce872c7` passed all five
documented block sets (**2/10/5/7/7; 31/31 blocks**) and three stock-client platform checks.
RTX 5090 restoration passed after a **406.876 s** hold; RTX 4090 passed on its initial window and
RTX 3090 passed every phase on its third execution without a waiver. On RTX 3090, attempt 1 failed
its post-route stock OMP subagent check on malformed `task` tool arguments (five calls rejected for
missing `context`) and restored; attempt 2 ran while the host's system drive was full (`0.39 GiB`
free when measured afterwards; `27` checkpoint writes failed with OS disk-full error `112`, checkpoint saves were refused
for `capacity`, admission waited behind an unsettled checkpoint save across `4` HTTP `503`
`deferred by a pending checkpoint save` timeouts before a **900 s** compaction timeout,
`Control-Release.ps1 -Action Stop` refused **9** sessions, and empty-session `Start`/`Stop`
recovery restored the installed lane); the founder-authorized third execution in fresh workspaces
with an enforced **60 GiB** free-space floor (`63.08` GiB free, recorded in shared native driver
`accept-rtx4090-route.py`'s single `--attempt 2` rerun slot because the frozen driver accepts only `--attempt 1|2`) passed every phase, including public
install and independent restoration (`1,439.367` s window).
The closed runtime and product councils bind the
[review ledger](../releases/v0.18.0/review/runtime-ledger.json) (`05c6b207`); deferred product
residuals are tracked in [#161](https://github.com/alphastorm/omp-ninfer/issues/161). See the
[notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md),
[route receipts](../releases/v0.18.0/acceptance/documented-routes.json), and
[composition](../releases/v0.18.0/acceptance/composed-external-installation.json).

## v0.17.0 — bounded resume admission, serving robustness, and stock OMP 18.18.6

Published **2026-11-10** (`2026-11-10T16:10:46Z`, GitHub release ID `440594229`, annotated tag
`v0.17.0` → `97dea2f00bce385e7fb80c4fddeb38a8f5897385`), succeeding `v0.16.2` (published
2026-11-04); superseded by `v0.18.0` on 2026-11-12. The release binds published RTX 5090 `v0.7.0-qwen38-5090-beta.6` (release
ID `440258810`, server `dc86e101`, image `7a19576b` on reused base `28857182` /
`runtime-base-a87de361-20261103`, source archive release `v0.7.0-qwen38-5090-source.6` ID
`440260408`, image receipt release `v0.7.0-qwen38-5090-runtime-beta.6` ID `440262722`) from release
source F3 `e0971faf221204047d5a4ed834e4e298740cee17` ([fork PR #101](https://github.com/alphastorm/ninfer/pull/101))
on upstream `Neroued/ninfer` master `64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, unmodified upstream
OMP **18.18.6** (`9058ab9d`, tree `fd379b65`, release `439766193`), and unchanged published native
RTX 3090 / RTX 4090 `v0.8.0-qwen38-{3090,4090}-beta.2` packages at source
`a87de3613c17bced777b446fb545f872d8395ec1` (packages `97a8e634` / `d9b10b47`, servers `15a4db46` /
`ffee91bf`). The shared v3 model `81f924d4` (20,437,521,664 bytes, revision `1cbd84e7`) and serving
policy stay fixed, with RTX 5090 using isolated host checkpoint directory `checkpoints-v017`
mounted at `/checkpoints-v013`.
The exact-source runtime RC passed all `12/12` phases (`66` historical host, `54` current host
including `35/35` EngineCore and Scheduler regressions, `11` dense real-model tests, `1` overlap
test); `664` build artifacts and all `3` package outputs matched bit for bit across the same-path
double build, and the published-image lane receipt (`11fde294`) passed at **181.92 tok/s** server /
**180.40 tok/s** wall decode and **56.63 s** cold exact 130,048-token retrieval (**2,296.5 tok/s**
wall, **56.53 s** server). Source/protocol evidence and historical native qualification remain
distinct from product acceptance.

On **2026-11-10**, candidate `076bbe4f5abd68c8a0a1ba2efa0d08e881970e11` passed all five documented
routes (**2/10/5/7/7; 31/31 blocks**) and three exact stock clients. RTX 5090 accepted and
all-attempt hold **408.213 s** (one production window); the same healthy incumbent image/container,
restart policy, and checkpoint mounts were restored. RTX 4090's **508.420 s** campaign, `C1` fleet
probe, public install (`already_installed`, exact bytes, unchanged pointers), and independent
restoration passed. RTX 3090's seven blocks, four-way `C2` fleet/fanout, and parallel stock OMP
overlap at limit 2 passed before its **1,727.696 s** campaign failed at `native-probes` compaction
(`900 s` timeout, eight HTTP `503` queue timeouts, two HTTP `499` cancellations, `0` resident
work); managed Stop then returned `graceful_incomplete_shutdown` (saved `2` / skipped `5` / refused
`3`, reason `capacity`). A new exact-subject
[founder waiver](../releases/v0.17.0/qualification/rtx3090-route-waiver.json) (`19f2c0ef`) retains
that failure. Lead recovery (`fabb50de`) restored the stopped original lane gracefully at 370 W with
no refused sessions and an identical canonical cross-lane census (`db1634a7`); native behavior
completion, structured-outage acceptance, a passing wrapper restoration audit, and anonymous
public-install acceptance are not claimed. RTX 3090 users should keep `v0.16.2` or restart the lane
after long sessions until a native re-cut is qualified.

The closed runtime/product councils and waiver-focused review bind the
[review ledger](../releases/v0.17.0/review/runtime-ledger.json) (`5f8d6e4a`); deferred tooling work
is [#149](https://github.com/alphastorm/omp-ninfer/issues/149). The
[notes](../releases/v0.17.0/NINFER_RELEASE_NOTES.md),
[route receipts](../releases/v0.17.0/acceptance/documented-routes.json), and
[composition](../releases/v0.17.0/acceptance/composed-external-installation.json) retain scope.
Founder-owned publication completed on 2026-11-10; review approval and immutable evidence pins are
separate gates.

The [release notes](../releases/v0.17.0/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.17.0/qualification/client-components.json) (`d840d5e5`) select
upstream release `439766193` (`2026-11-09T23:30:49Z`), commit
`9058ab9d229663e229e2867824ba6df6f21e9e59`, tree `fd379b65368a20c7648d97f2c2b99cc03e019254`.

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `729375455` | 221867152 | `ed2e63eb43888eb76cb1409b245b1db4557c94dfad52dc545c9aaca01ebce82d` |
| Windows x64 | `omp-windows-x64.exe` / `729375449` | 249985024 | `dfb15c27cb2ea192a94761c26aa5cd4eed54b1e0a5a85c02938ab07d769bc8f7` |
| Linux x64 | `omp-linux-x64` / `729375448` | 286021808 | `a8059b95de5eaba0b3fb6f7182842d661feae29cb2931cdbeba2986db4751ecb` |

`SHA256SUMS.txt` is asset `729375445`, 844 bytes, SHA-256
`3d11ad7277e7ad65ea76963b60c0db21d57ad7c0621a94a9379f2e851939f280`.
The [18.15.0→18.18.6 review](measurements/2026-11-10-omp-18186-client-upgrade-review.json)
(`aad29cd6`) records all four independent downloads and `2,051` commits / `3,461` changed paths.

## v0.16.2 — durable-export Host reclaim and stock OMP 18.15.0

Published **2026-11-04** (`2026-11-04T20:24:33Z`, GitHub release ID `434412723`, annotated tag
`v0.16.2` → `4012e4d7d23b5af98068d008339293bb02bfddc7`), succeeding `v0.16.0` (published
2026-11-01; the held `v0.16.1` client-only candidate remains unpublished); superseded by `v0.17.0`
on 2026-11-10. All three
runtimes bind source `a87de3613c17bced777b446fb545f872d8395ec1` on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929`: RTX 5090 `v0.7.0-qwen38-5090-beta.5` (release ID
`432317574`, server `cc99a460`, image `a0cbb8a5`, base receipt `runtime-base-a87de361-20261103`) and
native RTX 3090 / RTX 4090 `v0.8.0-qwen38-{3090,4090}-beta.2` (release IDs `434175815` /
`434179056`, packages `97a8e634` / `d9b10b47`, servers `15a4db46` / `ffee91bf`). The shared model
container version 3 `81f924d4` (20,437,521,664 bytes, revision `1cbd84e7`) and serving policy are
unchanged, including `qwen38-5090-v0.13.0`.

The runtime delta reclaims redundant Host state only after proving and protecting its durable
generation, fixing [managed-Stop capacity refusal #78](https://github.com/alphastorm/ninfer/issues/78),
reserves retirement before an export lease, aligns opt-in FP32 head identity,
makes bounded RDC builds deterministic and fixes native repair/power and state-bound gate
drivers. The published 5090 component's 661-artifact / 3-package reproducibility result is not
a product-acceptance result. The current published-image lane receipt and both native 15-phase
chains are bound; the native chains used listen.port-only scratch derivatives, not public-URL
product installs. Both 1,120-prompt quality screens pass with zero paired metric difference and
80/80 determinism per arm; fit proofs and separate running-upgrade/forced-rollback/repair
rehearsals pass (3/3 scenarios per lane).

The [founder speed decision](../releases/v0.16.2/qualification/native-speed-decision.json) requires
no regression versus published beta.1: role/all-case weighted decode **≥0.98**, every case
**≥0.95**, byte-identical normalized outputs in every required ABBA pairing. It explicitly
supersedes the earlier **1.08** weighted speedup floor for this release, not a raw-result rewrite.
RTX 3090 measures weighted **1.0003**, minimum **0.9988**, **84/84** identical; RTX 4090 weighted
**0.9996** (role and all cases), minimum **0.9989**, **115/115** identical. These pass
no-regression, not a new speedup claim.

Exact-subject founder waivers preserve three failed measurements:

| Lane / failed position | Actual candidate versus incumbent | Unchanged rule / disposition |
| --- | --- | --- |
| RTX 5090 restore position 3, `restore_0` | TTFT 0.481856409 s / 0.231568998 s; cached-minus-prompt −48/−48 | TTFT bound 0.481568998 s, exceeded by 0.000287411 s; sole TTFT miss waived; 88/88 positions judged |
| RTX 4090 restore position 4, `restore_1` | Prompt/cache 58539/58487 / 58327/58279; cached-minus-prompt −52/−48; TTFT 0.642947 / 0.5589493 s | Cache gap must not regress; only the four-token miss waived, TTFT within bound; 82/83 measured passes |
| RTX 3090 sibling position 1, `base` | TTFT 0.4975294 s / 0.2144353 s; prompt/cache 66/0 in both arms | TTFT bound 0.4644353 s, exceeded by 0.0330941 s; sole TTFT miss waived; 82/83 measured passes |

The native incumbent captures are hash-proved reused beta.1 evidence, not fresh paired runs.
The RTX 3090 waiver shorthand `sibling1` means position 1 `base`, not the later `sibling_1`
label. The [notes](../releases/v0.16.2/NINFER_RELEASE_NOTES.md) bind all five original
founder waiver/decision hashes and retain the corrected RTX 5090 overall-run diagnostic;
88 judged positions are not an overall-run pass. RTX 4090's rehearsal used a founder-approved
private harness copy changing only uncapped-power assertions
(`outer.qualified_power_limit_w == 0`, `Power() == owner_power_limit_w`); RTX 3090 used the
unmodified source harness. Runtime-council follow-ups are
[#87](https://github.com/alphastorm/ninfer/issues/87); native tooling follow-ups are
[#88](https://github.com/alphastorm/ninfer/issues/88).

On **2026-11-04**, candidate `c6fc8465611a89fd85730f0653f670d2a314a721` passed all five documented
routes (**2/10/5/7/7 blocks; 31/31**), three stock clients, and RTX 4090 native public-install,
probe and independent restoration checks
([routes](../releases/v0.16.2/acceptance/documented-routes.json) ·
[composition](../releases/v0.16.2/acceptance/composed-external-installation.json) ·
[restoration](measurements/2026-11-04-v0162-acceptance-restoration.json)).
The RTX 5090 accepted and all-attempt hold was **418.529 s** (one window); native campaign
elapsed times were **512.549 s** RTX 4090 and **1294.095 s** failed RTX 3090.
RTX 3090's seven route blocks passed before a failed structured-outage managed Stop:
`graceful_incomplete_shutdown`, saved 1 / skipped 8 / refused 1, `capacity`, reclaimed 0.
That founder-waived residual of #78 was also present in the published beta.1 runtime; v0.16.0
avoided it by timing. Behavior completion, wrapper restoration audit and anonymous public
install are not claimed. The notes bind empty-session Start/Stop owner/power recovery and
fork [#89](https://github.com/alphastorm/ninfer/issues/89) / [#90](https://github.com/alphastorm/ninfer/issues/90).
The exact-source runtime full council and focused product reviews closed by disposition;
the [closed, approved ledger](../releases/v0.16.2/review/runtime-ledger.json) binds their subjects.
Composition admits task-absence evidence, both full native-state/finish digest pairs,
admitted attempt names (at most 12 characters against the 23-character bound), and the paired
small-fixture reclaim/Stop measurements below the 900 s bound. GE-R1 adds lane-distinct archive
digests to lane-agnostic summaries; GE-R4 binds the stock-client source/download review, not live
acceptance. Deferred product work uses [#138](https://github.com/alphastorm/omp-ninfer/issues/138).
Founder-owned publication completed on 2026-11-04; review approval and immutable evidence pins are
separate gates. No old measurement, waiver or approval transfers.

The [release notes](../releases/v0.16.2/NINFER_RELEASE_NOTES.md) and
[client descriptor](../releases/v0.16.2/qualification/client-components.json) select upstream release
`430630500` (`2026-11-01T14:17:08Z`), commit `3fedf8d53267e32a6d7521ce725fdcc4a36fdc67`,
tree `48bc72ba2418c0b78163d9769e91a0d8683e642b`.

| Platform | Asset / ID | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| Darwin arm64 | `omp-darwin-arm64` / `698539455` | 215295120 | `d36dfabf0ee52d6f08efadb59c46f0349545c6f6975522417adae29646e73e34` |
| Windows x64 | `omp-windows-x64.exe` / `698539443` | 243250176 | `978846a816cb77f44a55e32b16493375ca837fbf87e0aec35a9c1c934bff0cd0` |
| Linux x64 | `omp-linux-x64` / `698539441` | 276785328 | `6737ee2415555a3656cc7b89c14d1c25c18658ee4c0fd4f7309705149ccb7b0f` |

`SHA256SUMS.txt` is asset `698539453`, 844 bytes, SHA-256
`c866af8cc5c8f04d0baee8b5a836b63419b6fa6095061685588af3a3cbe52f72`.
The [complete incremental review](measurements/2026-11-01-omp-18150-client-upgrade-review.json)
records all four independent downloads and 235 commits/257 paths after the earlier 18.14.2
review. It is not a sixth accepted route or a fresh live qualification receipt. The selected client
retains the Qwen exact guard and incomplete-summary rejection, and changes shared replay cleanup,
missing-key fallback gating, manual-compaction result delivery and optional caption accounting.
Unlike the held client patch, this release changes every runtime binary; model and serving
shapes stay fixed, and original v0.16.0 waivers remain historical only. The five routes remain
2/10/5/7/7 blocks, macOS preview and Linux WSL2-only; RTX 4090 public install/restoration passed,
while RTX 3090 retains its failed, founder-waived native campaign and separately bound lead recovery.

## v0.16.0 — native DFlash2 K7, RTX 3090 concurrency 2, and unified engine fixes

Published **2026-11-01** (`2026-11-01T14:15:43Z`, GitHub release ID `430629884`, annotated tag
`v0.16.0` → `83e2bdd5674d653428f2d4df82614fc6d4b3d304`), succeeding `v0.15.0` (published
2026-10-30) and superseding the `v0.15.1` native-DFlash2 patch referenced in the `v0.15.0` release
notes and roadmap; superseded by `v0.16.2` on 2026-11-04. All three qualified GPU
lanes bind one frozen engine source `26fa28d0e7834515508fc07ac503164a6effc820` (`26fa28d0`, tag
`rebase/ckpt-native-n16`) on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929` as `v0.7.0-qwen38-5090-beta.4`
(release ID `430030594`),
`v0.8.0-qwen38-4090-beta.1`
(release ID `430393957`),
and `v0.8.0-qwen38-3090-beta.1`
(release ID `430392894`).
The shared published model container version 3 `81f924d4` (20,437,521,664 bytes, revision
`1cbd84e7`, `qwen3_8_27b-v3.ninfer`) and unmodified upstream OMP **18.14.0** (`31147f9d`, tree
`9a63b5bf`) carry unchanged from `v0.15.0` (`v18.14.1` and `v18.14.2` are deferred to a separate
`v0.16.1` client patch).

Both native Windows 24 GB lanes switch their speculative decoding backend from MTP3 (`K=3`) to
**DFlash2 draft window 7 (`K=7`, `proposal: "artifact-default"`)** with `INT8` KV, `Q4_G64_FP16`
draft MLP `gate`/`up` weights (`473,497,600` B), host-mapped `token_embedding` (`1,350,860,800` B),
`1,024`-token prefill chunks, two extra device-state slots, and `Group64` A8 and `FP32` head logits
off:

- **RTX 4090 (`v0.8.0-qwen38-4090-beta.1`, profile `qwen38-4090-native-v0.8.0-beta.1`):**
  package `06526bdb` (`991,969,490` B), server `c6f59e9e`, public config `f00cfac9`, `C1` (one
  active request, 30 s pending timeout), `15,747.734375 MiB` (`16,512,696,320` B) shared Host
  budget, `640 MiB` admission headroom, `32,768 MiB` host floor, `60,000 ms` keep-warm, 450 W owner
  baseline. Passed `43/43` two-round EXE/DLL byte comparisons, 131,072-token `INT8` `C1`
  fit/true-cold (`1,056,964,608` B available, `22,639 MiB` peak, `32/32` tokens identical), `83/83`
  agent-probe parity (`max source_wait <= 0.0178 s`), `15/15` managed qualification phases in
  [`rtx4090.json`](../releases/v0.16.0/qualification/rtx4090.json) (`69ebf60c`, **254.27 tok/s** `C1`
  decode at **83.88%** DFlash2 acceptance, **2,139.14 tok/s** prefill, **83.35 s** exact
  130,048-token retrieval, **1,647** explicit-save and **1,650** graceful-stop cached tokens across
  **42.21 s** restart, `450 W` restored; isolated scratch-lineage rollback `not_applicable`), the
  1,120-prompt `EXP-102` powered quality screen
  ([`rtx4090-windows-native.quality-screen.json`](../releases/v0.16.0/qualification/rtx4090-windows-native.quality-screen.json)
  `6231dccd`: **PASS**, `1,120` unique prompts, `672` gate + `504` redaction pairs overlapping on
  `56` control variants, both arms `80/80` deterministic with `0` missing/error samples, `777/1,120`
  paired outputs changed, **9/9** primary bounds passed: `recall` lower `-0.0082`, `precision` lower
  `-0.0093` vs `-0.02`; `unsupported` upper `+0.0045` vs `+0.03`;
  `schema`/`tool_selection`/`tool_argument` lower `0` vs `-0.02`; `duplicate` upper `+0.0046` vs
  `+0.02`; `redaction` lower `-0.0139` vs `-0.05`; `secret_leak` ratio `1.0525`, upper `1.0985 <
  1.10`, counts `533 → 561`, not zero),
  108-role + 7-supplemental ABBA speed vs `v0.14.0` MTP3
  ([`rtx4090-speed.json`](../releases/v0.16.0/qualification/rtx4090-speed.json) `32acdecc`,
  [`rtx4090-speed-waiver.json`](../releases/v0.16.0/qualification/rtx4090-speed-waiver.json)
  `92b94c4a`: 108-case role corpus `role108` weighted **×1.2736** at `139.87 → 178.13 tok/s`, all
  `115` cases **×1.2741** at `138.94 → 177.02 tok/s`, `7` supplementals **×1.2778** / min
  **×1.0804**, `115/115` repeats per build and `43/115` cross-build byte-identical, with depth-0
  case `log-024@0` at **0.934** / `139.41 → 130.19 tok/s` below the `0.95` per-case decode ratio
  floor waived by the founder with disclosure),
  and `v0.7.0-beta.3` upgrade/rollback/repair rehearsal (**PASS 3/3 scenarios** from
  `v0.7.0-qwen38-4090-beta.3` `87038cfb` → `06526bdb`, summary `38a3a380`: `1c` running-lane
  upgrade in `211.93 s`, `2c` forced post-activation first-`Start` port-ownership refusal with
  rollback in `211.37 s` deleting `4/4` transaction-created targets, and `3c` interrupted install
  then `-RepairInterruptedInstall` deleting `4/4` targets and same-instance reinstall in `309.80 s`;
  canonical states unchanged, `450 W` restored; no product-route acceptance is inferred).
- **RTX 3090 (`v0.8.0-qwen38-3090-beta.1`, profile `qwen38-3090-native-v0.8.0-beta.1`):**
  package `040d5923` (`1,008,976,979` B), server `72cd776b`, public config `cbe67aae`, **`C2` (two
  active requests sharing one 131,072-token `INT8` KV pool, 180 s pending timeout,
  `ninfer-native-3090: 2` in `fail-closed.yml`)**, `20,867.734375 MiB` (`21,881,405,440` B) shared
  Host budget, `768 MiB` admission headroom, keep-warm off, 350 W serving cap / 370 W restored.
  Passed `43/43` two-round EXE/DLL byte comparisons, `EXP-101` 1,120-prompt powered quality screen
  ([`rtx3090-windows-native.quality-screen.json`](../releases/v0.16.0/qualification/rtx3090-windows-native.quality-screen.json)
  `671659f0`: **PASS**, `1,120` unique prompts, `672` gate + `504` redaction pairs overlapping on
  `56` control variants, both arms `80/80` deterministic with `0` missing/error samples, `771/1,120`
  paired outputs changed, **9/9** primary bounds passed: `recall` lower
  `-0.0073`, `precision` lower `-0.0070` vs `-0.02`; `unsupported` upper `+0.0089` vs `+0.03`;
  `schema`/`tool_selection`/`tool_argument` lower `0` vs `-0.02`; `duplicate` upper `+0.0059` vs
  `+0.02`; `redaction` lower `-0.0119` vs `-0.05`; `secret_leak` ratio `1.0294`, upper `1.0673 <
  1.10`, counts `545 → 561`, not zero),
  84-role depth-0 ABBA speed
  ([`rtx3090-speed.json`](../releases/v0.16.0/qualification/rtx3090-speed.json) `c904d341`: **PASS**,
  84 depth-0 cases at 350 W, weighted **×1.2684** / `1.268360×` at `79.37 → 100.67 tok/s`, minimum
  **0.9764×** / `0.976442× >= 0.95` on `log-024@0`, zero waived cases, `84/84` within-engine and
  `36/84` cross-engine byte-identical),
  131,072-token `INT8` `C2` fit/true-cold
  ([`rtx3090-windows-native.fit.json`](../releases/v0.16.0/qualification/rtx3090-windows-native.fit.json)
  `662619d7`: `1,110,441,984` B / `1,059 MiB` available >= `805,306,368` B / `768 MiB` floor,
  `22,584 MiB` peak, `1,742 MiB` min free, two `59,866`-token true-cold sessions restored at
  `59,840 + 26` tokens with `32/32` token IDs and UTF-8 bytes identical; converted device /
  host-mapped weights `473,497,600` / `1,350,860,800` B), `83/83` agent-probe parity positions under
  `p16-agent-parity/2` (`0` cache-gap deltas, min TTFT bound margin `0.169 s`, `C2`
  `fanout-concurrency 4` `5/5` HTTP 200, calibrated `2 × 59,879`-token test `18/18` HTTP 200 across
  3 trials, `0` HTTP 500; summary `8218925c`), and `15/15` managed qualification phases in
  [`rtx3090.json`](../releases/v0.16.0/qualification/rtx3090.json)
  (public sanitized `48c7f635`, raw `038fe713`: **148.43 tok/s** `C1` decode, **974.15 tok/s**
  prefill, **83.88%** DFlash2 acceptance, **188.99 s** exact 130,048-token retrieval, **1,647**
  explicit-save and **1,650** graceful-stop cached tokens across **46.88 s** restart, schema 2
  normal and `17,878.578125 MiB` pressure product protocol under the founder-approved
  `agent_protocol.py` `C2` precondition override `317b98ee` in
  [alphastorm/ninfer#56](https://github.com/alphastorm/ninfer/pull/56), `state_security` `898 ms`,
  isolated rollback `not_applicable` with `0` directions, `370 W` restored; paired 2,048-token `C2`
  vs `C1` decode reaches **1.385×** median aggregate `57.68 → 79.90 tok/s`, **0.722×** pair wall
  `71.01 → 51.26 s`, and **0.70–0.73×** concurrent per-request decode, `EXP-106`, with post-resume
  first-fork TTFT cut from **15.4–17.8 s** to **0.33–0.76 s**, `EXP-105`), and `v0.7.0-beta.3`
  upgrade/rollback/repair rehearsal (**PASS 3/3 scenarios** from
  `v0.7.0-qwen38-3090-beta.3` `a7637f66` → `040d5923`, summary `631428b5`: `1c` running-lane
  upgrade at 350 W in `220.32 s`, `2c` forced post-activation first-`Start` failure with rollback
  in `206.96 s` deleting `4/4` transaction targets, and `3c` interrupted install then repair
  deleting `4/4` targets and same-instance reinstall in `322.25 s`; canonical states unchanged, `370
  W` restored; no product-route acceptance is inferred).
- **RTX 5090 (`v0.7.0-qwen38-5090-beta.4`):** OCI image `7a5a7bb8` on reused runtime base
  `d4377ed0` (`runtime-base-04b603aa-20261025`), checked first-build server `bab3fd77`, binary
  archive `f3a35cdb` (`579,765,099` B), SPDX `b09ad9a7`, source archive `1ef87d52` (`12,656,433` B,
  `v0.7.0-qwen38-5090-source.4`), retaining profile `qwen38-5090-v0.13.0` / configuration `751d22dc`
  (146,368 automatic BF16 KV tokens, DFlash2 K=7, `C2`, `/checkpoints-v013`). Passed all `11/11`
  exact-source RC phases (`639.894 s`, `66/66` host, `11/11` dense, `60` vs `59` flags), `84/84`
  request/output SHA-256 hashes in `T1` (**347.20 → 346.95 tok/s**, **×0.999282**), post-resume
  first-fork TTFT reduction from **5.03 s** to **0.11 s** (`EXP-105`), and published-image lane
  gates in [`rtx5090.json`](../releases/v0.16.0/qualification/rtx5090.json) (`2200fa44`: **181.78
  tok/s** server / **180.25 tok/s** wall decode over 2,048 tokens at **0.244** DFlash2 acceptance
  and **2.71 tokens/round**, **56.62 s** wall / **56.51 s** server exact 130,048-token retrieval at
  **2,297.0 tok/s**, `agent_protocol` passed across Docker restart, `30,398 MiB` idle VRAM, extracted
  executable `bab3fd77`) plus `26fa28d0` agent probes vs `v0.14.0` (`warm_arrival` 12/12 with
  `fork_after_resume` `5.159 → 0.278 s`, `agent_mix` 51/51, `sibling_continue` 5/5, `fleet_probe`
  `fanout` 11/11 with `post_restart_branch_0` `5.437 → 0.300 s`, and 4-way concurrent fanout 5/5
  under rule `p16-agent-parity/2`, a judge correction pairing simultaneously submitted concurrent
  branches by server admission order; two post-restart `restore` positions — `0.526 s` candidate vs
  `0.491 s` bound at `restore_0` and `0.520 s` candidate vs `0.492 s` bound at `restore_1` — were
  waived by the founder with disclosure that the first request after a server restart sometimes
  takes `~0.5 s` instead of `~0.24 s` in both engines, with `beta.4` hitting the slow mode somewhat
  more often, `4/8` post-restart requests across four two-restart runs vs `2/8` on the incumbent),
  under the founder-approved 5090-only reproducibility exception (`502/1,242` ELF files differed).

Engine, installer, and product-tooling changes close
[#94](https://github.com/alphastorm/omp-ninfer/issues/94) (running native lanes upgrade directly
without a manual stop), [#95](https://github.com/alphastorm/omp-ninfer/issues/95),
[#96](https://github.com/alphastorm/omp-ninfer/issues/96),
[#116](https://github.com/alphastorm/omp-ninfer/issues/116), and
[#117](https://github.com/alphastorm/omp-ninfer/issues/117) (`alphastorm/ninfer#48` and `#49`).
The G4 fork council (`CR-20261031T162716Z-26fa28d0`, ledger `b2871c36`, 4/4 seats) and G4
product-tooling council (`CR-20261101T123454Z-56899320-product`,
sequence `omp-ninfer-v0.16.0-product-56899320`, subject `56899320`,
4/4 seats completed, 0 missing or aborted) closed by disposition in round 1, with no in-scope
residual P0/P1. The combined
[`review/runtime-ledger.json`](../releases/v0.16.0/review/runtime-ledger.json) SHA-256 is
`ab195970955c58b584ddbcf2143072b56ced28e714251e975c0f67986722e627`.
Product P2/P3 residuals are deferred in [#128](https://github.com/alphastorm/omp-ninfer/issues/128),
retaining [#109](https://github.com/alphastorm/omp-ninfer/issues/109); other deferred items remain
in [#88](https://github.com/alphastorm/omp-ninfer/issues/88)–[#90](https://github.com/alphastorm/omp-ninfer/issues/90)
and `alphastorm/ninfer`
[#50](https://github.com/alphastorm/ninfer/issues/50)–[#54](https://github.com/alphastorm/ninfer/issues/54).
Fresh acceptance passed on frozen candidate
`56899320d416bafda5c15d7e454e9b593badc0a6`
on **2026-11-01** (completed `2026-11-01T12:30:58Z`), covering all five documented routes
(host `2/2`, macOS `10/10`, Windows `5/5`, both native routes `7/7`; **31/31 blocks**),
three stock OMP 18.14.0 clients, both
`v0.8.0-beta.1` native public installs, RTX 3090 `C2` probes, and independent host restoration
(both native lanes **22/22 behavior gates**, public installers `already_installed` with exact
qualified bytes and unchanged pointers; first-lineage rollback `not_applicable`, zero directions;
RTX 5090 hold **412.552 s**, native RTX 4090 / RTX 3090 windows **499.977 / 1,225.308 s**,
**18/18 Restore and 18/18 final Audit checks per native lane**, stopped **450 / 370 W** restored;
[documented routes](../releases/v0.16.0/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.16.0/acceptance/composed-external-installation.json),
[restoration](measurements/2026-11-01-v0160-acceptance-restoration.json),
[release notes](../releases/v0.16.0/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.16.0/manifest.json),
[qualification](../releases/v0.16.0/qualification.json)).

## v0.15.0 — stock OMP 18.14.0 with unchanged GPU lanes

Published **2026-10-30** (`2026-10-30T21:10:42Z`, GitHub release ID `429493153`, annotated tag
`v0.15.0` → `dff3622fd34d2e5726c508380229de87d402842e`) as GitHub `Latest`, succeeding `v0.14.0`
(published 2026-10-28); superseded by `v0.16.0` on 2026-11-01. Unmodified upstream OMP **18.14.0** (`31147f9d`, tree `9a63b5bf`, release ID
`428242783`, upstream binaries rebuilt with Bun 1.4.4 for CVE-2026-91403 and CVE-2026-111497;
`qwen3.8-27b` on native RTX 4090 defaults to stock `replace` edit-tool mode while the opaque
`q38-ninfer` alias on RTX 5090 and native RTX 3090 stays `hashline`) replaces 18.12.6 across macOS
arm64 (preview), Windows x64, and Linux x64 (WSL2). All three runtime components, the shared published
model container version 3 `81f924d4` (20,437,521,664 bytes, revision `1cbd84e7`,
`qwen3_8_27b-v3.ninfer`), and serving profiles carry unchanged from `v0.14.0` at common engine
source `2c6f423b` (`2c6f423bd817b6534158553e1b34ab4959c43165`) on upstream `Neroued/ninfer` master
`64d10fbf`: RTX 5090 `v0.7.0-qwen38-5090-beta.3` (image `760fb6be` on base `d4377ed0`, server
`55f0b95a`, kept profile `qwen38-5090-v0.13.0` / config `751d22dc`), native RTX 4090
`v0.7.0-qwen38-4090-beta.3` (package `87038cfb`, server `5caa7780`, config `b5cfbf50`, MTP3), and
native RTX 3090 `v0.7.0-qwen38-3090-beta.3` (package `a7637f66`, server `fedce425`, config
`d08d262b`, MTP3, 350 W serving cap).

Product-side tooling and documentation additions (`scripts/native_screen_arm.py` bounded
scratch-install screen arms, `scripts/bind_native_variant.py` and `scripts/verify_release.py`
quality/fit/parity binding, guide-derived probe model selectors, complete WSL2 Linux client
instructions, idempotent key/config reruns, read-only upstream watch, and Windows CI coverage) ship
without an engine rebuild or native DFlash2 switch. The changed-scope product-tooling council
(`CR-20261030T194208Z-af62e766-product`) closed by disposition with no in-scope residual P0/P1
after lead controls, and the carried runtime council retains its original `v0.14.0` subject
(`CR-20261028T031911Z-2c6f423b`) in the [review ledger](../releases/v0.15.0/review/runtime-ledger.json),
with deferred P2/P3 product residuals tracked in
[#117](https://github.com/alphastorm/omp-ninfer/issues/117) (including native quality-screen binding
prerequisites before `v0.15.1` binds the RTX 3090 DFlash2 quality screen) and fork-council residuals
for the deferred, unshipped native-DFlash2 candidate (`alphastorm/ninfer` commits `5caa4a48` /
`2af6b3de`) in [#116](https://github.com/alphastorm/omp-ninfer/issues/116). Native RTX 3090 DFlash2
was deferred at the time to `v0.15.1` after fork-after-resume failed with `Native could not release an
unreferenced checkpoint owner` (fixed in `c3911a14` and shipped across both native lanes in
`v0.16.0`, superseding `v0.15.1`).

Fresh acceptance on frozen candidate `af62e7662fdc7195f7c1c88f2278b15f63130eba` on 2026-10-30
passed all five documented routes (31 blocks), three stock OMP 18.14.0 clients (plus WSL2 Linux
URL/hash installation, live tool/continuation, and runtime-outage checks), and both first-of-lineage
beta.3 native public installs (after temporarily preserving the canonical beta.3 roots and staging,
followed by idempotent `already_installed` public-URL checks), with independent host restoration
(both initial windows passed and restored without a corrected attempt or production upgrade:
403.884 s RTX 5090 hold, 371.326 s RTX 4090 window, 394.389 s RTX 3090 window;
[documented routes](../releases/v0.15.0/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.15.0/acceptance/composed-external-installation.json),
[restoration](measurements/2026-10-30-v0150-acceptance-restoration.json)). See the
[release notes](../releases/v0.15.0/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.15.0/manifest.json),
[qualification](../releases/v0.15.0/qualification.json), and
[host-free client review](measurements/2026-10-30-omp-18140-client-upgrade-review.json).

## v0.14.0 — one engine source across all three lanes and stock OMP 18.12.6

Published **2026-10-28** (`2026-10-28T05:57:29Z`, GitHub release ID `426309668`, annotated tag
`v0.14.0` → `7c4c832a24479996d8ae84b65ccb7237a21749da`) as GitHub `Latest`, succeeding `v0.13.1`
(published 2026-10-26); superseded by `v0.15.0` on 2026-10-30. All three qualified GPU lanes bind one frozen engine source
`2c6f423bd817b6534158553e1b34ab4959c43165` (`2c6f423b`) on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929` as `v0.7.0-qwen38-5090-beta.3` (release ID `426156233`),
`v0.7.0-qwen38-4090-beta.3` (release ID `426225131`), and `v0.7.0-qwen38-3090-beta.3` (release ID
`426226384`), replacing the `v0.13.1` split between container `6d4d0a05` and native `7a25cd72`. The
shared published model container version 3 `81f924d4` (20,437,521,664 bytes, revision `1cbd84e7`,
`qwen3_8_27b-v3.ninfer`) and unmodified upstream OMP **18.12.6** (`45c35e40`, tree `8a90a1b4`) carry
unchanged across all lanes.

RTX 5090 binds OCI image `760fb6be` on runtime base `d4377ed0` (`runtime-base-04b603aa-20261025`,
original source `04b603aa`) and checked first-build server `55f0b95a`, retaining deployment profile
`qwen38-5090-v0.13.0` / configuration `751d22dc`, BF16 KV (146,368 automatic tokens), DFlash2 K=7,
two requests in flight, and `/checkpoints-v013`. The shipping binary records **182.49 tok/s** server
decode (**178.78 tok/s** wall, 0.244 DFlash2 acceptance, 2.71 tokens/round), **57.00 s** cold exact
130,048-token retrieval (56.416 s server prefill, 2,281.5 tok/s wall), **20,926 cached tokens / 27
byte-identical continuation bytes** across four-boot schema 3 restart, **35.5524 s** 32 GB C2
durable pressure overlap with **1,074,790,400 bytes** headroom, 66/66 host and 11/11 dense real-model
tests, and **342.04 → 347.57 tok/s** (**×1.0162**) serial 84-role median decode parity with 84/84
request/output SHA-256 hash matches. The checked first build ships under an explicit founder-approved
5090-only reproducibility exception: same-source second builds under `nvcc` 13.1.115 are not
bit-identical (249/574 ELF files differed in the first pair; correcting PID-dependent temporary names
reduced the differences to 177/574 linked executables while all 397 compared object/other files matched;
deterministic module IDs remain a follow-up).

Native packages `87038cfb` (RTX 4090) and `a7637f66` (RTX 3090) bind public configurations
`b5cfbf50` and `d08d262b` (`qwen38-4090-native-v0.7.0-beta.3` and `qwen38-3090-native-v0.7.0-beta.3`),
retain INT8 KV, MTP3, C1, 640 / 768 MiB admission headroom, shared Host budgets
(15,506,063,360 / 12,284,837,888 bytes), strict origin authentication, and release-isolated
`session-checkpoints-v3` stores, and compile `Group64` A8 off (RTX 4090 failed the 200-pair
symmetric Application B new-leak gate at p=1/32; RTX 3090 passed at p=1/16, and the founder selected
off conservatively). Eleven dependency DLLs reuse scan-clean published v0.13.1 builds at the same
versions while `libjpeg-turbo` 3.2.0 is new; both neutral closures pass 34/34 second-build EXE/DLL
raw-byte comparisons and fresh 15-phase installed hardware chains (**151.54 / 90.64 tok/s** C1 decode,
**2,195.36 / 976.98 tok/s** prefill, **81.78 / 187.88 s** exact 130,048-token retrieval, and
**1,647 / 1,650**-token restart reuse across **34.062 / 35.016 s** restarts). RTX 3090's serving cap
is **350 W**, with the owner's 370 W baseline restored on stop. **Stop a running v0.13.1 RTX 3090
lane before upgrading to v0.14.0:** its old 300 W GPU-owner lease fails the new 350 W cap check
before replacement, leaving the old lane running unchanged; a stopped lane upgrades normally
([#94](https://github.com/alphastorm/omp-ninfer/issues/94)). Both lineages have no supported
predecessor (`not_applicable`, zero rollback directions).

Both the common-engine fork (`CR-20261028T031911Z-2c6f423b`) and product-tooling
(`CR-20261028T043650Z-c81a8e7e`) full councils closed without remediation in the
[review ledger](../releases/v0.14.0/review/runtime-ledger.json), with deferred P2/P3 residuals
tracked in [#88](https://github.com/alphastorm/omp-ninfer/issues/88)–[#90](https://github.com/alphastorm/omp-ninfer/issues/90)
and [#94](https://github.com/alphastorm/omp-ninfer/issues/94)–[#100](https://github.com/alphastorm/omp-ninfer/issues/100).
Fresh acceptance on frozen candidate `c81a8e7efb37b8d5c36b16a10a18945cb5aa313d` passed all five
documented routes (31 blocks), three stock OMP 18.12.6 clients, and both first-of-lineage beta.3
native public installs (19/19 route-behavior checks on both RTX 4090 and RTX 3090), with independent
host restoration (421.229 s corrected RTX 5090 hold after an initial same-Mac unit-suite port
collision on `127.0.0.1:18089` failed closed and restored the incumbent,
[#97](https://github.com/alphastorm/omp-ninfer/issues/97) /
[#99](https://github.com/alphastorm/omp-ninfer/issues/99); 392.504 s RTX 4090 window; 393.945 s RTX
3090 window;
[documented routes](../releases/v0.14.0/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.14.0/acceptance/composed-external-installation.json),
[restoration](measurements/2026-10-28-v0140-acceptance-restoration.json)). Canonical beta.3 native
roots were promoted fresh from the documented blocks after preserving beta.2 roots; subsequent
public-URL checks returned `already_installed`. See the
[release notes](../releases/v0.14.0/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.14.0/manifest.json), and
[qualification](../releases/v0.14.0/qualification.json).

## v0.13.1 — rebased native Windows lanes, carried RTX 5090 runtime, and stock OMP 18.12.6

Published **2026-10-26** (`2026-10-26T10:10:04Z`, GitHub release ID `424093029`, annotated tag
`v0.13.1` → `c739c6ed60e8a4a1005cf4931e85112f71ca2e51`) as GitHub `Latest`, succeeding `v0.13.0`
(published 2026-10-25); superseded by `v0.14.0` on 2026-10-28. Both native Windows lanes rebase onto upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929` at frozen source
`7a25cd72f490183e4113f1e84e68e36d653ddd28` as `v0.7.0-qwen38-4090-beta.2` (release ID `423932557`)
and `v0.7.0-qwen38-3090-beta.2` (release ID `423934131`). Earlier native beta.1 component
prereleases at `eecb437f` were published but are superseded after a fork CI test-fixture failure and
are not bound in `v0.13.1`.

RTX 5090 carries exact beta.2 source `6d4d0a05`, image `5d10a998` on runtime base `d4377ed0`, model
`81f924d4`, and profile `qwen38-5090-v0.13.0` / config `751d22dc` from `v0.13.0`; stock OMP 18.12.6
(`45c35e40`, tree `8a90a1b4`) carries its three exact binaries. Both native lanes move from
`eec39564` to the same published version 3 artifact `81f924d4` (20,437,521,664 bytes, revision
`1cbd84e7`, downloaded to `qwen3_8_27b-v3.ninfer`); all lanes bind `components.model` and the
redundant `components.native_model` override is removed.

| Native shape | RTX 4090 | RTX 3090 |
| --- | --- | --- |
| Context / KV / request limit | 131,072 / INT8 / one | 131,072 / INT8 / one |
| Speculation | MTP3, no DFlash2 | MTP3, no DFlash2 |
| Extra device-state slots / prefill | 2 / 2,048 tokens | 4 / 1,024 tokens |
| Shared Host budget | 15,506,063,360 bytes (`14787.734375 MiB`) | 12,284,837,888 bytes (`11715.734375 MiB`) |
| Admission headroom | 640 MiB | 768 MiB |
| Keep-warm | 60,000 ms | Disabled |
| Fresh C1 decode / exact 130,048-token retrieval | 150.94 tok/s / 85.71 s | 84.06 tok/s / 208.78 s |

Strict origin authentication and release-isolated native schema 3 stores replace the old
checkpoint shape; prior native sessions replay OMP transcripts, never imported generations.
The Windows durable-file path uses handle-anchored replacement and a current-parent publication
fence; failed publication retains any possibly visible generation. Disk exhaustion preserves the
first cause and returns `capacity` without deleting surviving Responses objects. Admission waits for
prepared off-worker export leases and releases them before waking waiting requests; this is not a
retry or reclaim-policy change.
The UUID-bound native lanes remain sequential on port `18082`, without native vision or DFlash2.

Each new native asset set has 10 hashed entries plus `SHA256SUMS` (11 files), including
its SPDX file inventory and separate canonical `<package-stem>.cdx.json`. The dependency
CycloneDX records actual vcpkg/CUDA/vendored and CRT/DirectStorage inputs. Native configuration
hashes bind raw UTF-8/LF bytes; a port-only scratch package has distinct config/package hashes and
explicit equivalence. Hardware rehearsal is not execution of the public package.

Fresh Windows 90/90 per architecture, 75 package units, both Linux three-binary builds, canonical
normal/pressure protocol, exact-context retrieval, 1,647/1,650-token strict restart reuse, OMP
18.12.6 and actual restoration passed. Both rebased native lineages have no supported predecessor
(`not_applicable`, zero rollback directions). Both native-runtime (`CR-20261026T071003Z-7a25cd72`)
and product-tooling (`CR-20261026T082448Z-92dfb132`) full councils closed without remediation in
the [review ledger](../releases/v0.13.1/review/runtime-ledger.json), with deferred P2/P3 residuals
tracked in [#88](https://github.com/alphastorm/omp-ninfer/issues/88),
[#89](https://github.com/alphastorm/omp-ninfer/issues/89), and
[#90](https://github.com/alphastorm/omp-ninfer/issues/90). Fresh acceptance on frozen candidate
`92dfb13285994f1527711cf464847f07e44613dd` passed all five documented routes (31 blocks), three
stock OMP 18.12.6 clients, and both first-of-lineage beta.2 native public installs (19/19
route-behavior checks on both RTX 4090 and RTX 3090), with independent host restoration (429.388 s
RTX 5090 hold, 370.64 s RTX 4090 window, 398.01 s RTX 3090 window;
[documented routes](../releases/v0.13.1/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.13.1/acceptance/composed-external-installation.json),
[restoration](measurements/2026-10-26-v0131-acceptance-restoration.json)). Canonical beta.2 roots
were installed fresh from the documented blocks after preserving old lineages; subsequent public-URL
checks returned `already_installed`. Carried RTX 5090 and client qualification receipts retain their
original subjects and dates. See the
[release notes](../releases/v0.13.1/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.13.1/manifest.json), and
[qualification](../releases/v0.13.1/qualification.json).

## v0.13.0 — rebased RTX 5090 runtime, stock OMP 18.12.6, carried native lanes

Published **2026-10-25** as GitHub `Latest`, succeeding `v0.12.2` (published 2026-10-18);
superseded by `v0.13.1` on 2026-10-26. Unmodified
upstream OMP **18.12.6** (`45c35e40`, tree `8a90a1b4`) replaces 18.12.1. The RTX 5090 container lane
rebases onto upstream `Neroued/ninfer` master `64d10fbf9f8e6bfc79ab0570b94674c5b9997929` as
component `v0.7.0-qwen38-5090-beta.2` (source `6d4d0a05aded2a1b353b8998e7b08b0f2fb34bff`, image
`ghcr.io/alphastorm/ninfer-runtime@sha256:5d10a998a42ba927dd8bbe54d928128e0d97ec7bd55d8dec2846d8681f79a4cd`
on runtime base `d4377ed0`, server `9790a004`, published model container version 3 `81f924d4` at
revision `1cbd84e7`, deployment profile `qwen38-5090-v0.13.0`, configuration `751d22dc`). It adds
enforced JSON-schema structured output (`text.format` and `response_format` `json_schema`),
128-character Chat/Responses tool names, non-blocking checkpoint export, a shared
21,881,405,440-byte Host context budget (`20867.734375 MiB`), and an isolated schema 3 checkpoint
directory (`checkpoints-v013` mounted at `/checkpoints-v013`) with mandatory
`--session-checkpoint-require-origin-auth` (v0.12.x sessions resume by replaying OMP transcripts).

On the final profile, the RTX 5090 lane records exact 130,048-token cold retrieval in **56.994 s**
(**57.0 s**, **2,281.8 tok/s** wall, 56.411 s server), 2,048-token decode at **179.86 tok/s**
server-side (**176.27 tok/s** wall, 0.244 DFlash2 acceptance, 2.71 tokens/round), four-boot schema 3
restart reuse of **20,926 cached tokens** / **27 byte-identical continuation bytes**, 32 GB C2
restore-overlap in **38.0356 s** with **1,074,790,400 bytes** headroom, and 66/66 host and 11/11
dense test executables. Separately, EXP-097's provider comparison (`c2dbcbae` / model `facba3bd`,
persistence disabled, fixed 131,072-token KV) measured **101.09%** median decode parity against
v0.12.2's `1302d639` across 84 serial role cases
([`2026-10-25-exp097-role-corpus.json`](measurements/2026-10-25-exp097-role-corpus.json)).
The native Windows RTX 4090 (`v0.6.11-qwen38-4090-beta.1`) and RTX 3090
(`v0.6.3-qwen38-3090-beta.1`) packages and model `eec39564` carry unchanged from v0.12.2 (retaining
HTTP 400 JSON-schema refusal and 64-character tool names); rebased native runtimes shipped in `v0.13.1`.
Fresh platform, documented-route, and native public-install acceptance passed on frozen candidate
`b1a54dc9` across all five documented routes (31 blocks), three stock 18.12.6 clients, and both
native public installs (7/7 blocks and 19/19 route-behavior checks on RTX 4090; 7/7 blocks and
18/18 route-behavior checks on RTX 3090), with independent restoration (403.372 s RTX 5090
acceptance-window hold; [documented routes](../releases/v0.13.0/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.13.0/acceptance/composed-external-installation.json),
[restoration](measurements/2026-10-25-v0130-acceptance-restoration.json)). See the
[release notes](../releases/v0.13.0/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.13.0/manifest.json), and
[qualification](../releases/v0.13.0/qualification.json).

## v0.12.2 — stock OMP 18.12.1, unchanged runtime bindings

Published **2026-10-18** as GitHub `Latest`, succeeding `v0.12.1` (published 2026-10-12);
superseded by `v0.13.0` on 2026-10-25. Unmodified upstream OMP **18.12.1** (`291e0558`) replaces
18.10.1. All runtime component bytes, models, serving profiles, and the one-lane-at-a-time two-GPU
native topology carry unchanged from
v0.12.1. 18.12.1 contains the upstream fix for the native Windows client resolving a
drive-relative operand such as `C:` against its start directory, which let `rm -rf C:` delete it
([#15511](https://github.com/can1357/oh-my-pi/issues/15511)), and two `omp -p` false-success exit
fixes ([#15732](https://github.com/can1357/oh-my-pi/pull/15732),
[#15897](https://github.com/can1357/oh-my-pi/pull/15897)). The
[client upgrade review](measurements/2026-10-18-omp-18121-client-upgrade-review.json) records the
asset identities, fix inclusion, the Darwin CLI preflight, and a loopback comparison with 18.10.1;
no runtime correctness or performance claim is made. Fresh platform, documented-route, and native
public-install acceptance passed on frozen `d7ed4a65` in authorized windows, with independent
restoration ([documented routes](../releases/v0.12.2/acceptance/documented-routes.json),
[composed acceptance](../releases/v0.12.2/acceptance/composed-external-installation.json)). See the
[release notes](../releases/v0.12.2/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.12.2/manifest.json), and
[qualification](../releases/v0.12.2/qualification.json).

## v0.12.1 — stock OMP 18.10.1, unchanged runtime bindings

Published **2026-10-12** as GitHub `Latest`, succeeding `v0.12.0` (published 2026-10-11);
superseded by `v0.12.2` on 2026-10-18. This client-only patch pins unmodified upstream OMP
**18.10.1** (`5d0aaffa`) in place of 18.8.7. All runtime component bytes, models, serving profiles,
and the one-lane-at-a-time two-GPU native topology carry unchanged from v0.12.0. The
[host-free applicability report](measurements/2026-10-12-omp-18101-responses-compatibility-review.json)
finds NInfer unaffected by the specific 18.9.0 Responses-stream fix; no new NInfer correctness or
performance claim is made. Fresh authorized-window acceptance passed on frozen candidate `780b0639`
across all five documented routes (31 unchanged blocks), all three stock 18.10.1 clients, and both
native public installs, with independent restoration and production left unchanged. See the
[release notes](../releases/v0.12.1/NINFER_RELEASE_NOTES.md),
[manifest](../releases/v0.12.1/manifest.json),
[qualification](../releases/v0.12.1/qualification.json),
[documented routes](../releases/v0.12.1/acceptance/documented-routes.json), and
[composed acceptance](../releases/v0.12.1/acceptance/composed-external-installation.json).

## Version identities

### v0.19.0 public release — bounded pressure saves, RTX 3090 beta.4, and stock OMP 18.20.0

Published 2026-11-13 (annotated tag `v0.19.0` → `571b0789e6e0d38cf09996163da45f46cac1a65d`); the
current GitHub `Latest` release (predecessor `v0.18.0`, published 2026-11-12).

The [release notes](../releases/v0.19.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.19.0/manifest.json) rebuild the RTX 5090 container runtime from frozen
fork source `41f89b310b443481db5917a01a2b45e49f85e723` (`41f89b31`: fork `main` `8b3f498f` bounded
pressure saves in [fork #122](https://github.com/alphastorm/ninfer/pull/122) plus a test-only
fixture correction and native `beta.4` identity bump) and the native Windows RTX 3090 `tc` package
from descendant `15c3e3959c0a6167f799e9383482ec4e03db9cad` (`15c3e395`, adding only the native
qualification managed-`C1` power-check fix and corrected Windows store-quota note in
[fork #126](https://github.com/alphastorm/ninfer/pull/126) with identical serve source) on upstream
`Neroued/ninfer` master `64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, carry the published native
Windows RTX 4090 `beta.3` package unchanged from `v0.18.0` at
`48c8ac4644322f024b5c3bd5b657af5874567251` (`48c8ac46`, without bounded pressure saves until the
next engine freeze), retain the shared published model container version 3
`81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes, revision
`1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`), and advance to
unmodified upstream OMP **18.20.0** client (`c308970263ae13744ea15ab67302e3dac840e266`, tree
`ba890953dd69eb4bf73bb7233bbe50ccfacd6912`, release ID `443638329`,
[client descriptor](../releases/v0.19.0/qualification/client-components.json) `e4195af5`):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.8`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.8)
  (source archive release
  [`v0.7.0-qwen38-5090-source.8`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.8);
  runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.8`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.8)),
  CUDA 13.1.115 (`sm_120a`), GCC 13.3.0, build profile `rtx5090`, deployment profile
  `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host checkpoint
  directory `checkpoints-v019` mounted at `/checkpoints-v013`, `ninfer-serve`
  `147da36b05c2795fb50bb0a38f9756f782f0b05ae08e4fed34a3f58b56c2eec0` (`ninfer`
  `e00e2d3a4ef23647285e57acd9823f4e57968226b7971b361526ad82ea56f9ac`), OCI image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:c3ec151b992b4989c850a856aebaa463b5bf5728a60aa084906888ce40db6b71`
  on reused runtime base
  `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
  (`runtime-base-a87de361-20261103`,
  [base receipt](../releases/v0.19.0/qualification/runtime-base.json) `cf0fe8e6`;
  [build identity](../releases/v0.19.0/qualification/runtime-build-identity.json) `6f9fc509`,
  [asset authentication](../releases/v0.19.0/qualification/runtime-artifacts.json) `70b3bcf6`,
  [image publication](../releases/v0.19.0/qualification/runtime-publication.json) `ba41de50`,
  [lane receipt](../releases/v0.19.0/qualification/rtx5090.json) `4873087e`: **181.71 tok/s** server
  / **180.20 tok/s** wall decode over 2,048 tokens at **0.244** (**24.4%**) DFlash2 K=7 acceptance
  rate and **2.71 tokens/round**, **56.67 s** / `56.668 s` cold exact 130,048-token retrieval at
  **2,294.9 tok/s**
  wall / **56.55 s** server prefill, `agent_protocol` passed across Docker restart, **30,398 MiB**
  idle/final VRAM, `0` transient retries; exact-source RC
  [`runtime-rc.json`](../releases/v0.19.0/qualification/runtime-rc.json) `3007e800`: `12/12` phases
  passed in `741.187 s`):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.8` / `source.8` / `runtime-beta.8`) | SHA-256 | Bytes |
| --- | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `1cff1d73a3d77e0affb53524f75b9be537d955217fff0e4cb0a5577edf9d3378` | 580,050,352 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `afc94d21ca40bf8a5daa132b5a21c9792442c149f7062d74de38465cb79c2d25` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `5295ed09bfb0c3cb337e9980f79c6ca2e4b09bfdc1c65bf015c400138e01e644` | 251 |
| `runtime-source-41f89b31.tar.gz` (`v0.7.0-qwen38-5090-source.8`) | `79ca0fbab6496c7a02010dee594a3bd3ee96065b4283df254a29e6c688c73674` | 12,891,890 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.8.json` (`v0.7.0-qwen38-5090-runtime-beta.8`) | `ba41de505f28784841b03d130a1a4aed6971ba7efee455896dfdc9274c769051` | 1,215 |

- **RTX 4090 native Windows (`rtx4090-windows-native`, carried unchanged from `v0.18.0`):**
  component prerelease
  [`v0.8.0-qwen38-4090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-4090-beta.3)
  (published `2026-11-12T10:56:05Z`, source `48c8ac4644322f024b5c3bd5b657af5874567251`, build
  profile `native-v0.8.0-beta.3-rtx4090`, profile `qwen38-4090-native-v0.8.0-beta.3`, public config
  `b71a2cff`, `release-spec.json` `0a6b2cd7`, installed release ID
  `qwen38-4090-native-v0.8.0-beta.3-48c8ac464432`, package `ac41700a` / `992,131,123` B, server
  `a5266ae6`, SPDX `4ad1f5e8`, CycloneDX `60a1d35d`, outer `SHA256SUMS` `8d18d8fa`; retains its
  byte-identical `v0.18.0` [lane receipt](../releases/v0.19.0/qualification/rtx4090.json) `165999b9`
  at **253.71 tok/s** C1 decode and **83.45 s** / `83.451 s` exact 130,048-token retrieval,
  [quality screen](../releases/v0.18.0/qualification/rtx4090-windows-native.quality-screen.json)
  `531c5ed1`, and [fit](../releases/v0.18.0/qualification/rtx4090-windows-native.fit.json)
  `cf77a595`; does **not** include bounded pressure saves and re-cuts
  with the next engine freeze; see the `v0.18.0` asset table below for all 11 outer files).
- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-3090-beta.4`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-3090-beta.4)
  (published `2026-11-13T18:42:26Z`, source `15c3e3959c0a6167f799e9383482ec4e03db9cad` with
  identical serve source to `41f89b31`, CUDA 13.3.73 `sm_86`, MSVC 19.44.35229.0, selected build
  profile `native-v0.8.0-beta.4-tc-rtx3090`, profile `qwen38-3090-native-v0.8.0-beta.4`, public
  config `6e4c6fc2`, `release-spec.json` `956a8a93`, installed release ID
  `qwen38-3090-native-v0.8.0-beta.4-15c3e3959c0a`, server `2c25588e`,
  [lane receipt](../releases/v0.19.0/qualification/rtx3090.json) `9bddbdfd`: **227.19 tok/s** C1
  decode at **84.04%** DFlash2 K=7 acceptance, **978.19 tok/s** prefill, **188.45 s** / `188.453 s`
  exact 130,048-token retrieval, `1,647 / 1,650` cached tokens across `46.953 s` restart,
  `state_security` `871 ms`, `350.0 W` enforced power limit across all `56` samples with `350.68 W`
  peak <= `355.0 W` envelope, `370 W` restored; `83/83` raw agent-parity positions in
  [`rtx3090-agent-parity.json`](../releases/v0.19.0/qualification/rtx3090-agent-parity.json)
  `a0e0806f`; [fit](../releases/v0.19.0/qualification/rtx3090-windows-native.fit.json) `af95eadb`;
  `3/3` `beta.3` upgrade/rollback/repair rehearsals in
  [`rtx3090-upgrade.json`](../releases/v0.19.0/qualification/rtx3090-upgrade.json) `40023601`;
  same-profile identity-first proof
  [`rtx3090-windows-native.identity-proof.json`](../releases/v0.19.0/qualification/rtx3090-windows-native.identity-proof.json)
  `a0e9086b` under [`native-identity-decision.json`](../releases/v0.19.0/qualification/native-identity-decision.json)
  `856ac8d2` and speed [`rtx3090-speed.json`](../releases/v0.19.0/qualification/rtx3090-speed.json)
  `a9df66a1` under [`native-speed-decision.json`](../releases/v0.19.0/qualification/native-speed-decision.json)
  `bba32162` at weighted **0.9997** / min **0.9975**, `84/84` ABBA and `80/80` sealed determinism
  byte-identical to published `beta.3` `tc`; outer set authenticated in
  [`native-publication.json`](../releases/v0.19.0/qualification/native-publication.json) `ac4e5237`
  and audited with the carried RTX 4090 files in
  [`receipt-audit.json`](../releases/v0.19.0/qualification/receipt-audit.json) `3162e66e`):

| RTX 3090 outer asset (`v0.8.0-qwen38-3090-beta.4`, selected `tc` profile) | SHA-256 | Bytes |
| --- | --- | ---: |
| `ninfer-rtx3090-native-v0.8.0-beta.4-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `62b9effd87c63e22af76b46171ea34d8b45ed55eed113b2f1be8fd24aab7a785` | 1,011,088,657 |
| `ninfer-rtx3090-native-v0.8.0-beta.4-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `2c01ec37eb7d59427cca329537db5f29039015f33f96e46ced91d77299f31a69` | 34,269 |
| `ninfer-rtx3090-native-v0.8.0-beta.4-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `dbce8372c4a34c85a6ca6ba073021cc30c2bf1a55eb80de99ad965078facecaf` | 31,203 |
| `ninfer-rtx3090-native-v0.8.0-beta.4-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `39ca23b3a15754d39aa315d687b931f8cf20456d5380f8412debcdad9ff2088a` | 404 |
| `ninfer-rtx3090-native-v0.8.0-beta.4-source.tar.gz` | `b48e2aa70a210f75d6c71d5b2412f78f8894d8231c78910d8ca1f89e1a7ad1cd` | 12,594,044 |
| `Install-Release.ps1` | `2eedd45d9eab069a755d969ddba0c7f2b309470ec55d41859f4e76b09bb74e4d` | 88,913 |
| `Control-Release.ps1` | `159fba12c85adf4963d271a80c4fb7d3527e2b9043e64e74c43d4981336b1ce3` | 77,843 |
| `Control-GpuOwner.ps1` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `baaea4e29cf48ab80ed2fd08935e3e75ec4be119fa77058a03c8b2f739a1c5b8` | 16,952 |
| `package-build-receipt.json` | `1f8e72ba27383647c6e457b6424768c9d3dbba5186a0092ab52e8b0b3a2d9f5f` | 4,508 |
| `SHA256SUMS` (outer checksums) | `d1bce21e6d22fb38b1530937f4fa7ea76c706243ea339058f7c46b84885aec22` | 1,129 |

- **Oh My Pi client:** unmodified upstream `can1357/oh-my-pi` `v18.20.0`, release ID `443638329`,
  published `2026-11-12T23:40:30Z`, source `c308970263ae13744ea15ab67302e3dac840e266`, tree
  `ba890953dd69eb4bf73bb7233bbe50ccfacd6912` (`omp-darwin-arm64` asset `741515219`, SHA-256
  `2b1309b06a743ae939708f939b63f75c7a436ed08c7953309f0e387e0c793ead`, 223,369,360 bytes;
  `omp-windows-x64.exe` asset `741515221`, SHA-256
  `1b6c7bda8241bc7d948495539f90ec47e6f30d1fec72b6ee097a67a1fc8d8e48`, 251,502,592 bytes;
  `omp-linux-x64` asset `741515208`, SHA-256
  `c8694be8c6e6a1f45e3636dd8a8e9eaa78878ad629a89000b403ec5e456d3f89`, 287,484,080 bytes;
  `SHA256SUMS.txt` asset `741515226`, SHA-256
  `eb25eb06cc07d57eeb654c4e41cd0b05d19c49d1fe24d6851ed213e5d1f0614a`, 844 bytes in
  [`client-components.json`](../releases/v0.19.0/qualification/client-components.json) `e4195af5`;
  [18.18.7→18.20.0 review](measurements/2026-11-13-omp-18200-client-upgrade-review.json) `78b72e46`).

Exact-source runtime full council `CR-20261113T063918Z-41f89b31` on `41f89b31` closed without
remediation (residuals in [fork #123](https://github.com/alphastorm/ninfer/issues/123)), the focused
review on the native component delta to `15c3e395` closed without remediation (diagnostic-evidence
gaps in [fork #127](https://github.com/alphastorm/ninfer/issues/127)), and product full council
`CR-20261113T192727Z-6b22f219-product` on `6b22f219` closed by disposition in
[`review/runtime-ledger.json`](../releases/v0.19.0/review/runtime-ledger.json) (`2b43fc7a`; deferred
follow-ups in [#176](https://github.com/alphastorm/omp-ninfer/issues/176)). Fresh authorized-window
acceptance on frozen candidate `6b22f219c7298db4b8fa5c2bc7bb33eb7a37799f` on 2026-11-13 passed all
five documented routes / 31 blocks (RTX 5090 host 2/2, macOS 10/10 preview, Windows 5/5, native RTX
4090 7/7, native RTX 3090 7/7), all three newly downloaded stock 18.20.0 clients, and both native
public-URL installs (carried RTX 4090
[`rtx4090-public-install.json`](../releases/v0.19.0/acceptance/rtx4090-public-install.json)
`2243cdff` and newly cut RTX 3090
[`rtx3090-public-install.json`](../releases/v0.19.0/acceptance/rtx3090-public-install.json)
`d5d61388`), `C1`/`C2` campaigns, audited checkpoint-store retirement, and independent restorations
on their first attempts without a waiver (**402.128 s** RTX 5090 hold, **517.0 s** RTX 4090 window,
**`1,339.4` s** RTX 3090 window; on RTX 3090: `0` HTTP `503` responses, `0` queue timeouts, `0`
checkpoint write errors, complete managed `Stop` with `0` refused sessions, `5/5` HTTP `200` on
four-way `C2` fanout, and `2/2` committed compactions in proof `9759ea5f` inside
`rtx3090-public-install.json`).
[Documented routes](../releases/v0.19.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.19.0/acceptance/composed-external-installation.json) ·
[RTX 4090 public install](../releases/v0.19.0/acceptance/rtx4090-public-install.json) ·
[RTX 3090 public install](../releases/v0.19.0/acceptance/rtx3090-public-install.json) ·
[Restoration](measurements/2026-11-13-v0190-n41f89b31-acceptance-restoration.json) ·
[Qualification](../releases/v0.19.0/qualification.json) ·
[Review ledger](../releases/v0.19.0/review/runtime-ledger.json).

### v0.18.0 public release — unified engine native re-cut, checkpoint/admission liveness, and stock OMP 18.18.7

Published 2026-11-12 (annotated tag `v0.18.0` → `248953aa5764eaa3dbae6280a53a66a7a4f87c53`);
superseded as GitHub `Latest` by `v0.19.0` on 2026-11-13 (predecessor `v0.17.0`, published
2026-11-10).

The [release notes](../releases/v0.18.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.18.0/manifest.json) rebuild all three GPU runtime lanes from one frozen
fork engine source `F4` `48c8ac4644322f024b5c3bd5b657af5874567251` (`48c8ac46`, stacked on fork
`main` `b871996a` / `F3` `e0971faf`) on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, retain the shared published model container version 3
`81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes, revision
`1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`), and advance to
unmodified upstream OMP **18.18.7** client (`e325ffc73ab86e03bdd20a91b77d8e2b3964c906`, tree
`9ba2abe1f1dd7c64b8d3f99dc0e41d689d96886c`, release ID `440868478`,
[client descriptor](../releases/v0.18.0/qualification/client-components.json) `210660f4`):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.7`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.7)
  (source archive release
  [`v0.7.0-qwen38-5090-source.7`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.7);
  runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.7`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.7)),
  CUDA 13.1.115 (`sm_120a`), GCC 13.3.0, build profile `rtx5090`, deployment profile
  `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host checkpoint
  directory `checkpoints-v018` mounted at `/checkpoints-v013`, `ninfer-serve`
  `804ef8ac6d062dc8da8784ba3f52e5cece2178a5f5bc46cb2c7bc1d3e8937fe3` (`327,065,128` B), OCI image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:496195ecd6cf1f50fcd9dc62cf7b51787f599cc2b196e194baf050c4b149e119`
  on reused runtime base
  `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
  (`runtime-base-a87de361-20261103`,
  [base receipt](../releases/v0.18.0/qualification/runtime-base.json) `cf0fe8e6`), single tested
  `RC2` runtime binary with separate same-path RDC double build matching `664` graph artifacts and
  all `3` package outputs byte-for-byte (`RC1`/`RC2` digest difference tracked in
  [ninfer#120](https://github.com/alphastorm/ninfer/issues/120);
  [build identity](../releases/v0.18.0/qualification/runtime-build-identity.json) `9cef5d7f`,
  [asset authentication](../releases/v0.18.0/qualification/runtime-artifacts.json) `41faabf4`,
  [image publication](../releases/v0.18.0/qualification/runtime-publication.json) `851157cb`,
  [lane receipt](../releases/v0.18.0/qualification/rtx5090.json) `763178cb`: **181.52 tok/s** server
  / **180.01 tok/s** wall decode over 2,048 tokens at **0.244** DFlash2 K=7 acceptance and **2.71
  tokens/round**, **56.90 s** / `56.896 s` cold exact 130,048-token retrieval at **2,285.7 tok/s**
  wall / **56.80 s** server prefill, `agent_protocol` passed across Docker restart, **30,398 MiB**
  idle/final VRAM, `0` transient retries; exact-source `RC2`
  [`runtime-rc.json`](../releases/v0.18.0/qualification/runtime-rc.json) `ca172838`: `12/12` phases
  passed in `723.968 s`, `66/66` historical host, `54/54` current host, `11/11` dense real-model,
  `1/1` durable pressure overlap, `1,120`-prompt quality screen and `80`-prompt determinism passed
  against sealed `beta.6` with zero deltas and leak ratio `1.0`):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.7` / `source.7` / `runtime-beta.7`) | SHA-256 | Bytes |
| --- | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `823d9357f90051564068a8504695a0ec57eb4016681bfd83097f453fcf9eb6ae` | 580,020,196 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `1f935ae2ad4ad9ca139b6d50f9ea6db6d186e80921f96c6be5808500e2011e25` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `32403769f7cf9dec221124f84e12a7a60b0e0e1495c6c88a61986e0a09af3b04` | 251 |
| `runtime-source-48c8ac46.tar.gz` (`v0.7.0-qwen38-5090-source.7`) | `7ced9ab1d163e7ac7220752790cc09a53e6863ecbb2fdaf81e4f1d422a67b33d` | 12,877,499 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.7.json` (`v0.7.0-qwen38-5090-runtime-beta.7`) | `851157cb75e7eaf4823880f48cd7ef5b248d867c805a88284d4f411eba002f5b` | 1,215 |

- **RTX 4090 native Windows (`rtx4090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-4090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-4090-beta.3)
  (published `2026-11-12T10:56:05Z`, source `48c8ac4644322f024b5c3bd5b657af5874567251`, CUDA 13.3.73
  `sm_89`, MSVC 19.44.35229.0, build profile `native-v0.8.0-beta.3-rtx4090`, profile
  `qwen38-4090-native-v0.8.0-beta.3`, public config `b71a2cff`, `release-spec.json` `0a6b2cd7`,
  installed release ID `qwen38-4090-native-v0.8.0-beta.3-48c8ac464432`, `34/34` tracked build
  artifacts matched across two rounds, server `a5266ae6`,
  [lane receipt](../releases/v0.18.0/qualification/rtx4090.json) `165999b9`: **253.71 tok/s** C1
  decode at **83.88%** DFlash2 K=7 acceptance, **2,129.62 tok/s** prefill, **83.45 s** / `83.451 s`
  exact 130,048-token retrieval, `1,647 / 1,650` cached tokens across `42.654 s` restart,
  `state_security` `871 ms`, `450 W` restored; `83/83` raw agent-parity positions in
  [`rtx4090-agent-parity.json`](../releases/v0.18.0/qualification/rtx4090-agent-parity.json)
  `0a2bcdef`; quality screen `531c5ed1`; fit `cf77a595`; `3/3` `beta.2` upgrade/rollback/repair
  rehearsals in [`rtx4090-upgrade.json`](../releases/v0.18.0/qualification/rtx4090-upgrade.json)
  `a97ae3fa`; speed [`rtx4090-speed.json`](../releases/v0.18.0/qualification/rtx4090-speed.json)
  `fb8b62ad` at weighted **1.0000** / min **0.9992**, `115/115` identical under
  [`native-speed-decision.json`](../releases/v0.18.0/qualification/native-speed-decision.json)
  `26ce10a3`):

| RTX 4090 outer asset (`v0.8.0-qwen38-4090-beta.3`) | SHA-256 | Bytes |
| --- | --- | ---: |
| `ninfer-rtx4090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx4090.tar.gz` | `ac41700ac2bb9fb171188f35e73481cfd9f1140c5781320b1e6304ee760d7166` | 992,131,123 |
| `ninfer-rtx4090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx4090.spdx.json` | `4ad1f5e8fcd610f2a7246e8284b8eb7870c4ec62a587f938d9bdfb564ae49a70` | 34,269 |
| `ninfer-rtx4090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx4090.cdx.json` | `60a1d35df6d328a9699a223d7bb8e19a3067967e80f6965f5e4278f72486df85` | 31,203 |
| `ninfer-rtx4090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx4090.SHA256SUMS` | `6b641aedd22e7ce5ff5df156e562295b714814bd58bb4c73a96e70783bb2114d` | 404 |
| `ninfer-rtx4090-native-v0.8.0-beta.3-source.tar.gz` | `21cf306d1781c31a7b660a8ecc8c845b85176cc80c1a04a4fb9b9820fdb831a7` | 12,577,731 |
| `Install-Release.ps1` | `2eedd45d9eab069a755d969ddba0c7f2b309470ec55d41859f4e76b09bb74e4d` | 88,913 |
| `Control-Release.ps1` | `159fba12c85adf4963d271a80c4fb7d3527e2b9043e64e74c43d4981336b1ce3` | 77,843 |
| `Control-GpuOwner.ps1` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `baaea4e29cf48ab80ed2fd08935e3e75ec4be119fa77058a03c8b2f739a1c5b8` | 16,952 |
| `package-build-receipt.json` | `1d72da4ee7d93dae00449798e48abefc18a2f27a9ad603c5c3a3c51ff1765ebc` | 4,504 |
| `SHA256SUMS` (outer checksums) | `8d18d8facc27ef3dc69236efd410d003adf1953716cc4b797381baa706c425b4` | 1,129 |

- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-3090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-3090-beta.3)
  (published `2026-11-12T04:40:48Z`, source `48c8ac4644322f024b5c3bd5b657af5874567251`, CUDA 13.3.73
  `sm_86`, MSVC 19.44.35229.0, selected build profile `native-v0.8.0-beta.3-tc-rtx3090` bound by
  [`rtx3090-profile-selection.json`](../releases/v0.18.0/qualification/rtx3090-profile-selection.json)
  `f7611ba5` with preserved default fallback `2d7ae439` / server `3b2bbe88` not an in-place profile
  swap, profile `qwen38-3090-native-v0.8.0-beta.3`, public config `674d5260`, `release-spec.json`
  `c9622831`, installed release ID `qwen38-3090-native-v0.8.0-beta.3-48c8ac464432`, `34/34` tracked
  build artifacts matched across two rounds, server `e5713286`,
  [lane receipt](../releases/v0.18.0/qualification/rtx3090.json) `e7ac3ab7`: **227.17 tok/s** C1
  decode at **84.04%** DFlash2 K=7 acceptance, **974.85 tok/s** prefill, **189.12 s** / `189.119 s`
  exact 130,048-token retrieval, `1,647 / 1,650` cached tokens across `46.565 s` restart,
  `state_security` `802 ms`, `370 W` restored; `83/83` raw agent-parity positions in
  [`rtx3090-agent-parity.json`](../releases/v0.18.0/qualification/rtx3090-agent-parity.json)
  `76a0706b`; quality screen `466586d9`; fit `9bd9fd74`; `3/3` `beta.2` upgrade/rollback/repair
  rehearsals in [`rtx3090-upgrade.json`](../releases/v0.18.0/qualification/rtx3090-upgrade.json)
  `483a8395`; speed [`rtx3090-speed.json`](../releases/v0.18.0/qualification/rtx3090-speed.json)
  `a7bf3903` at weighted **1.5373** / min **1.3503**, `84/84` within-engine and `35/84` cross-engine
  identical under `26ce10a3`; both native outer sets authenticated in
  [`native-publication.json`](../releases/v0.18.0/qualification/native-publication.json) `c37f4a2f`
  and audited in [`receipt-audit.json`](../releases/v0.18.0/qualification/receipt-audit.json)
  `46cf2997`):

| RTX 3090 outer asset (`v0.8.0-qwen38-3090-beta.3`, selected `tc` profile) | SHA-256 | Bytes |
| --- | --- | ---: |
| `ninfer-rtx3090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `bf1ceaa9eb522a8c8d9372bec475d6e4e4666e6a995302cd20035e80ae3e5edd` | 1,011,087,765 |
| `ninfer-rtx3090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `8ac165c5a492406f9c2943f1ed7ed3c22da818c8aee75803d4eca341227f628c` | 34,269 |
| `ninfer-rtx3090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `269941ecea0ddcfa5d6fa9d3c0ce3b186428c476e2eda4d25d0fb9c7f6d41f21` | 31,203 |
| `ninfer-rtx3090-native-v0.8.0-beta.3-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `75a5f6b781271c2c76a036d09e667140c062f307304cfea5c1a4418813668a44` | 404 |
| `ninfer-rtx3090-native-v0.8.0-beta.3-source.tar.gz` | `eac24f8ea03cf0a309ec2a879eed7333569d027d78a577680a915459cfe73986` | 12,577,750 |
| `Install-Release.ps1` | `2eedd45d9eab069a755d969ddba0c7f2b309470ec55d41859f4e76b09bb74e4d` | 88,913 |
| `Control-Release.ps1` | `159fba12c85adf4963d271a80c4fb7d3527e2b9043e64e74c43d4981336b1ce3` | 77,843 |
| `Control-GpuOwner.ps1` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `baaea4e29cf48ab80ed2fd08935e3e75ec4be119fa77058a03c8b2f739a1c5b8` | 16,952 |
| `package-build-receipt.json` | `181a6166a775e8111278e47eb72073fb02c31dd6a05d2b34d592ae2df62a528c` | 4,508 |
| `SHA256SUMS` (outer checksums) | `74d33ed824008e5279b9ad2709a56e95e92d99b700c1c39b06026b90ef9c29e9` | 1,129 |

- **Oh My Pi client:** unmodified upstream `can1357/oh-my-pi` `v18.18.7`, release ID `440868478`,
  published `2026-11-10T20:23:32Z`, source `e325ffc73ab86e03bdd20a91b77d8e2b3964c906`, tree
  `9ba2abe1f1dd7c64b8d3f99dc0e41d689d96886c` (`omp-darwin-arm64` asset `732828892`, SHA-256
  `0cecaac781d3c37f32ff7ecf3b6ba94842e7f058358e4748d5071d772f0aa4df`, 221,982,864 bytes;
  `omp-windows-x64.exe` asset `732828893`, SHA-256
  `4a6e39ea34633e03d07a1543ba30842362311f920341378433aa31b6c1404491`, 250,108,928 bytes;
  `omp-linux-x64` asset `732828896`, SHA-256
  `ea6c216feb260a3766a591760aad06bdc608efd5c632912603f5ccb41b0a4bb1`, 286,136,496 bytes;
  `SHA256SUMS.txt` asset `732828898`, SHA-256
  `9a33908bc535d1fdc28997cd26f3056fb581558f8b0e812988ffd486f0112606`, 844 bytes in
  [`client-components.json`](../releases/v0.18.0/qualification/client-components.json) `210660f4`;
  [`stock-omp.json`](../releases/v0.18.0/qualification/stock-omp.json) `98a1e24d`;
  [18.18.6→18.18.7 review](measurements/2026-11-11-omp-18187-client-upgrade-review.json)).

Exact-source runtime full council on `F4` `48c8ac46` closed without remediation (nine dispositioned
rows, no in-scope residual P0/P1, three completed reviewers and one missing reviewer recorded as
missing evidence) and product full council on `34adfb0d` with stage `2a735da0` closed with verified
localized remediation in [`review/runtime-ledger.json`](../releases/v0.18.0/review/runtime-ledger.json)
(`05c6b207`; deferred items in [#161](https://github.com/alphastorm/omp-ninfer/issues/161) and
`alphastorm/ninfer` [#115](https://github.com/alphastorm/ninfer/issues/115)–[#118](https://github.com/alphastorm/ninfer/issues/118),
[#120](https://github.com/alphastorm/ninfer/issues/120),
[#121](https://github.com/alphastorm/ninfer/issues/121)). Fresh authorized-window acceptance on
frozen candidate `2a735da0367214b35a325f61865fb47f0ce872c7` on 2026-11-12 passed all five documented
routes / 31 blocks (RTX 5090 host 2/2, macOS 10/10 preview, Windows 5/5, native RTX 4090 7/7,
native RTX 3090 7/7), all three newly downloaded stock 18.18.7 clients, and the `v0.8.0-beta.3`
RTX 4090 native public-URL install ([`rtx4090-public-install.json`](../releases/v0.18.0/acceptance/rtx4090-public-install.json) `dc6bb12e`), `C1` fleet
probe, and third-execution RTX 3090 native public-URL install
([`rtx3090-public-install.json`](../releases/v0.18.0/acceptance/rtx3090-public-install.json)
`6b1ccac0`), `C2` fleet/fanout/parallel/compaction campaign, and
independent restorations without a waiver (**406.876 s** RTX 5090 hold, **509.857 s** RTX 4090
campaign, **`1,439.367` s** RTX 3090 campaign). On RTX 3090, attempt 1 passed all
seven documented blocks, failed its post-route subagent check on malformed `task` tool arguments
(five calls rejected for missing `context`), and restored; attempt 2 ran while the host's system
drive was full (`0.39 GiB` free when measured afterwards; `27` checkpoint writes failed with Windows error `112`, checkpoint
saves were refused for `capacity`, and admission waited behind an unsettled checkpoint save across
`2` HTTP `200`, `4` HTTP `503` `request_queue_timeout` `deferred by a pending checkpoint save`, and
`1` HTTP `499` before a `900 s` compaction timeout across a **1,618.414 s** failed window;
`Control-Release.ps1 -Action Stop` refused `9` sessions before empty-session `Start`/`Stop`
recovery); the founder-authorized third execution in fresh workspaces with an enforced **60 GiB**
free-space floor (`63.08` GiB free, recorded in shared native driver `accept-rtx4090-route.py`'s single
`--attempt 2` rerun slot because the frozen driver accepts only `--attempt 1|2`) passed every phase with zero disk-full errors
(`2` committed compactions in `747.00` s,
zero HTTP `503` responses, compaction projection
`cfa89628`, showing the request-level HTTP `503` half of
[ninfer#89](https://github.com/alphastorm/ninfer/issues/89) reproduced in acceptance only under
disk exhaustion).
[Documented routes](../releases/v0.18.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.18.0/acceptance/composed-external-installation.json) ·
[RTX 4090 public install](../releases/v0.18.0/acceptance/rtx4090-public-install.json) ·
[RTX 3090 public install](../releases/v0.18.0/acceptance/rtx3090-public-install.json) ·
[Restoration](measurements/2026-11-12-v0180-acceptance-restoration.json) ·
[Qualification](../releases/v0.18.0/qualification.json) ·
[Review ledger](../releases/v0.18.0/review/runtime-ledger.json).

### v0.17.0 public release — bounded resume admission, serving robustness, and stock OMP 18.18.6

Published 2026-11-10 (`2026-11-10T16:10:46Z`, GitHub release ID `440594229`, annotated tag
`v0.17.0` → `97dea2f00bce385e7fb80c4fddeb38a8f5897385`); superseded as GitHub `Latest` by `v0.18.0`
on 2026-11-12 (predecessor `v0.16.2`, published 2026-11-04).
The [release notes](../releases/v0.17.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.17.0/manifest.json) rebuild the RTX 5090 container runtime from release
source F3 `e0971faf221204047d5a4ed834e4e298740cee17` (`e0971faf`,
[fork PR #101](https://github.com/alphastorm/ninfer/pull/101)) on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, carry both published native Windows RTX 4090 and RTX
3090 `beta.2` packages unchanged at source `a87de3613c17bced777b446fb545f872d8395ec1` (`a87de361` on
`64d10fbf`), retain the shared published model container version 3
`81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes, revision
`1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`), and advance to
unmodified upstream OMP **18.18.6** client (`9058ab9d229663e229e2867824ba6df6f21e9e59`, tree
`fd379b65368a20c7648d97f2c2b99cc03e019254`, release ID `439766193`,
[client descriptor](../releases/v0.17.0/qualification/client-components.json) `d840d5e5`):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.6`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.6)
  (release ID `440258810`, published `2026-11-10T11:12:10Z`; source archive release
  [`v0.7.0-qwen38-5090-source.6`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.6),
  release ID `440260408`; runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.6`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.6),
  release ID `440262722`), CUDA 13.1.115 (`sm_120a`), GCC 13.3.0, build profile `rtx5090`,
  deployment profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, isolated host checkpoint
  directory `checkpoints-v017` mounted at `/checkpoints-v013`, `ninfer-serve`
  `dc86e101c2c6a0fb03875e746448c4008d5dfce0633a0c8e3e830b61ac820c29`, OCI image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:7a19576b334b54f8bfca0e022626969bd47ca376ac600a93eb6117dcafd89233`
  on reused runtime base
  `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
  (`runtime-base-a87de361-20261103`,
  [base receipt](../releases/v0.17.0/qualification/runtime-base.json) `cf0fe8e6`), bit-identical
  same-path double build across `664` build artifacts and all `3` package outputs
  ([build identity](../releases/v0.17.0/qualification/runtime-build-identity.json),
  [asset authentication](../releases/v0.17.0/qualification/runtime-artifacts.json) `37b6162c`,
  [lane receipt](../releases/v0.17.0/qualification/rtx5090.json) `11fde294`: **181.92 tok/s** server
  / **180.40 tok/s** wall decode over 2,048 tokens at **0.244** DFlash2 K=7 acceptance and **2.71
  tokens/round**, **56.63 s** cold exact 130,048-token retrieval at **2,296.5 tok/s** wall / **56.53
  s** server prefill, `agent_protocol` passed across Docker restart, **30,398 MiB** idle/final VRAM,
  `0` transient retries; exact-source RC
  [`runtime-rc.json`](../releases/v0.17.0/qualification/runtime-rc.json) `bed3a245`: `12/12` phases
  passed, `66/66` historical host, `54/54` current host including `35/35` EngineCore and Scheduler
  regressions, `11/11` dense real-model tests, `1/1` durable pressure overlap, four-boot schema 3
  restart, product-shape, exact-profile, and PRODUCT protocol):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.6` / `source.6` / `runtime-beta.6`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `731137743` | `d7f1ca4fdca2555a2e36ce84121737e9910e559f4519e24a848f0451214ea180` | 580,026,014 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `731137751` | `d9ea727c7d415c8189f0c76708fa665ebd4df4c025764906f8e7c48cb6356a4e` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `731137746` | `beb70158323695ac2bc562e0c2f0ae6c55ee5fb6e8270c1df5cfb09a0d9f994b` | 251 |
| `runtime-source-e0971faf.tar.gz` (`v0.7.0-qwen38-5090-source.6`) | `731142675` | `73749f93241ff6990873b8d18a9c7d5687dee101af94683076d9c077795ce478` | 12,820,073 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.6.json` (`v0.7.0-qwen38-5090-runtime-beta.6`) | `731150672` | `c43645c8ef1906b36ec7f63f7de1e8c6eaef5b1d8e25c49e875b11140bc727e9` | 1,215 |

- **RTX 4090 native Windows (`rtx4090-windows-native`, carried unchanged):** component prerelease
  [`v0.8.0-qwen38-4090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-4090-beta.2)
  (release ID `434179056`, published `2026-11-04T16:40:47Z`, source `a87de3613c17bced777b446fb545f872d8395ec1`,
  package `d9b10b47` / 991,981,865 B, server `ffee91bf`, SPDX `e4be92e4`, CycloneDX `a341bb61`,
  checksums `71181231`, profile `qwen38-4090-native-v0.8.0-beta.2`, public config `ae27dc44`,
  `release-spec.json` `a8e4c408`, installed release ID `qwen38-4090-native-v0.8.0-beta.2-a87de3613c17`;
  carried [lane receipt](../releases/v0.17.0/qualification/rtx4090.json) `254167f2`: **254.59 tok/s**
  C1 decode at **83.88%** DFlash2 K=7 acceptance, **2,133.04 tok/s** prefill, **83.54 s** exact
  130,048-token retrieval; carried quality screen `f6e5a913`, fit `b22956aa`, speed
  [`rtx4090-speed.json`](../releases/v0.17.0/qualification/rtx4090-speed.json) `e48aba81` under
  [`native-speed-decision.json`](../releases/v0.17.0/qualification/native-speed-decision.json)
  `5c09de6a`, and rehearsal decision
  [`rtx4090-rehearsal-harness-decision.json`](../releases/v0.17.0/qualification/rtx4090-rehearsal-harness-decision.json)
  `f1fcd1bb`; full 11-asset table in the `v0.16.2` entry below).
- **RTX 3090 native Windows (`rtx3090-windows-native`, carried unchanged):** component prerelease
  [`v0.8.0-qwen38-3090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-3090-beta.2)
  (release ID `434175815`, published `2026-11-04T16:38:17Z`, source `a87de3613c17bced777b446fb545f872d8395ec1`,
  package `97a8e634` / 1,008,989,809 B, server `15a4db46`, SPDX `051a81e2`, CycloneDX `255874bf`,
  checksums `289d7c94`, profile `qwen38-3090-native-v0.8.0-beta.2`, public config `238ccad7`,
  `release-spec.json` `92ab0c4a`, installed release ID `qwen38-3090-native-v0.8.0-beta.2-a87de3613c17`;
  carried [lane receipt](../releases/v0.17.0/qualification/rtx3090.json) `b742870e`: **148.70 tok/s**
  C1 decode at **83.88%** DFlash2 K=7 acceptance, **978.72 tok/s** prefill, **188.94 s** exact
  130,048-token retrieval; carried quality screen `20332928`, fit `c1c3d0aa`, and speed
  [`rtx3090-speed.json`](../releases/v0.17.0/qualification/rtx3090-speed.json) `852e13ca` under
  `5c09de6a`; full 11-asset table in the `v0.16.2` entry below, audited byte-for-byte in
  [`receipt-audit.json`](../releases/v0.17.0/qualification/receipt-audit.json) `c137388a`).
- **Oh My Pi client:** unmodified upstream `can1357/oh-my-pi` `v18.18.6`, release ID `439766193`,
  published `2026-11-09T23:30:49Z`, source `9058ab9d229663e229e2867824ba6df6f21e9e59`, tree
  `fd379b65368a20c7648d97f2c2b99cc03e019254` (`omp-darwin-arm64` asset `729375455`, SHA-256
  `ed2e63eb43888eb76cb1409b245b1db4557c94dfad52dc545c9aaca01ebce82d`, 221,867,152 bytes;
  `omp-windows-x64.exe` asset `729375449`, SHA-256
  `dfb15c27cb2ea192a94761c26aa5cd4eed54b1e0a5a85c02938ab07d769bc8f7`, 249,985,024 bytes;
  `omp-linux-x64` asset `729375448`, SHA-256
  `a8059b95de5eaba0b3fb6f7182842d661feae29cb2931cdbeba2986db4751ecb`, 286,021,808 bytes;
  `SHA256SUMS.txt` asset `729375445`, SHA-256
  `3d11ad7277e7ad65ea76963b60c0db21d57ad7c0621a94a9379f2e851939f280`, 844 bytes in
  [`client-components.json`](../releases/v0.17.0/qualification/client-components.json) `d840d5e5`;
  [18.15.0→18.18.6 review](measurements/2026-11-10-omp-18186-client-upgrade-review.json) `aad29cd6`).

The runtime full council (`CR-20261110T083627Z-a3fa0550` on `a3fa0550`, remediated at F3 `e0971faf`
in [fork PR #101](https://github.com/alphastorm/ninfer/pull/101)), product full council
(`CR-20261110T121737Z-c4afc44f-product` on `c4afc44f` with route stage `076bbe4f`), and focused
waiver-support review (`CR-20261110T144437Z-f85af622-waiver` on `f85af622`, remediated at
`bf2a63a0` in [#150](https://github.com/alphastorm/omp-ninfer/pull/150)) closed by accountable-lead
disposition in [`review/runtime-ledger.json`](../releases/v0.17.0/review/runtime-ledger.json)
(`5f8d6e4a`; deferred tooling items in [#149](https://github.com/alphastorm/omp-ninfer/issues/149)).
Fresh authorized-window acceptance on frozen candidate `076bbe4f5abd68c8a0a1ba2efa0d08e881970e11` on
2026-11-10 passed all five documented routes / 31 blocks (RTX 5090 host 2/2, macOS 10/10 preview,
Windows 5/5, native RTX 4090 7/7, native RTX 3090 7/7), all three newly downloaded stock 18.18.6
clients, and the `v0.8.0-beta.2` RTX 4090 native public-URL install (`already_installed`, exact
bytes, unchanged pointers), `C1` fleet probe, and independent restoration (**408.213 s** RTX 5090
accepted and all-attempt hold, restoring the incumbent container, digest-pinned image `a0cbb8a5`,
checkpoint mount, and `unless-stopped`; **508.420 s** RTX 4090 campaign window, restoring 450 W).
On RTX 3090, all seven documented route blocks, four-way `C2` fleet/fanout, and parallel stock OMP
overlap at limit 2 passed before the post-route `native-probes` automatic-compaction campaign
failed (**1,727.696 s** elapsed; `compaction` probe timed out after `900 s` with `8` HTTP `503`
`request_queue_timeout` responses, `2` HTTP `499` cancellations, and `0` resident work; subsequent
managed Stop `graceful_incomplete_shutdown` saved `2` / skipped `5` / refused `3`, reason
`capacity`), waived by the founder in
[`rtx3090-route-waiver.json`](../releases/v0.17.0/qualification/rtx3090-route-waiver.json)
(`19f2c0ef`, canonical compaction projection `bcdf026d`); native behavior completion, structured
outage, a passing wrapper restoration audit, and anonymous public-install acceptance are not
claimed, and lead recovery via empty-session `Start` to ready then `Stop` (`graceful`, `0` refused,
`370 W` restored, tasks `Ready`, `0` listeners, identical canonical cross-lane census `db1634a7`;
evidence `fabb50de`) is bound separately.
[Documented routes](../releases/v0.17.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.17.0/acceptance/composed-external-installation.json) ·
[RTX 4090 public install](../releases/v0.17.0/acceptance/rtx4090-public-install.json) ·
[Restoration](measurements/2026-11-10-v0170-acceptance-restoration.json) ·
[Qualification](../releases/v0.17.0/qualification.json) ·
[Review ledger](../releases/v0.17.0/review/runtime-ledger.json).

### v0.16.2 public release — durable-export Host reclaim and stock OMP 18.15.0

Published 2026-11-04 (`2026-11-04T20:24:33Z`, GitHub release ID `434412723`, annotated tag
`v0.16.2` → `4012e4d7d23b5af98068d008339293bb02bfddc7`); superseded as GitHub `Latest` by `v0.17.0`
on 2026-11-10 (predecessor `v0.16.0`, published 2026-11-01; the held `v0.16.1` client-only candidate
remains unpublished).

The [release notes](../releases/v0.16.2/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.16.2/manifest.json) bind all three GPU lanes to one frozen engine source
`a87de3613c17bced777b446fb545f872d8395ec1` (`a87de361`) on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, retaining the shared published model container version 3
`81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes, revision
`1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`) and advancing to
unmodified upstream OMP **18.15.0** client (`3fedf8d53267e32a6d7521ce725fdcc4a36fdc67`, tree
`48bc72ba2418c0b78163d9769e91a0d8683e642b`, release ID `430630500`,
[client descriptor](../releases/v0.16.2/qualification/client-components.json) `eb08fbb9`):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.5`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.5)
  (release ID `432317574`, published `2026-11-03T05:41:19Z`; source archive release
  [`v0.7.0-qwen38-5090-source.5`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.5),
  release ID `432318486`; runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.5`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.5),
  release ID `432319428`), CUDA 13.1.115 (`sm_120a`), GCC 13.3.0, build profile `rtx5090`,
  deployment profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, `ninfer-serve`
  `cc99a46097b6da5f9ec3ce671a7818d29754013ba520800f756110b9211bb06e`, OCI image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:a0cbb8a5f933ec8aeec9a7defa07d78a835c1093d1d98f5f842267287efa3f71`
  on runtime base
  `ghcr.io/alphastorm/ninfer@sha256:28857182859a8f4993090521899b11a3f8676cb174c59adc626485e9f01472a3`
  (`runtime-base-a87de361-20261103`,
  [base receipt](../releases/v0.16.2/qualification/runtime-base.json) `cf0fe8e6`), bit-identical
  same-path double build across `661` build artifacts and all `3` package outputs (replacing the
  `v0.16.0` reproducibility exception;
  [lane receipt](../releases/v0.16.2/qualification/rtx5090.json) `bfd0ec1a`: **182.02 tok/s** server
  / **180.50 tok/s** wall decode over 2,048 tokens at **0.244** DFlash2 K=7 acceptance and **2.71
  tokens/round**, **56.49 s** cold exact 130,048-token retrieval at **2,302.3 tok/s** wall / **56.38
  s** server prefill, `agent_protocol` passed across Docker restart, **30,398 MiB** idle/final VRAM;
  exact-source RC `66/66` historical host, `11/11` dense, `1/1` durable pressure overlap, `44`
  current host contract tests, four-boot restart restore, `60` flags, `146,368` automatic KV tokens;
  `88/88` agent-probe positions judged — `72` same-subject carried and `16` corrected — under the
  exact founder waiver [`rtx5090-restore-position-waiver.json`](../releases/v0.16.2/qualification/rtx5090-restore-position-waiver.json)
  `b8f6e264` on position 3 `restore_0` at `0.481856409 s` vs `0.481568998 s` bound and `0.231568998
  s` incumbent, while the overall corrected-run summary retains an operator `PermissionError`):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.5` / `source.5` / `runtime-beta.5`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `704459051` | `26b5c1e2b2b9dc48007860ebefddafc4d37b5e264ba972f8b4902444a28a382d` | 579,818,685 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `704459050` | `3ecc58adb355cc6790add313aa701da86d52df78103d4b7f5d3ab831dd0545de` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `704459048` | `af65ef00fe6fc675183abd80e933d02bc13fd71f5456d808f37de9c986e85edf` | 251 |
| `runtime-source-a87de361.tar.gz` (`v0.7.0-qwen38-5090-source.5`) | `704462637` | `2f0b68e492c7e7e87c9c31311b7cae8085f5b2906c3705cade8692b8b7531e94` | 12,776,830 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.5.json` (`v0.7.0-qwen38-5090-runtime-beta.5`) | `704466258` | `5ae2f4a161238595d9737cec470dcc55799acbd8c226dbe8cd359aa249c36e5e` | `1215` |

- **RTX 4090 native Windows (`rtx4090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-4090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-4090-beta.2)
  (release ID `434179056`, published `2026-11-04T16:40:47Z`), CUDA 13.3.73 (`sm_89`), MSVC
  `19.44.35229.0`, build profile `native-v0.8.0-beta.2-rtx4090`, deployment profile
  `qwen38-4090-native-v0.8.0-beta.2`, public configuration
  `ae27dc446634048cec913fd42efc5971fb0ad950eed154ecce6aaa981eec4c9b`, `release-spec.json`
  `a8e4c40878d4fa20724e309bc7752e14312022eee4a3602bb47cc1ee3d47e30a` (scratch port-only qualified
  configuration `798080fcd68eddd30bb7e0463f559d548fb1deecf190981a36239a6a2441170a`),
  `ninfer-serve.exe` `ffee91bf17c261ae9b85791fc52528f7f1ef5c985c4d55feb7ee65174c96c73d`, installed
  release ID `qwen38-4090-native-v0.8.0-beta.2-a87de3613c17`
  ([lane receipt](../releases/v0.16.2/qualification/rtx4090.json), SHA-256 `254167f2`: **254.59
  tok/s** C1 decode at **83.88%** DFlash2 K=7 acceptance, **2,133.04 tok/s** prefill, **83.54 s**
  exact 130,048-token retrieval, `1,647` explicit-save and `1,650` graceful-stop cached tokens
  across `42.517 s` restart, canonical schema 2 protocol at full 15,747.734375 MiB and reduced
  12,758.578125 MiB shared Host budgets, `Group64` A8 and FP32 head logits off, isolated
  scratch-lineage rollback `not_applicable`, 450 W restored on stop;
  [quality screen](../releases/v0.16.2/qualification/rtx4090-windows-native.quality-screen.json)
  `f6e5a913` 1,120-prompt zero paired metric difference vs `beta.1` and `80/80` determinism;
  [fit](../releases/v0.16.2/qualification/rtx4090-windows-native.fit.json) `b22956aa` `1,008 MiB`
  available >= `640 MiB` floor; `82/83` measured agent-probe parity passes with founder waiver
  [`rtx4090-restore-position-waiver.json`](../releases/v0.16.2/qualification/rtx4090-restore-position-waiver.json)
  `4127964f` on position 4 `restore_1` cached-minus-prompt `-52` vs `-48`; `v0.8.0-beta.1`
  upgrade/rollback/repair rehearsal `3/3` scenarios passed under
  [`rtx4090-rehearsal-harness-decision.json`](../releases/v0.16.2/qualification/rtx4090-rehearsal-harness-decision.json)
  `f1fcd1bb`, archive digests `04d3faa2` / `928b6921` / `4b585fd6`; 108-role + 7-supplemental ABBA
  no-regression speed [`rtx4090-speed.json`](../releases/v0.16.2/qualification/rtx4090-speed.json)
  `e48aba81` vs published `beta.1` under
  [`native-speed-decision.json`](../releases/v0.16.2/qualification/native-speed-decision.json)
  `5c09de6a`: `role108` weighted **0.9996** (`0.9995778248`), `all115` **0.9996** (`0.9996281435`),
  minimum case **0.9989** (`0.9988670028`), `115/115` normalized outputs byte-identical):

| RTX 4090 asset (`v0.8.0-qwen38-4090-beta.2`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx4090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx4090.tar.gz` | `710167025` | `d9b10b47f1e7fad8413dc95347dbdd11d91636aec11552c29c1dc94246ca6d5b` | 991,981,865 |
| `ninfer-rtx4090-native-v0.8.0-beta.2-source.tar.gz` | `710166971` | `122fb22fa02650afcbf7c32cd12c2e2c77a431fb819058996d5608c6f24a4e0a` | 12,478,891 |
| `ninfer-rtx4090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx4090.spdx.json` | `710167027` | `e4be92e4c8e47dc0855ef326a8689c13fe99c41bbdfb023f019799f54b8db27f` | 34,269 |
| `ninfer-rtx4090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx4090.cdx.json` | `710166966` | `a341bb617c33ee91da130f90645bde4e37f016abc9dc55a17e519eb96d3b08af` | 31,203 |
| `ninfer-rtx4090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx4090.SHA256SUMS` | `710167011` | `b91f2b10c2787cc95bac5688ad9cc7c1bf19a5c445b146f3e297e5e37ba9e9aa` | 404 |
| `package-build-receipt.json` | `710167030` | `d599a706b8157d3108ec7cae3955a2f35ebe45a98fd6224d62e56f5c5720058f` | 4,504 |
| `Install-Release.ps1` | `710166972` | `1a35cd2ddfe4393545521f9d58d2ffbd4467b47efe676eb80a79e0bb886beedc` | 88,564 |
| `Control-Release.ps1` | `710166973` | `d6aa936a49bc7406421d4daf92e2c1af157093481c6f8257d7660d3a2d460cf5` | 76,671 |
| `Control-GpuOwner.ps1` | `710166986` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `710167051` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `710167054` | `71181231e7507dbd7bdc8106891c759f18fe6bb8439753212e6d7dfc6d356ef7` | 1,129 |

- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-3090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-3090-beta.2)
  (release ID `434175815`, published `2026-11-04T16:38:17Z`), CUDA 13.3.73 (`sm_86`), MSVC
  `19.44.35229.0`, build profile `native-v0.8.0-beta.2-rtx3090`, deployment profile
  `qwen38-3090-native-v0.8.0-beta.2`, public configuration
  `238ccad7ba6dca673d845c183b6c3de3a49bd2ce75090f20f669b2d6f83dda6f`, `release-spec.json`
  `92ab0c4a09382ac737172591530f4d87b0c580e06361a495e1af5b9e3685b2bf` (scratch port-only qualified
  configuration `1454be5646188a88ff0b880424a839e1881560ca11a57aa5b19b55d8802b7c61`),
  `ninfer-serve.exe` `15a4db46db09dce695f1c55a9996b30408fa93ed864d881872f9ae7306fbab0f`, installed
  release ID `qwen38-3090-native-v0.8.0-beta.2-a87de3613c17`
  ([lane receipt](../releases/v0.16.2/qualification/rtx3090.json), SHA-256 `b742870e`: `15/15`
  phases passed, **148.70 tok/s** C1 decode at **83.88%** DFlash2 K=7 acceptance, **978.72 tok/s**
  prefill, **188.94 s** exact 130,048-token retrieval, `1,647` explicit-save and `1,650`
  graceful-stop cached tokens across `56.735 s` restart, schema 2 normal and `17,878.578125 MiB`
  pressure product protocol without the historical `agent_protocol.py` override, `state_security`
  `866 ms`, isolated scratch-lineage rollback `not_applicable`, 370 W restored on stop;
  [quality screen](../releases/v0.16.2/qualification/rtx3090-windows-native.quality-screen.json)
  `20332928` 1,120-prompt zero paired metric difference vs `beta.1` and `80/80` determinism;
  84-role depth-0 ABBA no-regression speed
  [`rtx3090-speed.json`](../releases/v0.16.2/qualification/rtx3090-speed.json) `852e13ca` vs
  published `beta.1` under `5c09de6a`: weighted **1.0003** (`1.0002518490`), minimum case
  **0.9988** (`0.9987703200`), `84/84` normalized outputs byte-identical;
  [fit](../releases/v0.16.2/qualification/rtx3090-windows-native.fit.json) `c1c3d0aa` `1,059 MiB`
  available >= `768 MiB` floor; `82/83` measured agent-probe parity passes with founder waiver
  [`rtx3090-sibling-position-waiver.json`](../releases/v0.16.2/qualification/rtx3090-sibling-position-waiver.json)
  `f0c17efe` on sibling position 1 `base` at `0.4975294 s` vs `0.4644353 s` bound; `v0.8.0-beta.1`
  upgrade/rollback/repair rehearsal `3/3` scenarios passed on the unmodified source harness, archive
  digests `c4059a32` / `292a5771` / `32b66c5a`):

| RTX 3090 asset (`v0.8.0-qwen38-3090-beta.2`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx3090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `710159094` | `97a8e6340397d6a925cbabc6ffbb6f219a4b00f19b2f5d8e4be6cd14d41f3ed9` | 1,008,989,809 |
| `ninfer-rtx3090-native-v0.8.0-beta.2-source.tar.gz` | `710159032` | `d035aa600f5b670c4b7283400de6cfb84767f2c54e321d05f633e3b94d8e1b35` | 12,478,971 |
| `ninfer-rtx3090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `710159088` | `051a81e22f25925cb31a0e240bf6ca9795bc9ff74f45a379c6a49095a2b47c34` | 34,269 |
| `ninfer-rtx3090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `710159024` | `255874bfa4c9d0af40e02b1a723d5b3df6755f5a31b3563f85765b3d5826e6e0` | 31,203 |
| `ninfer-rtx3090-native-v0.8.0-beta.2-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `710159084` | `775ec26607a3c8e50bb1f22e6a227988ce8ed1924f990332c7bed41586fbd1d6` | 404 |
| `package-build-receipt.json` | `710159107` | `5cb2964f5dc3c67d0fdfbd33d93ac2d7c76211845ec612e8e36613d473d92f04` | 4,505 |
| `Install-Release.ps1` | `710159035` | `1a35cd2ddfe4393545521f9d58d2ffbd4467b47efe676eb80a79e0bb886beedc` | 88,564 |
| `Control-Release.ps1` | `710159060` | `d6aa936a49bc7406421d4daf92e2c1af157093481c6f8257d7660d3a2d460cf5` | 76,671 |
| `Control-GpuOwner.ps1` | `710159026` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `710159121` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `710159124` | `289d7c94eae315a3aa4cc1c73c0f7e937b1e4ee430f0ec18e3ba35186436d24d` | 1,129 |

- **Oh My Pi client:** unmodified upstream `can1357/oh-my-pi` `v18.15.0`, release ID `430630500`,
  published `2026-11-01T14:17:08Z`, source `3fedf8d53267e32a6d7521ce725fdcc4a36fdc67`, tree
  `48bc72ba2418c0b78163d9769e91a0d8683e642b` (`omp-darwin-arm64` asset `698539455`, SHA-256
  `d36dfabf0ee52d6f08efadb59c46f0349545c6f6975522417adae29646e73e34`, 215,295,120 bytes;
  `omp-windows-x64.exe` asset `698539443`, SHA-256
  `978846a816cb77f44a55e32b16493375ca837fbf87e0aec35a9c1c934bff0cd0`, 243,250,176 bytes;
  `omp-linux-x64` asset `698539441`, SHA-256
  `6737ee2415555a3656cc7b89c14d1c25c18658ee4c0fd4f7309705149ccb7b0f`, 276,785,328 bytes;
  `SHA256SUMS.txt` asset `698539453`, SHA-256
  `c866af8cc5c8f04d0baee8b5a836b63419b6fa6095061685588af3a3cbe52f72`, 844 bytes in
  [`client-components.json`](../releases/v0.16.2/qualification/client-components.json) `eb08fbb9`;
  [18.14.2 review](measurements/2026-11-01-omp-18142-client-upgrade-review.json) `59b0b98a` and
  [18.15.0 review](measurements/2026-11-01-omp-18150-client-upgrade-review.json) `20a1eb15`).

The exact-source runtime full council (`CR-20261103T055202Z-a87de361`) and focused product reviews
(on candidate `c6fc8465` and waiver tooling `ff0f3811`/`3ad37ea8`) closed by accountable-lead
disposition in [`review/runtime-ledger.json`](../releases/v0.16.2/review/runtime-ledger.json)
(`a9af59b5`), with all four runtime composition controls verified (deferred items in
[#138](https://github.com/alphastorm/omp-ninfer/issues/138) and `alphastorm/ninfer`
[#87](https://github.com/alphastorm/ninfer/issues/87)–[#90](https://github.com/alphastorm/ninfer/issues/90)).
Fresh authorized-window acceptance on frozen candidate `c6fc8465611a89fd85730f0653f670d2a314a721` on
2026-11-04 passed all five documented routes / 31 blocks (RTX 5090 host 2/2, macOS 10/10 preview,
Windows 5/5, native RTX 4090 7/7, native RTX 3090 7/7), all three newly downloaded stock 18.15.0
clients, and the `v0.8.0-beta.2` RTX 4090 native public-URL install (`already_installed`, exact
bytes, unchanged pointers), `C1` fleet probe, and independent restoration (**418.529 s** RTX 5090
accepted and all-attempt hold, restoring the incumbent container, digest-pinned image, checkpoint
mount, and `unless-stopped`; **512.549 s** RTX 4090 campaign window, restoring 450 W). On RTX 3090,
four-way fanout under `C2`, both stock OMP parallel-proof scenarios at limit 2, and two committed
automatic-compaction/control-recall epochs passed before the separate structured-outage managed Stop
failed (`1,294.095 s` elapsed; `graceful_incomplete_shutdown`, saved `1` / skipped `8` / refused
`1`, reason `capacity`, reclaimed Host bytes `0`), waived by the founder in
[`rtx3090-route-waiver.json`](../releases/v0.16.2/qualification/rtx3090-route-waiver.json)
(`7e436263`); RTX 3090 behavior completion, a passing wrapper restoration audit, and anonymous
public-install acceptance are not claimed, and operator recovery via empty-session
`Control-Release.ps1 -Action Start` then `-Action Stop` (`0` refused, `370 W` restored, tasks
`Ready`, no listener; evidence `f9ada0b8`) is bound separately.
[Documented routes](../releases/v0.16.2/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.16.2/acceptance/composed-external-installation.json) ·
[RTX 4090 public install](../releases/v0.16.2/acceptance/rtx4090-public-install.json) ·
[Restoration](measurements/2026-11-04-v0162-acceptance-restoration.json) ·
[Qualification](../releases/v0.16.2/qualification.json) ·
[Review ledger](../releases/v0.16.2/review/runtime-ledger.json).

### v0.16.0 public release — native DFlash2 K7, RTX 3090 concurrency 2, and unified engine fixes

Published 2026-11-01 (`2026-11-01T14:15:43Z`, GitHub release ID `430629884`, annotated tag
`v0.16.0` → `83e2bdd5674d653428f2d4df82614fc6d4b3d304`); superseded as GitHub `Latest` by `v0.16.2`
on 2026-11-04 (predecessor `v0.15.0`, published 2026-10-30; `v0.16.0` supersedes the planned
`v0.15.1` patch, while the held `v0.16.1` client-only candidate remains unpublished).

The [release notes](../releases/v0.16.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.16.0/manifest.json) bind all three GPU lanes to one frozen engine source
`26fa28d0e7834515508fc07ac503164a6effc820` (`26fa28d0`, tag `rebase/ckpt-native-n16`) on upstream
`Neroued/ninfer` master `64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, retaining the shared published
model container version 3 `81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da`
(20,437,521,664 bytes, revision `1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to
`qwen3_8_27b-v3.ninfer`) and unmodified upstream OMP **18.14.0** client (`31147f9d`, tree
`9a63b5bf`, [client descriptor](../releases/v0.16.0/qualification/client-components.json)):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.4`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.4)
  (release ID `430030594`,
  published `2026-10-31`; source archive release
  [`v0.7.0-qwen38-5090-source.4`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.4),
  release ID `430031357`;
  runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.4`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.4),
  release ID `430032530`),
  CUDA 13.1.115 (`sm_120a`), GCC 13.3, build profile `rtx5090`, deployment profile
  `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, `ninfer-serve`
  `bab3fd77e8b5cafb792d0e4648e5e2b0d935105557a0b08fb2541799a25ffce7` (`326,828,656` bytes), OCI
  image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:7a5a7bb88966512bcab2f711c1a7515bf0b8b834aaf0abd5456643493babb016`
  on reused runtime base
  `ghcr.io/alphastorm/ninfer@sha256:d4377ed01a5be949a90d3b403a3be2c5867a083cb1669379f60b25969ab7f22e`
  (`runtime-base-04b603aa-20261025`, original source `04b603aae4e9ce3c26f4175cf808180c0f05b5fe`),
  checked first build under the founder-approved 5090-only reproducibility exception
  ([lane receipt](../releases/v0.16.0/qualification/rtx5090.json) `2200fa44`: **181.78 tok/s** server
  / **180.25 tok/s** wall decode over 2,048 tokens at **0.244** DFlash2 K=7 acceptance and **2.71
  tokens/round**, **56.62 s** cold exact 130,048-token retrieval at **2,297.0 tok/s** wall / **56.51
  s** server prefill, `agent_protocol` passed across Docker restart, **30,398 MiB** idle VRAM,
  extracted executable `bab3fd77`; `26fa28d0` agent probes vs `v0.14.0`: `warm_arrival` 12/12,
  `agent_mix` 51/51, `sibling_continue` 5/5, `fleet_probe` `fanout` 11/11, 4-way concurrent fanout
  5/5 under rule `p16-agent-parity/2` pairing concurrent branches by server admission order, and
  two-restart `restore` waived by the founder at `0.526 s` vs `0.491 s` bound and `0.520 s` vs
  `0.492 s` bound with disclosure;
  exact-source RC `11/11` phases in `639.894 s`, `66/66` host, `11/11` dense, `146,368` automatic KV
  tokens unchanged; `T1` `84/84` request/output SHA-256 hash matches at `347.20 → 346.95 tok/s`,
  `×0.999282`):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.4` / `source.4` / `runtime-beta.4`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `695793799` | `f3a35cdb7859a576fa2ff7b474dfbd7ce5db37c7c756094cfd736d47fd284de0` | 579,765,099 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `695793800` | `b09ad9a7d06607f25600349f9e3aec751aaa5fe7387d9a756270abbcda47f7d7` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `695793801` | `cca65f0d3d3b3f0da14ebce077dbc7e31a2402059c86e6f5e86238a2304eada6` | 251 |
| `runtime-source-26fa28d0.tar.gz` (`v0.7.0-qwen38-5090-source.4`) | `695797881` | `1ef87d525976b770ae3ba9794587750bd2ba926dccc64e86d7cc2081d2674737` | 12,656,433 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.4.json` (`v0.7.0-qwen38-5090-runtime-beta.4`) | `695803477` | `c07dadc5fe1b20113ddd9cfbe07c7861c7975b96eed84b6b47f99ddf3266e7dc` | `1215` |

- **RTX 4090 native Windows (`rtx4090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-4090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-4090-beta.1)
  (release ID `430393957`),
  CUDA 13.3.73 (`sm_89`), MSVC `19.44.35229`, build profile `native-v0.8.0-beta.1-rtx4090`,
  deployment profile `qwen38-4090-native-v0.8.0-beta.1`, public configuration
  `f00cfac96000cf6f4e11676242d09e7a3bfdefba1d5e6b768a6c4ab7785ddbc5`, `release-spec.json`
  `aab7a74d9882d5d00eb025f9e36aaf40edd87ad49fea50682e11485c593d8c3f` (scratch port-only qualified
  configuration `418687a4f601684588d0e0efc1cbf388f608239958b34fc31b612a41a6faf421`, scratch
  package `1f23e5d20429cb8268415898c03f1347c981da6bf4ef31f751dc0aca4d9a5765`), `ninfer-serve.exe`
  `c6f59e9e7da2fafb8c2ded9e2cfaa63d8be5c9a91e4dbf615af42ffb4698be71` (`337,388,032` bytes),
  `ninfer.exe` `71242876cae4e605ed3ba6c4e6bc51b1c292a81fbda6262ed8ea82177b1d57fd`,
  `ninfer_bench.exe` `39223a1b07a595daced5920890933c49855c2f7a5c447a17d9485433de331723`, installed
  release ID `qwen38-4090-native-v0.8.0-beta.1-26fa28d0e783`
  ([lane receipt](../releases/v0.16.0/qualification/rtx4090.json), SHA-256 `69ebf60c`: 254.27 tok/s
  C1 decode at 83.88% DFlash2 K=7 acceptance, 2,139.14 tok/s prefill, 83.35 s exact 130,048-token
  retrieval, `1,647` explicit-save and `1,650` graceful-stop cached tokens across `42.213 s`
  restart, canonical schema 2 protocol at full 15,747.734375 MiB and reduced 12,758.578125 MiB
  shared Host budgets, `Group64` A8 and FP32 head logits off, isolated scratch-lineage rollback
  `not_applicable`, 450 W restored on stop;
  [`EXP-102`](../releases/v0.16.0/qualification/rtx4090-windows-native.quality-screen.json)
  `6231dccd` 1,120-prompt quality screen `9/9` primary bounds and `80/80` determinism passed;
  [`fit`](../releases/v0.16.0/qualification/rtx4090-windows-native.fit.json) `44c50008` `1,008 MiB`
  available >= `640 MiB` floor and `32/32` true-cold tokens identical; `83/83` agent-probe parity;
  `v0.7.0-beta.3` upgrade rehearsal `38a3a380` `3/3` scenarios (`1c` running upgrade `211.93 s`,
  `2c` forced first-`Start` rollback `211.37 s`, `3c` interrupted-install repair and reinstall
  `309.80 s`) passed; 108-role + 7-supplemental ABBA speed
  [`rtx4090-speed.json`](../releases/v0.16.0/qualification/rtx4090-speed.json) `32acdecc` `role108`
  weighted `×1.2736` at `139.87 → 178.13 tok/s`, all `115` cases `×1.2741`, `7` supplementals min
  `×1.0804`, `115/115` repeats per build and `43/115` cross-build byte-identical, with `log-024@0`
  at `0.934` / `139.41 → 130.19 tok/s` below the `0.95` per-case floor waived by the founder in
  [`rtx4090-speed-waiver.json`](../releases/v0.16.0/qualification/rtx4090-speed-waiver.json)
  `92b94c4a`):

| RTX 4090 asset (`v0.8.0-qwen38-4090-beta.1`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx4090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx4090.tar.gz` | `697480523` | `06526bdb630a87c860ceb0eaafb633df867181b596648897cb5a64a92e268f27` | 991,969,490 |
| `ninfer-rtx4090-native-v0.8.0-beta.1-source.tar.gz` | `697480498` | `b628ca5a5d55a91d89a705179885037a2ccd8b2a23f2809d00184e595b91cf5e` | 12,358,724 |
| `ninfer-rtx4090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx4090.spdx.json` | `697480516` | `825a8d30df95fbe7b60299c17abaa2f9d7f7319da6569fa2aab7e2bde0d108b1` | 34,269 |
| `ninfer-rtx4090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx4090.cdx.json` | `697480499` | `b8c8efcb7d562b4b29e1a41bd20ce68449e6c0bdc49a1d04f224916bc358f6ba` | 31,203 |
| `ninfer-rtx4090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx4090.SHA256SUMS` | `697480514` | `a134a60b1f21d645020f61b8d95a488fbd592d783156529ae9d99798f6337939` | 404 |
| `package-build-receipt.json` | `697480527` | `b0f94a57d2f0697b4e34558782cbd588796fce1694b97c1ff1d7bc1f8e5dcd9f` | 4,504 |
| `Install-Release.ps1` | `697480500` | `677c9aadab2081366df768c5bd0ce3cc683431f820a58d68ea4417246e4c1196` | 87,972 |
| `Control-Release.ps1` | `697480503` | `f6bbcef1f11a84edd3ecc74ed5ba32c3b01f7685e4610115b26bb80b1bfba3ae` | 76,428 |
| `Control-GpuOwner.ps1` | `697480502` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `697480537` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `697480538` | `bf1650ebcdd2760b77be11140e8af3f6eb1adc9a2b8e534832f708383b7a60eb` | 1,129 |

- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.8.0-qwen38-3090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.8.0-qwen38-3090-beta.1)
  (release ID `430392894`),
  CUDA 13.3.73 (`sm_86`), MSVC `19.44.35229`, build profile `native-v0.8.0-beta.1-rtx3090`,
  deployment profile `qwen38-3090-native-v0.8.0-beta.1`, public configuration
  `cbe67aae59707d188966b851e21539c84784138a69fc8769825a09eac8ba8866`, `release-spec.json`
  `7d2406a3a4a6f097214fd457e1a86eaff64a0066792a19cc3006b24532b800b3`, `ninfer-serve.exe`
  `72cd776be6caa99148757a88db8dca046f2c1fba67166975c8b4f2f84d94c624` (`342,580,224` bytes),
  `ninfer.exe` `871aff5093845bb116f800c249b79e5ba6ba4888462d15ee2a30ac8c2518e11b`,
  `ninfer_bench.exe` `0cb5d222b994bde1bb86d494a4c8310c0498480203c9d643b77352110f518f74`, installed
  release ID `qwen38-3090-native-v0.8.0-beta.1-26fa28d0e783` (scratch port-only qualified
  configuration `d114ddbbf187c22e1c5c2ce6699b4521e74fef21537c009859d176e0d1377271`, scratch
  package `c962422232df32db5d1bdd2bd678f93f93af35d799a377db72c3ce0864f613d0`;
  [lane receipt](../releases/v0.16.0/qualification/rtx3090.json), public sanitized SHA-256
  `48c7f635`, raw `038fe713`: `15/15` phases passed, `148.43 tok/s` C1 decode at `83.88%` DFlash2
  K=7 acceptance, `974.15 tok/s` prefill, `188.99 s` exact 130,048-token retrieval, `1,647`
  explicit-save and `1,650` graceful-stop cached tokens across `46.882 s` restart, schema 2 normal
  and `17,878.578125 MiB` pressure product protocol under the founder-approved `agent_protocol.py`
  `C2` precondition override `317b98ee` in
  [alphastorm/ninfer#56](https://github.com/alphastorm/ninfer/pull/56), `state_security` `898 ms`,
  isolated scratch-lineage rollback `not_applicable`, 370 W restored on stop;
  [`EXP-101`](../releases/v0.16.0/qualification/rtx3090-windows-native.quality-screen.json)
  `671659f0` 1,120-prompt quality screen `9/9` primary bounds and `80/80` determinism passed;
  84-role depth-0 ABBA speed [`rtx3090-speed.json`](../releases/v0.16.0/qualification/rtx3090-speed.json)
  `c904d341` weighted `×1.2684` at `79.37 → 100.67 tok/s`, min `0.9764× >= 0.95` on `log-024@0`,
  zero waived cases, `84/84` within-build and `36/84` cross-build byte-identical;
  [`fit`](../releases/v0.16.0/qualification/rtx3090-windows-native.fit.json) `662619d7` `1,059 MiB`
  available >= `768 MiB` floor and two `59,866`-token true-cold sessions `32/32` tokens identical;
  `83/83` agent-probe parity under `p16-agent-parity/2` plus `C2` `fanout-concurrency 4` `5/5` and
  `2 × 59,879`-token `18/18` HTTP 200 in `8218925c`; `v0.7.0-beta.3` upgrade rehearsal `631428b5`
  `3/3` scenarios (`1c` running upgrade `220.32 s`, `2c` forced first-`Start` rollback `206.96 s`,
  `3c` interrupted-install repair and reinstall `322.25 s`) passed, 370 W restored):

| RTX 3090 asset (`v0.8.0-qwen38-3090-beta.1`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx3090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `697475429` | `040d5923192a969dcb04bb63ff5c931f80bcf9a92f1f769f08e49e2121ad0e20` | 1,008,976,979 |
| `ninfer-rtx3090-native-v0.8.0-beta.1-source.tar.gz` | `697475407` | `349641aacece4e9582bffbfd73c768572ed364a0ad1032a21f6c1cc72f87c5df` | 12,358,849 |
| `ninfer-rtx3090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `697475431` | `6f78e190b4316293bfb49867ab8c4579c098294ebddab8fb1afbd7b70e1c2f76` | 34,269 |
| `ninfer-rtx3090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `697475408` | `3b217f69580ca659611de65493a7c8474518168bd3d152a9c0c6b9629c3bb6de` | 31,203 |
| `ninfer-rtx3090-native-v0.8.0-beta.1-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `697475424` | `854fbb50f7b1124f1ccf525ef7bb9e98dba3e5943989ec4bd25144990db75522` | 404 |
| `package-build-receipt.json` | `697475436` | `9e194b8f5c369aed77dd609bc4d1b3e93f60218f6a0969cb15e2689da1938263` | 4,505 |
| `Install-Release.ps1` | `697475405` | `677c9aadab2081366df768c5bd0ce3cc683431f820a58d68ea4417246e4c1196` | 87,972 |
| `Control-Release.ps1` | `697475413` | `f6bbcef1f11a84edd3ecc74ed5ba32c3b01f7685e4610115b26bb80b1bfba3ae` | 76,428 |
| `Control-GpuOwner.ps1` | `697475409` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `697475440` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `697475442` | `0fd18a355fbb4f9285bb1991e3fb2e804d7aafb58c7bccf2281805925ee64fa4` | 1,129 |

- **Oh My Pi client (carried unchanged from v0.15.0):** unmodified upstream `can1357/oh-my-pi`
  `v18.14.0`, release ID `428242783`, source `31147f9d1a76608549821c3759f8487b4d66c72d`, tree
  `9a63b5bfbb5971962c44fca660744b0d75dcd2c2` (`omp-darwin-arm64` `60884395`, 214,816,912 bytes;
  `omp-windows-x64.exe` `620a5935`, 242,797,056 bytes; `omp-linux-x64` `e7dd2b60`, 276,244,656
  bytes in [`client-components.json`](../releases/v0.16.0/qualification/client-components.json)).

Both G4 councils (`CR-20261031T162716Z-26fa28d0` on the common-engine fork, ledger `b2871c36`, and
`CR-20261101T123454Z-56899320-product` on product tooling, ledger `405c537a`) closed by round-1
accountable-lead disposition in [`review/runtime-ledger.json`](../releases/v0.16.0/review/runtime-ledger.json)
(`ab195970`) with no in-scope residual P0/P1 (deferred items in
[#88](https://github.com/alphastorm/omp-ninfer/issues/88)–[#90](https://github.com/alphastorm/omp-ninfer/issues/90),
[#128](https://github.com/alphastorm/omp-ninfer/issues/128) retaining
[#109](https://github.com/alphastorm/omp-ninfer/issues/109), and `alphastorm/ninfer`
[#50](https://github.com/alphastorm/ninfer/issues/50)–[#54](https://github.com/alphastorm/ninfer/issues/54);
this release closes `omp-ninfer` [#94](https://github.com/alphastorm/omp-ninfer/issues/94)–[#96](https://github.com/alphastorm/omp-ninfer/issues/96),
[#116](https://github.com/alphastorm/omp-ninfer/issues/116), and
[#117](https://github.com/alphastorm/omp-ninfer/issues/117)). Fresh authorized-window acceptance
passed on frozen candidate `56899320d416bafda5c15d7e454e9b593badc0a6` on 2026-11-01: all five
documented routes / 31 blocks (RTX 5090 host 2/2, macOS 10/10 preview, Windows 5/5, native RTX
4090 7/7 blocks and 22/22 route-behavior checks with first-of-lineage rollback `not_applicable`,
native RTX 3090 7/7 blocks and 22/22 route-behavior checks plus `C2` four-way fanout, parallel
stock OMP overlap at limit 2, and two automatic-compaction/control-recall epochs with
first-of-lineage rollback `not_applicable`), three newly downloaded stock 18.14.0 clients (plus
WSL2 Linux URL/hash installation, live tool/continuation, and runtime-outage checks), and both
`v0.8.0-beta.1` native public installs (`already_installed` verification for
`qwen38-4090-native-v0.8.0-beta.1-26fa28d0e783` and
`qwen38-3090-native-v0.8.0-beta.1-26fa28d0e783`). All three initial acceptance windows passed and
restored on the first attempt: the RTX 5090 acceptance-window hold completed in 412.552 s and the
native driver windows completed in 499.977 s (RTX 4090) and 1,225.308 s (RTX 3090), restoring the
RTX 5090 incumbent (`760fb6be`, `unless-stopped`, HTTP 200, Fleet healthy) and both promoted
canonical stopped native baselines at 450 W / 370 W (18/18 Restore and 18/18 final Audit checks per
native lane).
[Documented routes](../releases/v0.16.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.16.0/acceptance/composed-external-installation.json) ·
[Restoration](measurements/2026-11-01-v0160-acceptance-restoration.json) ·
[Qualification](../releases/v0.16.0/qualification.json) ·
[Review ledger](../releases/v0.16.0/review/runtime-ledger.json).

### v0.15.0 public release — stock OMP 18.14.0 with unchanged GPU lanes

Published 2026-10-30 (`2026-10-30T21:10:42Z`, GitHub release ID `429493153`, annotated tag
`v0.15.0` → `dff3622fd34d2e5726c508380229de87d402842e`); superseded as GitHub `Latest` by `v0.16.0`.

The [release notes](../releases/v0.15.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.15.0/manifest.json) bind unmodified upstream OMP **18.14.0** (upstream
release `v18.14.0`, release ID `428242783`, published `2026-10-29T18:25:10Z`, source commit
`31147f9d1a76608549821c3759f8487b4d66c72d`, source tree
`9a63b5bfbb5971962c44fca660744b0d75dcd2c2`;
[client descriptor](../releases/v0.15.0/qualification/client-components.json)) in place of 18.12.6:

| Platform | Asset | Asset ID | SHA-256 | Bytes |
| --- | --- | ---: | --- | ---: |
| macOS arm64 (preview) | `omp-darwin-arm64` | `689493880` | `608843959ab34295d52460dd09dd7d548b6c903c08a83c67954c2d4c36fd1f5a` | 214,816,912 |
| Windows x64 | `omp-windows-x64.exe` | `689493879` | `620a5935cdb6a9ed52d8b0c93892d6b5bb84155244a98f3be82af0455177bf29` | 242,797,056 |
| Linux x64 (WSL2) | `omp-linux-x64` | `689493890` | `e7dd2b606c4ebe9d1a7bcfad1b8820db968cd6b05409fed1c6bc8db0b6a95a8f` | 276,244,656 |

Per-model `compat.statefulResponses: true`, `includeEncryptedReasoning: false`,
`supportsReasoningSummary: false`, custom-host auto image detail, fail-closed configuration,
concurrency limits, and default compaction (111,412-token threshold for a 131,072-token context window) are
retained; `PI_OPENAI_STATEFUL` must be absent. Upstream release binaries are rebuilt with Bun 1.4.4
(addressing CVE-2026-91403 and CVE-2026-111497 documented in upstream 18.13.0), `qwen3.8-27b`
defaults to the `replace` edit tool while opaque `q38-ninfer` keeps `hashline`, provider-qualified
model selectors require exact matches, `model.loopGuard` settings reach custom `openai-responses`
models, and compaction bounds retained history and preserves a completed main summary if an optional
short summary fails.

All runtime component bytes, the shared published model container version 3 `81f924d4`
(20,437,521,664 bytes, revision `1cbd84e7`), serving limits, and profiles carry unchanged from
`v0.14.0` at common engine source `2c6f423bd817b6534158553e1b34ab4959c43165` on upstream
`Neroued/ninfer` master `64d10fbf`:

- **RTX 5090 container:** `v0.7.0-qwen38-5090-beta.3`, source `2c6f423b`, image `760fb6be` on base
  `d4377ed0`, server `55f0b95a`, model `81f924d4`, profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc` (DFlash2 draft window 7, BF16 KV, two requests in flight, `/checkpoints-v013`;
  [lane receipt](../releases/v0.15.0/qualification/rtx5090.json)).
- **RTX 4090 native Windows:** `v0.7.0-qwen38-4090-beta.3`, package
  `87038cfb749e00c3af4e590ddcde03f1e7628c8a8c8793b7137f770213865437`, server `5caa7780`, public
  configuration `b5cfbf50`, profile `qwen38-4090-native-v0.7.0-beta.3`, model `81f924d4` (MTP3, INT8
  KV, `Group64` A8 off, 640 MiB admission headroom, first-of-lineage rollback `not_applicable`;
  [lane receipt](../releases/v0.15.0/qualification/rtx4090.json)).
- **RTX 3090 native Windows:** `v0.7.0-qwen38-3090-beta.3`, package
  `a7637f6672d235e5abb4e54dbdb0689e43a96385b6200c647196aae66b7f42f3`, server `fedce425`, public
  configuration `d08d262b`, profile `qwen38-3090-native-v0.7.0-beta.3`, model `81f924d4` (MTP3, INT8
  KV, `Group64` A8 off, 768 MiB admission headroom, 350 W serving cap, first-of-lineage rollback
  `not_applicable`; stop a running v0.13.1 lane before upgrading,
  [#94](https://github.com/alphastorm/omp-ninfer/issues/94);
  [lane receipt](../releases/v0.15.0/qualification/rtx3090.json)).

The [host-free client review](measurements/2026-10-30-omp-18140-client-upgrade-review.json) records
source checks, all three asset identities, and two seven-check macOS loopback-stub rehearsals. The
changed-scope product-tooling council (`CR-20261030T194208Z-af62e766-product`) closed by
disposition with no in-scope residual P0/P1 after lead controls, and the carried runtime council
retains its original `v0.14.0` subject (`CR-20261028T031911Z-2c6f423b`) in
[`review/runtime-ledger.json`](../releases/v0.15.0/review/runtime-ledger.json) (deferred items in
[#117](https://github.com/alphastorm/omp-ninfer/issues/117) and fork-council residuals for the
deferred, unshipped native-DFlash2 candidate in
[#116](https://github.com/alphastorm/omp-ninfer/issues/116); native RTX 3090 DFlash2 was deferred at
the time to `v0.15.1` after fork-after-resume failed with `Native could not release an unreferenced
checkpoint owner`, fixed in `c3911a14` and shipped across both native lanes in `v0.16.0`). Fresh
authorized-window acceptance passed on frozen candidate
`af62e7662fdc7195f7c1c88f2278b15f63130eba`: all five documented routes / 31 blocks (RTX 5090 host
2/2, macOS 10/10 preview, Windows 5/5 with one explicit pre-publication clone substitution, native
RTX 4090 7/7 blocks and 19/19 route-behavior checks with first-of-lineage rollback
`not_applicable`, native RTX 3090 7/7 blocks and 19/19 route-behavior checks with first-of-lineage
rollback `not_applicable`), three newly downloaded stock 18.14.0 clients (plus WSL2 Linux URL/hash
installation, live tool/continuation, and runtime-outage checks), and both native public installs
(fresh first-lineage documented installs after temporarily preserving the canonical beta.3 install
roots and staging directories, followed by idempotent `already_installed` public-URL verification for
`qwen38-4090-native-v0.7.0-beta.3-2c6f423bd817` and
`qwen38-3090-native-v0.7.0-beta.3-2c6f423bd817`). Both initial acceptance windows passed and
restored without a corrected attempt or production upgrade: the RTX 5090 acceptance-window hold
completed in 403.884 s
and the native driver windows completed in 371.326 s (RTX 4090) and 394.389 s (RTX 3090), restoring
the RTX 5090 incumbent (`760fb6be`, `unless-stopped`) and both canonical beta.3 stopped native
baselines at 450 W / 370 W.
[Documented routes](../releases/v0.15.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.15.0/acceptance/composed-external-installation.json) ·
[Restoration](measurements/2026-10-30-v0150-acceptance-restoration.json) ·
[Qualification](../releases/v0.15.0/qualification.json).

### v0.14.0 public release — one engine source across all three lanes and stock OMP 18.12.6

Published 2026-10-28 (`2026-10-28T05:57:29Z`, GitHub release ID `426309668`, annotated tag
`v0.14.0` → `7c4c832a24479996d8ae84b65ccb7237a21749da`); superseded as GitHub `Latest` by `v0.15.0`.

The [release notes](../releases/v0.14.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.14.0/manifest.json) bind all three GPU lanes to one frozen engine source
`2c6f423bd817b6534158553e1b34ab4959c43165` on upstream `Neroued/ninfer` master
`64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, retaining the shared published model container version 3
`81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes, revision
`1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`) and unmodified
upstream OMP **18.12.6** client unchanged
([runtime publication](../releases/v0.14.0/qualification/runtime-publication.json),
[packaging inventory](../releases/v0.14.0/qualification/packaging.json),
[native publication](../releases/v0.14.0/qualification/native-publication.json)):

- **RTX 5090 container (`rtx5090`):** component prerelease
  [`v0.7.0-qwen38-5090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-beta.3)
  (release ID `426156233`, published `2026-10-28T01:08:55Z`; source archive release
  [`v0.7.0-qwen38-5090-source.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-source.3),
  release ID `426157044`, published `2026-10-28T01:08:59Z`; runtime image receipt release
  [`v0.7.0-qwen38-5090-runtime-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-5090-runtime-beta.3),
  release ID `426158097`, published `2026-10-28T01:11:06Z`), CUDA 13.1.115 (`sm_120a`), build
  profile `rtx5090`, deployment profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, `ninfer-serve`
  `55f0b95ac3609673ff544d9a512fb28aee9580b5948719dfac537858b6714467`, `ninfer`
  `09b0fb429d13f98fa98024222b2526a770009fbd55fc96eef22cc61a45629b2b`, OCI image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:760fb6bea925eb26d4fa53ab87a126494b69ba7bcfed515d23dee7afa65cdb2a`
  on runtime base
  `ghcr.io/alphastorm/ninfer@sha256:d4377ed01a5be949a90d3b403a3be2c5867a083cb1669379f60b25969ab7f22e`
  (`runtime-base-04b603aa-20261025`, original source `04b603aae4e9ce3c26f4175cf808180c0f05b5fe`),
  checked first build under the founder-approved 5090-only reproducibility exception
  ([lane receipt](../releases/v0.14.0/qualification/rtx5090.json): 182.49 tok/s server / 178.78
  tok/s wall decode over 2,048 tokens at 0.244 DFlash2 K=7 acceptance and 2.71 tokens/round,
  57.00 s cold exact 130,048-token retrieval / 56.416 s server prefill, 30,848 MiB idle VRAM;
  [durability](../releases/v0.14.0/qualification/durability.json): 20,926 cached tokens / 27
  byte-identical continuation bytes across four-boot restart;
  [concurrency](../releases/v0.14.0/qualification/concurrency.json): 35.5524 s 32 GB C2 durable
  pressure overlap, 1,074,790,400 bytes headroom, +2 MiB graph growth;
  [decode parity](../releases/v0.14.0/qualification/decode-parity.json): 84/84 request/output
  SHA-256 hash matches, 342.04 → 347.57 tok/s median decode, ×1.0162):

| RTX 5090 asset (`v0.7.0-qwen38-5090-beta.3` / `source.3` / `runtime-beta.3`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.tar.gz` | `683396640` | `b8f315bc3d735c1263d69ed2789bc5b4a6fc10c0652384fcd935d0137c9699fa` | 547,378,794 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.spdx.json` | `683396641` | `17b1c6bdb4c52a9f860c0f8fda1e882e5ed737ad1c6c0f8369a643f9daa67869` | 3,596 |
| `ninfer-qwen38-rtx5090-v0.7.0-linux-x86_64-cuda13.1.SHA256SUMS` | `683396642` | `9f5ed2e607345c23e97f7616ebba8f59ed18293a614e1fd337ffe4084c4366cc` | 348 |
| `runtime-source-2c6f423b.tar.gz` (`v0.7.0-qwen38-5090-source.3`) | `683399375` | `1964794f3b48998634b52c5bdc3fdf8a029e78d673af79b4c6211dc95fc161ff` | 12,538,488 |
| `ninfer-runtime-image-v0.7.0-qwen38-5090-beta.3.json` (`v0.7.0-qwen38-5090-runtime-beta.3`) | `683403283` | `204d28a40ff07beaa8d8303dab306331ab2198fa5c8bb105f8fce3d8b63de6ef` | 1,215 |

- **RTX 4090 native Windows (`rtx4090-windows-native`):** component prerelease
  [`v0.7.0-qwen38-4090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-4090-beta.3)
  (release ID `426225131`, published `2026-10-28T03:19:27Z`), CUDA 13.3.73 (`sm_89`), build profile
  `native-v0.7.0-beta.3-rtx4090`, deployment profile `qwen38-4090-native-v0.7.0-beta.3`, public
  configuration `b5cfbf50d264831832fbe69458b56629a65b0d5b5295ec8bbbd4ea2d73002c38` (scratch
  port-only qualified configuration
  `08f9a23f614b23a612c48f5c249e1def43bad370a0bd8a2ab66d20f6fcd2fb22`, scratch package
  `b3db62e5ff365042bfc51912e003e2db8c7e8e6ee700667ce176cb380a8c5821`), `ninfer-serve.exe`
  `5caa778029ba973ed06446f002d9da95faba0d70d66cb033abee7c4b88ad46e9`, `ninfer.exe`
  `7c1ef118556bf37a833b3c29dc4a5f1f69bd3f1d2191c114de85b0dabbbdb4f2`, `ninfer_bench.exe`
  `a73fafb3d288ed19dcf7ec1e441a66a40e409340151607508becff32ad82a9d4`, installed release ID
  `qwen38-4090-native-v0.7.0-beta.3-2c6f423bd817`
  ([lane receipt](../releases/v0.14.0/qualification/rtx4090.json): 151.54 tok/s C1 decode at
  87.59% MTP3 acceptance, 2,195.36 tok/s prefill, 81.78 s exact 130,048-token retrieval,
  1,647/1,650-token restart reuse across 34.062 s restart, canonical schema 2 protocol at full
  14,787.734375 MiB and reduced 12,438.578125 MiB shared Host budgets, `Group64` A8 off,
  first-of-lineage rollback `not_applicable`, 450 W restored on stop):

| RTX 4090 asset (`v0.7.0-qwen38-4090-beta.3`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx4090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx4090.tar.gz` | `683668562` | `87038cfb749e00c3af4e590ddcde03f1e7628c8a8c8793b7137f770213865437` | 954,798,284 |
| `ninfer-rtx4090-native-v0.7.0-beta.3-source.tar.gz` | `683668540` | `61ffe2be11ad27055fe1a1c361414988638b37578415ebe34cdf4e42642a0f1a` | 12,238,132 |
| `ninfer-rtx4090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx4090.spdx.json` | `683668563` | `e37f562032deb824459a978e64399138aed6b4afa74e559423d7025321473976` | 34,269 |
| `ninfer-rtx4090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx4090.cdx.json` | `683668546` | `02eb41f3569e68f5d95095467f9fc69a30715a23e124fa8245510f344210db04` | 24,578 |
| `ninfer-rtx4090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx4090.SHA256SUMS` | `683668561` | `6a3e43b5869f7ae61b7ea911e02182d3798728094134785bfeb040776989259e` | 404 |
| `package-build-receipt.json` | `683668567` | `b9e287bfa0c8c703be4f17baf604748fe1c89e6a89c4fda31ca005f3a6382036` | 4,504 |
| `Install-Release.ps1` | `683668543` | `f9ced520968196afc07b76b5a3264e9ec61d5f2b0d122242f096ee676861cbd9` | 75,317 |
| `Control-Release.ps1` | `683668542` | `bb69183f6d2876b867134f82874a1370125d1d10f64703f662fdf43f7f1d4b04` | 71,509 |
| `Control-GpuOwner.ps1` | `683668545` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `683668578` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `683668580` | `c96df5263c3ee04f0efc8a07a6368d7605a6c52e07d88df813d2b13205d1a379` | 1,129 |

- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.7.0-qwen38-3090-beta.3`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-3090-beta.3)
  (release ID `426226384`, published `2026-10-28T03:21:37Z`), CUDA 13.3.73 (`sm_86`), build profile
  `native-v0.7.0-beta.3-rtx3090`, deployment profile `qwen38-3090-native-v0.7.0-beta.3`, public
  configuration `d08d262bfe939ed9aaa6f7053ab8a8304fb7e3fef50dad3cb9329e28fb4ece15` (scratch
  port-only qualified configuration
  `f70269173c3f907e5f0c2a5aabff66de5270d9087a821413971964477e043bfd`, scratch package
  `1e0708a1bf6dfd0a839673dd664aa32bf24d1d834be8c64b4cbb14dbf58738a7`), `ninfer-serve.exe`
  `fedce425c09b3eca249d7ae3b4f8dcfe4a6839a82befa6168f77625ef6ec04c3`, `ninfer.exe`
  `119591957930a34814b27d49cc65f8f5a4922dbc566df977be8b8f27b718a982`, `ninfer_bench.exe`
  `d0ce4034c58f5b8452cfc7e59f2b5b9566b4bb8e8b8cd89b88b0876f924e9882`, installed release ID
  `qwen38-3090-native-v0.7.0-beta.3-2c6f423bd817`
  ([lane receipt](../releases/v0.14.0/qualification/rtx3090.json): 90.64 tok/s C1 decode at 92.96%
  MTP3 acceptance under the 350 W serving cap, 976.98 tok/s prefill, 187.88 s exact 130,048-token
  retrieval, 1,647/1,650-token restart reuse across 35.016 s restart, canonical schema 2 protocol
  at full 11,715.734375 MiB and reduced 9,366.578125 MiB shared Host budgets, `Group64` A8 off,
  first-of-lineage rollback `not_applicable`, 370 W restored on stop; stop a running v0.13.1 lane
  before upgrading because its 300 W lease refuses against the new 350 W cap,
  [#94](https://github.com/alphastorm/omp-ninfer/issues/94)):

| RTX 3090 asset (`v0.7.0-qwen38-3090-beta.3`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx3090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `683673067` | `a7637f6672d235e5abb4e54dbdb0689e43a96385b6200c647196aae66b7f42f3` | 971,496,678 |
| `ninfer-rtx3090-native-v0.7.0-beta.3-source.tar.gz` | `683673048` | `e667eb1fa6c04e8018e6737bfa7c5943b5212c3d26a90f84f2d7ea61a1013c53` | 12,238,089 |
| `ninfer-rtx3090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `683673063` | `d335174050cdbb3d45c3a887bbc8105aa52b1295eeea8f87ecf40586ca0ac3d7` | 34,269 |
| `ninfer-rtx3090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `683673042` | `ebbe9e1dc96309ff67af8f409bb3324431923c53ccc5a100fadd29b414754d5a` | 24,578 |
| `ninfer-rtx3090-native-v0.7.0-beta.3-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `683673062` | `9dd159a0571bd8ddab0e9a27f37de1101362121abb7ddfa963b9ba0a0ae6496d` | 404 |
| `package-build-receipt.json` | `683673065` | `b6950f5b10768a96740b32fd7dedc643e5959f32324ca9d2ebd7ac19d3c239e8` | 4,504 |
| `Install-Release.ps1` | `683673046` | `f9ced520968196afc07b76b5a3264e9ec61d5f2b0d122242f096ee676861cbd9` | 75,317 |
| `Control-Release.ps1` | `683673045` | `bb69183f6d2876b867134f82874a1370125d1d10f64703f662fdf43f7f1d4b04` | 71,509 |
| `Control-GpuOwner.ps1` | `683673044` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `683673094` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `683673106` | `9a79841b7c242346030ebe8e588080c536c9ae8d9a083a6a4ce96e0b06679e8d` | 1,129 |

- **Oh My Pi client (carried unchanged from v0.13.0 and v0.13.1):** unmodified upstream `can1357/oh-my-pi` `v18.12.6`,
  release ID `420053191`, source `45c35e40c46166dc726ccc52f5d27f40f2449f99`, tree
  `8a90a1b48b370649bd3f026d5f609e500626785c` (`omp-darwin-arm64` `cfbb5e38`, 197,245,984 bytes;
  `omp-windows-x64.exe` `73d73c11`, 224,254,976 bytes; `omp-linux-x64` `85d9daf3`, 256,702,432
  bytes in [`client-components.json`](../releases/v0.14.0/qualification/client-components.json)).

Both full councils (`CR-20261028T031911Z-2c6f423b` on the common-engine fork and
`CR-20261028T043650Z-c81a8e7e` on product tooling) closed without remediation in
[`review/runtime-ledger.json`](../releases/v0.14.0/review/runtime-ledger.json) (deferred items in
[#88](https://github.com/alphastorm/omp-ninfer/issues/88)–[#90](https://github.com/alphastorm/omp-ninfer/issues/90)
and [#94](https://github.com/alphastorm/omp-ninfer/issues/94)–[#100](https://github.com/alphastorm/omp-ninfer/issues/100)).
Fresh authorized-window acceptance passed on frozen candidate
`c81a8e7efb37b8d5c36b16a10a18945cb5aa313d`: all five documented routes / 31 blocks (RTX 5090 host
2/2, macOS 10/10 preview, Windows 5/5 with one explicit pre-publication clone substitution, native
RTX 4090 7/7 blocks and 19/19 route-behavior checks with first-of-lineage rollback
`not_applicable`, native RTX 3090 7/7 blocks and 19/19 route-behavior checks with first-of-lineage
rollback `not_applicable`), three newly downloaded stock 18.12.6 clients (typed tool turn, exact
continuation, fail-closed request, plus macOS/Windows image input against RTX 5090), and both
native public installs (fresh canonical promotion followed by idempotent `already_installed`
public-URL verification for `qwen38-4090-native-v0.7.0-beta.3-2c6f423bd817` and
`qwen38-3090-native-v0.7.0-beta.3-2c6f423bd817`). After the initial RTX 5090 attempt failed closed
when a same-Mac unit-suite run bound `127.0.0.1:18089` and restored the incumbent
([#97](https://github.com/alphastorm/omp-ninfer/issues/97),
[#99](https://github.com/alphastorm/omp-ninfer/issues/99)), the corrected RTX 5090 acceptance-window
production hold completed in 421.229 s within the `2026-10-28T04:56:16Z`–`05:04:01Z` window and the native windows completed in
392.504 s (RTX 4090) and 393.945 s (RTX 3090), with independent restoration of the RTX 5090
incumbent and both promoted canonical native baselines at 450 W / 370 W (preserving beta.2 roots
separately without reactivating them).
[Documented routes](../releases/v0.14.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.14.0/acceptance/composed-external-installation.json) ·
[Restoration](measurements/2026-10-28-v0140-acceptance-restoration.json) ·
[Qualification](../releases/v0.14.0/qualification.json).

### v0.13.1 public release — rebased native Windows lanes with carried RTX 5090 runtime and stock OMP 18.12.6

Published 2026-10-26 (`2026-10-26T10:10:04Z`, GitHub release ID `424093029`, annotated tag
`v0.13.1` → `c739c6ed60e8a4a1005cf4931e85112f71ca2e51`); superseded as GitHub `Latest` by `v0.14.0`.

The [release notes](../releases/v0.13.1/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.13.1/manifest.json) rebase both native Windows lanes onto upstream
`Neroued/ninfer` master `64d10fbf9f8e6bfc79ab0570b94674c5b9997929` at frozen source
`7a25cd72f490183e4113f1e84e68e36d653ddd28` and move both native lanes to the shared published model
container version 3 `81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da`
(20,437,521,664 bytes, revision `1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to
`qwen3_8_27b-v3.ninfer`), while carrying the v0.13.0 RTX 5090 container runtime and unmodified
upstream OMP **18.12.6** client unchanged
([native publication receipt](../releases/v0.13.1/qualification/native-publication.json)):

- **RTX 4090 native Windows (`rtx4090-windows-native`):** component prerelease
  [`v0.7.0-qwen38-4090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-4090-beta.2)
  (release ID `423932557`, published `2026-10-26T06:55:05Z`), CUDA 13.3 (`sm_89`), build profile
  `native-v0.7.0-beta.2-rtx4090`, deployment profile `qwen38-4090-native-v0.7.0-beta.2`, public
  configuration `b21cdaf8b5edeed4e7d498edf5dbfae77a993145f1d511a8e1aa1b7bdab42950` (scratch
  port-only qualified configuration
  `fea33d47a37ee3583be5623835a1b7ab1935ef44fa6edc36376f9dcddfdd17d8`), `ninfer-serve.exe`
  `cfc3e06649f5e539397963556f7e5459592d0d5ee7ae330a622cd5f43c356251`, `ninfer.exe`
  `d1d4e6a36f399a7bac3f72d7db8876dba2a8a1fba653887fbfb2fcf92c330ad2`, `ninfer-bench.exe`
  `d2dfa355db29ce09966061cca789975313d3d169340b7b49d61fbea39ce8ef84`, inner checksums
  `7bcf23fc64e896aa59e7b84febbb0de303c5a537b1698812c712d73e819b5a40`, installed release ID
  `qwen38-4090-native-v0.7.0-beta.2-7a25cd72f490`
  ([lane receipt](../releases/v0.13.1/qualification/rtx4090.json): 150.94 tok/s C1 decode at
  87.59% MTP3 acceptance, 2,190.89 tok/s prefill, 85.71 s exact 130,048-token retrieval,
  1,647/1,650-token restart reuse across 36.063 s restart, canonical schema 2 protocol at full
  14,787.734375 MiB and reduced 12,438.578125 MiB shared Host budgets, first-of-lineage rollback
  `not_applicable`):

| RTX 4090 asset (`v0.7.0-qwen38-4090-beta.2`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx4090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx4090.tar.gz` | `677288340` | `ffaa410aa1cad9055509ea1c5d1fcc0c097b94170e41a28bab40585e83666b68` | 950,981,452 |
| `ninfer-rtx4090-native-v0.7.0-beta.2-source.tar.gz` | `677288318` | `73669320ba91274c035173a4ead4a707be56bb6bd9cf8dd56099c9a538b293cc` | 12,186,023 |
| `ninfer-rtx4090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx4090.spdx.json` | `677288339` | `d6314fc1998e8182d942b51935690dd9aadc5c6fa3fb402f3f040182b472cd6c` | 32,737 |
| `ninfer-rtx4090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx4090.cdx.json` | `677288319` | `c5d9141e3be5d2c9408e5a67dc8c0b3ebdf82cfb68174c54ea737fa35d83b556` | 24,133 |
| `ninfer-rtx4090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx4090.SHA256SUMS` | `677288337` | `3f93dc019d60ddae825b3213959174a6f8b59948f5a269d02ad148cf03cb3044` | 404 |
| `package-build-receipt.json` | `677288348` | `734e9f4d109b70eb6cb21a128a4f052ae1f08d8d4fc9bb3e516547cdb471356c` | 4,504 |
| `Install-Release.ps1` | `677288316` | `91c8f535a60dfcc46db42e0e84aec974cb1d52677dd5c13cb97b8dc984f3d5c2` | 74,767 |
| `Control-Release.ps1` | `677288317` | `6d7ab386c4dcc383d60907cdc3636d67683b3a92c3e4991aac7ede05ff93bb0a` | 71,089 |
| `Control-GpuOwner.ps1` | `677288320` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `677288360` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `677288359` | `c514dd96b0b8422c8769cc64df16f208e8d42eb6a2613fbd35eb1436e5a4f71f` | 1,129 |

- **RTX 3090 native Windows (`rtx3090-windows-native`):** component prerelease
  [`v0.7.0-qwen38-3090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.7.0-qwen38-3090-beta.2)
  (release ID `423934131`, published `2026-10-26T06:57:24Z`), CUDA 13.3 (`sm_86`), build profile
  `native-v0.7.0-beta.2-rtx3090`, deployment profile `qwen38-3090-native-v0.7.0-beta.2`, public
  configuration `b49aad9915dd333f14cc7a3f0bb269aec124b38112e8ea984af3f569fe2dac75` (scratch
  port-only qualified configuration
  `19c06eac9bba03f9535ba1cadff17e31961a37657d967f4119e1f03382d60e26`), `ninfer-serve.exe`
  `cdd24c5efcbdb414770e819598c3619f53970faa3e3fe1c7ad7e42b362c9b790`, `ninfer.exe`
  `de73561b1167246136b7d10c26b78c2666659d89eb9fe75dbe312e13d7a4d766`, `ninfer-bench.exe`
  `5c1249159ba444a2cf2d16360d5aec98c6614e88ecfe4dd9ebde45bfb9fc74a4`, inner checksums
  `4adeed84ddae6eab7034706b4dfd02d233623dbd43f4fbf9c79b3f20dc80b327`, installed release ID
  `qwen38-3090-native-v0.7.0-beta.2-7a25cd72f490`
  ([lane receipt](../releases/v0.13.1/qualification/rtx3090.json): 84.06 tok/s C1 decode at 92.96%
  MTP3 acceptance under the 300 W serving cap, 921.63 tok/s prefill, 208.78 s exact 130,048-token
  retrieval, 1,647/1,650-token restart reuse across 37.203 s restart, canonical schema 2 protocol
  at full 11,715.734375 MiB and reduced 9,366.578125 MiB shared Host budgets, first-of-lineage rollback
  `not_applicable`, 370 W restored on stop):

| RTX 3090 asset (`v0.7.0-qwen38-3090-beta.2`) | Asset ID | SHA-256 | Bytes |
| --- | ---: | --- | ---: |
| `ninfer-rtx3090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx3090.tar.gz` | `677293451` | `626ba6ff5c871744211aeeb4bb18f16b307402c6426e6e2643227516fd0eeb7d` | 967,836,157 |
| `ninfer-rtx3090-native-v0.7.0-beta.2-source.tar.gz` | `677293428` | `1d0e5fc7d1203e6c921b351709fe913c0c3869a91accd76e821f39638d3915a5` | 12,185,980 |
| `ninfer-rtx3090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx3090.spdx.json` | `677293440` | `4021054dd83d49b372112f129f0f7f36124221fb5620c057c574095966ed18cb` | 32,737 |
| `ninfer-rtx3090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx3090.cdx.json` | `677293424` | `fc28d50ef76f4c019c3a44088f34ca115b110a9065f301fab84f2010667e9f5b` | 24,133 |
| `ninfer-rtx3090-native-v0.7.0-beta.2-windows-x86_64-cuda13.3-rtx3090.SHA256SUMS` | `677293442` | `8ec539b10d38f3639e18915ffc2df93f49da4d1866edb2b5a36930c6828abca2` | 404 |
| `package-build-receipt.json` | `677293458` | `cd69ed6f8be7d178a0a2e5f7d8d72e0b5281cdc9ae5ff6c276c42a07e2e229eb` | 4,504 |
| `Install-Release.ps1` | `677293427` | `91c8f535a60dfcc46db42e0e84aec974cb1d52677dd5c13cb97b8dc984f3d5c2` | 74,767 |
| `Control-Release.ps1` | `677293430` | `6d7ab386c4dcc383d60907cdc3636d67683b3a92c3e4991aac7ede05ff93bb0a` | 71,089 |
| `Control-GpuOwner.ps1` | `677293423` | `432f06a8e97743e46b1b7d9285e68d4bc361a93d5f25badeaa7c713f147f3334` | 17,391 |
| `Protect-StateRoot.ps1` | `677293471` | `d7b658187c20b5227374f96fedf7e9f85f35e03b50d5302c400e0b24b7114b36` | 15,203 |
| `SHA256SUMS` | `677293469` | `55bb8f69079879bb6e572fbe96ce5077ff74f4c3e1f1b6e8902b7f1f462e99d5` | 1,129 |

- **RTX 5090 container (carried unchanged from v0.13.0):** `v0.7.0-qwen38-5090-beta.2`, source
  `6d4d0a05aded2a1b353b8998e7b08b0f2fb34bff` on upstream master `64d10fbf`, binary archive
  `52dd3be726a1ea05f81e142a11e75ac984359ecafdf42aeeb8c192356214b43d` (547,088,535 bytes), source
  archive `d6bde7844abc6db5c9c9cd857b25a104049339fd5801bd40b1b245bd11e85631` (12,229,537 bytes,
  tag `v0.7.0-qwen38-5090-source.2`), server
  `9790a00467c4351929ab9a3e68347ab0436357a956f845efc5b4475f75718c55`, SPDX SBOM
  `0d360628359f4b554cec0393c5c088265e3454d271fc633bbf2af044c9d69670`, image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:5d10a998a42ba927dd8bbe54d928128e0d97ec7bd55d8dec2846d8681f79a4cd`
  on runtime base
  `ghcr.io/alphastorm/ninfer@sha256:d4377ed01a5be949a90d3b403a3be2c5867a083cb1669379f60b25969ab7f22e`,
  profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`
  ([lane receipt](../releases/v0.13.1/qualification/rtx5090.json)).
- **Oh My Pi client (carried unchanged from v0.13.0):** unmodified upstream `v18.12.6`, release ID
  `420053191`, source `45c35e40c46166dc726ccc52f5d27f40f2449f99`, tree
  `8a90a1b48b370649bd3f026d5f609e500626785c` (`omp-darwin-arm64` `cfbb5e38`, 197,245,984 bytes;
  `omp-windows-x64.exe` `73d73c11`, 224,254,976 bytes; `omp-linux-x64` `85d9daf3`, 256,702,432
  bytes in [`client-components.json`](../releases/v0.13.1/qualification/client-components.json)).

Both full councils (`CR-20261026T071003Z-7a25cd72` on the native runtime and
`CR-20261026T082448Z-92dfb132` on product tooling) closed without remediation in
[`review/runtime-ledger.json`](../releases/v0.13.1/review/runtime-ledger.json) (deferred items in
[#88](https://github.com/alphastorm/omp-ninfer/issues/88),
[#89](https://github.com/alphastorm/omp-ninfer/issues/89), and
[#90](https://github.com/alphastorm/omp-ninfer/issues/90)). Fresh authorized-window acceptance
passed on frozen candidate `92dfb13285994f1527711cf464847f07e44613dd`: all five documented routes /
31 blocks (RTX 5090 host 2/2, macOS 10/10 preview, Windows 5/5, native RTX 4090 7/7 blocks and
19/19 route-behavior checks with first-of-lineage rollback `not_applicable`, native RTX 3090 7/7
blocks and 19/19 route-behavior checks with first-of-lineage rollback `not_applicable`), three newly
downloaded stock 18.12.6 clients (typed tool turn, exact continuation, fail-closed request, plus
macOS/Windows image input against RTX 5090), and both native public installs (fresh canonical
promotion followed by idempotent `already_installed` public-URL verification). The RTX 5090
acceptance-window hold completed in 429.388 s and the native windows completed in 370.64 s (RTX
4090) and 398.01 s (RTX 3090), with independent restoration of the RTX 5090 incumbent and both
promoted canonical native baselines (preserving old lineage roots separately without reactivating
them).
[Documented routes](../releases/v0.13.1/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.13.1/acceptance/composed-external-installation.json) ·
[Restoration](measurements/2026-10-26-v0131-acceptance-restoration.json) ·
[Qualification](../releases/v0.13.1/qualification.json).

### v0.13.0 public release — rebased RTX 5090 runtime and stock OMP 18.12.6 with carried native lanes

Published 2026-10-25; superseded as GitHub `Latest` by `v0.13.1`.

The [release notes](../releases/v0.13.0/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.13.0/manifest.json) bind unmodified upstream OMP **18.12.6** (upstream
release `v18.12.6`, release ID `420053191`, source commit
`45c35e40c46166dc726ccc52f5d27f40f2449f99`, source tree
`8a90a1b48b370649bd3f026d5f609e500626785c`;
[client descriptor](../releases/v0.13.0/qualification/client-components.json)) in place of 18.12.1:

| Platform | Asset | SHA-256 | Bytes |
| --- | --- | --- | ---: |
| macOS arm64 | `omp-darwin-arm64` | `cfbb5e38cd8f8a3be55e710700be587d287deaacdc58c9b0a661c5086bccfe58` | 197,245,984 |
| Windows x64 | `omp-windows-x64.exe` | `73d73c11dc8821cf939441a964992aefc9c5b0d5a4418e9e8985a46439b60eef` | 224,254,976 |
| Linux x64 | `omp-linux-x64` | `85d9daf3a05fc76e8cd425ae1904eb576af8d21cc85fcf4690742626e07ccfa4` | 256,702,432 |

Per-model `compat.statefulResponses: true`, custom-host auto image detail, fail-closed
configuration, concurrency, and compaction settings are retained; `PI_OPENAI_STATEFUL` must be
absent. The [client upgrade review](measurements/2026-10-25-omp-18126-client-upgrade-review.json)
records the three asset checksums, Responses wire invariants, image-aware snapcompact gate, and
print-mode slash dispatch.

Runtime, model, and profile bindings in `v0.13.0`:

- **RTX 5090 container:** `v0.7.0-qwen38-5090-beta.2`, source
  `6d4d0a05aded2a1b353b8998e7b08b0f2fb34bff` on upstream master
  `64d10fbf9f8e6bfc79ab0570b94674c5b9997929`, binary archive
  `52dd3be726a1ea05f81e142a11e75ac984359ecafdf42aeeb8c192356214b43d` (547,088,535 bytes), source
  archive `d6bde7844abc6db5c9c9cd857b25a104049339fd5801bd40b1b245bd11e85631` (12,229,537 bytes,
  source tag `v0.7.0-qwen38-5090-source.2`), server
  `9790a00467c4351929ab9a3e68347ab0436357a956f845efc5b4475f75718c55`, SPDX SBOM
  `0d360628359f4b554cec0393c5c088265e3454d271fc633bbf2af044c9d69670`, image
  `ghcr.io/alphastorm/ninfer-runtime@sha256:5d10a998a42ba927dd8bbe54d928128e0d97ec7bd55d8dec2846d8681f79a4cd`
  on runtime base
  `ghcr.io/alphastorm/ninfer@sha256:d4377ed01a5be949a90d3b403a3be2c5867a083cb1669379f60b25969ab7f22e`,
  published model container version 3
  `81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da` (20,437,521,664 bytes,
  revision `1cbd84e7221e51186bd7f093a149912d2489625b`, downloaded to `qwen3_8_27b-v3.ninfer`),
  profile `qwen38-5090-v0.13.0`, configuration
  `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47` (DFlash2 draft window 7, BF16
  KV with 146,368 automatic tokens, two requests in flight plus two extra device-state slots,
  shared 21,881,405,440-byte Host context budget, schema 3 checkpoint directory `checkpoints-v013`
  at `/checkpoints-v013`, mandatory `--session-checkpoint-require-origin-auth`, non-blocking
  checkpoint export, JSON-schema structured output, 128-character tool names;
  [lane receipt](../releases/v0.13.0/qualification/rtx5090.json): 130,048-token cold exact retrieval
  in 56.994 s / 2,281.8 tok/s wall, 2,048-token decode at 179.86 tok/s server / 176.27 tok/s wall,
  0.244 DFlash2 acceptance, 2.71 tokens/round, protocol across restart; separate EXP-097 provider
  comparison at `c2dbcbae` / model `facba3bd` measured 101.09% median decode vs v0.12.2 in
  [`2026-10-25-exp097-role-corpus.json`](measurements/2026-10-25-exp097-role-corpus.json)).
- **RTX 4090 native Windows (carried unchanged from v0.12.2):** `v0.6.11-qwen38-4090-beta.1`,
  package `526870444c71add22c3dff8beb0c767aab2cbbb98870ec060398e6b7243de3a2`, server `76f35b74`,
  source `cad1976764fded5fbe96930c36bed0570b3d3de7`, model
  `eec39564993d6e9c7d5e383382a760f093465c9d163ec9a1bd6b80199514bf3e` (18,210,531,328 bytes;
  rollback `not_applicable` on the two-GPU host;
  [lane receipt](../releases/v0.13.0/qualification/rtx4090.json)).
- **RTX 3090 native Windows (carried unchanged from v0.12.2):** `v0.6.3-qwen38-3090-beta.1`,
  package `74120de0e6b1037e3c994e21b299f5cf4b98d9a3afa4e137d1c2ce8b57bfc297`, server `bca236e5`,
  shared source `cad19767` and native model `eec39564` (retaining qualified two-direction rollback
  against `v0.6.2`; [lane receipt](../releases/v0.13.0/qualification/rtx3090.json)).

Fresh authorized-window acceptance passed on frozen candidate
`b1a54dc9fcf000c7eac09890d0503997988f9dd1`: all five documented routes / 31 blocks (RTX 5090 host
2/2, macOS 10/10 preview, Windows 5/5, native RTX 4090 7/7 blocks and 19/19 route-behavior checks
with rollback `not_applicable`, native RTX 3090 7/7 blocks and 18/18 route-behavior checks retaining
v0.6.2 rollback), three newly downloaded stock 18.12.6 clients (typed tool turn, exact continuation,
fail-closed request, plus macOS/Windows image input against RTX 5090), and both native public
installs. The RTX 5090 acceptance-window hold completed in 403.372 s, and independent restoration
verified the incumbent
image/mounts/health/restart policy and checkout/key plus native canonical
state/ACLs/tasks/holds/client files/power, mutable directory presence, and documented staging;
production was not upgraded during the acceptance window. Rebased native runtimes on `64d10fbf`
shipped in `v0.13.1`.
[Documented routes](../releases/v0.13.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.13.0/acceptance/composed-external-installation.json) ·
[Restoration](measurements/2026-10-25-v0130-acceptance-restoration.json) ·
[Qualification](../releases/v0.13.0/qualification.json).

### v0.12.2 public release — stock OMP 18.12.1 with unchanged GPU lanes

Published 2026-10-18; superseded as GitHub `Latest` by `v0.13.0`.

The [release notes](../releases/v0.12.2/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.12.2/manifest.json) bind unmodified upstream OMP **18.12.1** (upstream
release `v18.12.1`, release ID `416123868`, source commit
`291e055836c210f314af3f73f53244e8e9d09de8`, source tree
`c9d897cc3f06d7cd80f7cacb5144c208efa70f62`; [client descriptor](../releases/v0.12.2/qualification/client-components.json))
in place of 18.10.1:

| Platform | Asset | SHA-256 | Bytes |
| --- | --- | --- | ---: |
| macOS arm64 | `omp-darwin-arm64` | `fa41b27d434380e99b713e4f9ced0f73eb1fc0c409fdf23a57c119971d24bac5` | 195,462,176 |
| Windows x64 | `omp-windows-x64.exe` | `1ba0274b48e6d6d095727faf36ec55114f5a6ac05bde5b8714d1565b2b7477bb` | 222,742,016 |
| Linux x64 | `omp-linux-x64` | `16181401e616d7d895bae31fa97476f1513d4080807d60d3a1a04006191a1bb3` | 254,670,816 |

Per-model `compat.statefulResponses: true`, custom-host auto image detail, fail-closed
configuration, concurrency, and compaction settings are retained; `PI_OPENAI_STATEFUL` must be
absent. 18.12.1 stops the native Windows client from resolving a drive-relative operand such as
`C:` against its start directory ([#15511](https://github.com/can1357/oh-my-pi/issues/15511)) and
from exiting `omp -p` with success after a failed run
([#15732](https://github.com/can1357/oh-my-pi/pull/15732),
[#15897](https://github.com/can1357/oh-my-pi/pull/15897)).

All runtime component bytes, models, serving limits, and profiles carry unchanged from v0.12.1:

- **RTX 5090 container:** `v0.6.16-qwen38-5090-beta.1`, source `1302d639`, image `6a02feba`, server
  `548fe239`, model `0634abb0` (20,437,336,576 bytes), profile `qwen38-5090-v0.11.0`, configuration
  `91a35670` (DFlash2 draft window 7, BF16 KV, two requests in flight;
  [lane receipt](../releases/v0.12.2/qualification/rtx5090.json)).
- **RTX 4090 native Windows:** `v0.6.11-qwen38-4090-beta.1`, package
  `526870444c71add22c3dff8beb0c767aab2cbbb98870ec060398e6b7243de3a2`, server `76f35b74`, source
  `cad1976764fded5fbe96930c36bed0570b3d3de7`, model
  `eec39564993d6e9c7d5e383382a760f093465c9d163ec9a1bd6b80199514bf3e` (18,210,531,328 bytes;
  rollback `not_applicable` on the two-GPU host;
  [lane receipt](../releases/v0.12.2/qualification/rtx4090.json)).
- **RTX 3090 native Windows:** `v0.6.3-qwen38-3090-beta.1`, package
  `74120de0e6b1037e3c994e21b299f5cf4b98d9a3afa4e137d1c2ce8b57bfc297`, server `bca236e5`, shared
  source `cad19767` and native model `eec39564` (retaining qualified two-direction rollback against
  `v0.6.2`; [lane receipt](../releases/v0.12.2/qualification/rtx3090.json)).

The [client upgrade review](measurements/2026-10-18-omp-18121-client-upgrade-review.json) records
fix inclusion against both tags, all three asset identities, an isolated Darwin CLI preflight, and
a loopback comparison with 18.10.1. Fresh authorized-window acceptance passed on frozen candidate
`d7ed4a65095458075ee6b5ea7804ec76474b29da`: all five documented routes / 31 unchanged blocks (RTX
5090 host 2/2, macOS 10/10 preview, Windows 5/5, native RTX 4090 7/7 with rollback
`not_applicable`, native RTX 3090 7/7 retaining v0.6.2 rollback), three newly downloaded stock
18.12.1 clients (typed tool turn, exact continuation, fail-closed request), and both native public
installs. The RTX 5090 window completed in 411.717 s, and independent restoration verified the
incumbent image/mounts/health/restart policy and checkout/key plus native canonical
state/ACLs/tasks/holds/client files/power, mutable directory presence, and documented staging;
production was not upgraded.
[Documented routes](../releases/v0.12.2/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.12.2/acceptance/composed-external-installation.json) ·
[macOS CLI preflight](../releases/v0.12.2/qualification/client-preflight-darwin-arm64-18.12.1.json) ·
[Qualification](../releases/v0.12.2/qualification.json).

### v0.12.1 public release — stock OMP 18.10.1 with unchanged GPU lanes

Published 2026-10-12; superseded as GitHub `Latest` by `v0.12.2`.

The [release notes](../releases/v0.12.1/NINFER_RELEASE_NOTES.md) and
[manifest](../releases/v0.12.1/manifest.json) bind unmodified upstream OMP **18.10.1** (upstream
release `v18.10.1`, release ID `410230586`, source commit
`5d0aaffaf1f987503ce129a642fb6e30339615af`, source tree
`93ac9a4a82e57ca56fa31f393747e5a4117f9ceb`; [client descriptor](../releases/v0.12.1/qualification/client-components.json))
in place of 18.8.7:

| Platform | Asset | SHA-256 | Bytes |
| --- | --- | --- | ---: |
| macOS arm64 | `omp-darwin-arm64` | `74d920b72e7af01dbe258b41bb0684da7e747af63628eee41e98b5e74e2f21ac` | 216,762,400 |
| Windows x64 | `omp-windows-x64.exe` | `2ab55ace7787cd9471282859b4eabfd5d0960868a3c6165cbc1b518a02d3a2fb` | 243,885,056 |
| Linux x64 | `omp-linux-x64` | `9798d22d518b23342b4cadf57672b276ef09e756c1832adc6571b04b26ad4f1b` | 275,634,144 |

Per-model `compat.statefulResponses: true`, custom-host auto image detail, fail-closed
configuration, concurrency, and compaction settings are retained; `PI_OPENAI_STATEFUL` must be
absent.

All runtime component bytes, models, serving limits, and profiles carry unchanged from v0.12.0:

- **RTX 5090 container:** `v0.6.16-qwen38-5090-beta.1`, source `1302d639`, image `6a02feba`, server
  `548fe239`, model `0634abb0` (20,437,336,576 bytes), profile `qwen38-5090-v0.11.0`, configuration
  `91a35670` (DFlash2 draft window 7, BF16 KV, two requests in flight;
  [lane receipt](../releases/v0.12.1/qualification/rtx5090.json)).
- **RTX 4090 native Windows:** `v0.6.11-qwen38-4090-beta.1`, package
  `526870444c71add22c3dff8beb0c767aab2cbbb98870ec060398e6b7243de3a2`, server `76f35b74`, source
  `cad1976764fded5fbe96930c36bed0570b3d3de7`, model
  `eec39564993d6e9c7d5e383382a760f093465c9d163ec9a1bd6b80199514bf3e` (18,210,531,328 bytes;
  rollback `not_applicable` on the two-GPU host;
  [lane receipt](../releases/v0.12.1/qualification/rtx4090.json)).
- **RTX 3090 native Windows:** `v0.6.3-qwen38-3090-beta.1`, package
  `74120de0e6b1037e3c994e21b299f5cf4b98d9a3afa4e137d1c2ce8b57bfc297`, server `bca236e5`, shared
  source `cad19767` and native model `eec39564` (retaining qualified two-direction rollback against
  `v0.6.2`; [lane receipt](../releases/v0.12.1/qualification/rtx3090.json)).

The [host-free applicability report](measurements/2026-10-12-omp-18101-responses-compatibility-review.json)
checked both released NInfer emitter source pins and loopback reproductions with stock 18.8.7 and
18.10.0; neither the 18.9.0 lossy-summary nor empty-terminal-input trigger occurs. Fresh
authorized-window acceptance passed on frozen candidate `780b0639c3b80c88e4a785afd755db0c28789871`:
all five documented routes / 31 unchanged blocks (RTX 5090 host 2/2, macOS 10/10 preview, Windows
5/5, native RTX 4090 7/7 with rollback `not_applicable`, native RTX 3090 7/7 retaining v0.6.2
rollback), three newly downloaded stock 18.10.1 clients (typed tool turn, exact continuation,
fail-closed request), and both native public installs. The RTX 5090 window completed in 387.855 s,
and independent restoration verified the incumbent image/mounts/health/restart policy and
checkout/key plus native canonical state/ACLs/tasks/holds/client files/power, mutable directory
presence, and documented staging; production was not upgraded.
[Documented routes](../releases/v0.12.1/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.12.1/acceptance/composed-external-installation.json) ·
[macOS CLI preflight](../releases/v0.12.1/qualification/client-preflight-darwin-arm64-18.10.1.json) ·
[Qualification](../releases/v0.12.1/qualification.json).

### v0.12.0 public release — native RTX 3090 and RTX 4090 on one two-GPU host

Published 2026-10-11; superseded as GitHub `Latest` by `v0.12.1`.

The [release notes](../releases/v0.12.0/NINFER_RELEASE_NOTES.md) describe an owner-operated,
exact-profile 0.x release: UUID-bound native RTX 3090 and RTX 4090 lanes return on one
Windows host with both GPUs installed. Only one native lane runs at a time on port 18082.
The RTX 5090 runtime, model/profile and stock OMP 18.8.7 client are unchanged from v0.11.0.
The separate native model is restored byte-for-byte from v0.10.0; it was omitted when
v0.11.0 deferred both native lanes.

The [RTX 4090 receipt](../releases/v0.12.0/qualification/rtx4090.json) has no supported
rollback target on this topology: `not_applicable`, zero directions, `first release of
the lineage`. v0.6.10 and earlier packages are unsupported there. Its accepted route
uses `--first-release`, preserves the protected lineage/task and restores its measured
baseline without a fake predecessor. The [RTX 3090 receipt](../releases/v0.12.0/qualification/rtx3090.json)
retains its actual two-direction qualification. Both hardware qualifications used
OMP 18.0.9; product acceptance separately exercised stock OMP 18.8.7.
All five documented routes (31 blocks), both native public installs and three unchanged
stock OMP 18.8.7 clients passed fresh on frozen candidate
`7713ceb956eee79f4c3e232ca020d385baff89be`; see [documented routes](../releases/v0.12.0/acceptance/documented-routes.json)
and [composed acceptance](../releases/v0.12.0/acceptance/composed-external-installation.json).
Platform, acceptance and manifest pins bind commits holding each stage's final inputs.
The native roots/tasks/holds/power and RTX 5090 incumbent baseline were restored;
this frozen driver does not claim restoration of originally absent mutable directories.
That correction was a separate successor and was required to wait for this release's publication.
The host-free cut itself performed no host operation; later acceptance was separately
authorized. Publication did not upgrade production. Future product cuts remain owner-only;
these notes do not authorize another publication.

### v0.11.0 public release — RTX 5090 only

The [release notes](../releases/v0.11.0/NINFER_RELEASE_NOTES.md) select runtime source
`1302d63929e400a05e1c9cdb0fc8003a70269825` by the founder's 2026-10-10 decision:
EXP-092/094 without `3a2fadbd`. Full sm_120a ctest is 111 pass/7 skip/0 fail and
[all 15 local lane criteria](../releases/v0.11.0/qualification/option-c-lane.json) pass.
The superseded `a59c13d0` alternative, its red NVFP4 oracle and invalid attempts
remain evidence, not hidden exceptions. The client is unmodified upstream OMP 18.8.7.
The [published runtime receipt](../releases/v0.11.0/qualification/runtime-publication.json)
binds the real OCI image `6a02feba` and exact server `548fe239`. Anonymous image
pull/identity verification is recorded separately from local build qualification.

All three retained RTX 5090 routes, 17 documented steps and three stock clients passed
on `5861712f561ff0b3100dd4350e02d777a3f5007e`, with 385.948 s measured downtime and
independent restoration. Composition and immutable pins bind that existing proof;
metadata/prose commits do not advance the subject or alter the executed blocks.
Product publication remains founder-only; production was not upgraded.

Both native lanes are deferred. Owners use the complete immutable v0.10.0 guide,
OMP 18.4.10 and its manifest/fragments; the co-installed RTX 3090/RTX 4090 host is
unsupported by unmodified single-visible-GPU packages. Both lanes require multi-GPU
support and fresh acceptance in a later release, without an environment shim.
The notes link the detailed selection, publication, staging and acceptance records.
Product publication uses [`publish-product-release.sh`](../scripts/hosts/publish-product-release.sh);
its `--publish` mode remains founder-only.

In the 2026-10-10 client transition (upstream OMP PRs
[#13686](https://github.com/can1357/oh-my-pi/pull/13686),
[#13687](https://github.com/can1357/oh-my-pi/pull/13687), and
[#13689](https://github.com/can1357/oh-my-pi/pull/13689)), per-model `compat.statefulResponses: true`
replaced `PI_OPENAI_STATEFUL=1`, custom Responses hosts defaulted to auto image detail (removing the
`supportsImageDetailOriginal` override), and unavailable saved models began failing closed upstream.
Bounded 2026-10-10 OMP 18.8.7 local rehearsals on `c007286eee280d0a98ff912dc04ebe2e7dd9eb77` against
v0.10.0 image `fff4ee38…` remain separate from route acceptance:
[macOS arm64 rehearsal](measurements/2026-10-10-omp-1887-darwin-arm64-local-rehearsal.json) ·
[Windows x64 rehearsal](measurements/2026-10-10-omp-1887-windows-x64-local-rehearsal.json) ·
[Linux x64 WSL2 rehearsal](measurements/2026-10-10-omp-1887-linux-x64-wsl2-local-rehearsal.json) ·
[client release review](measurements/2026-10-10-omp-1887-client-release-review.json).

### v0.10.0 public release — DFlash2 on the RTX 5090

The 2026-10-02 release changes the RTX 5090 runtime, model and profile and moves every client
platform to unmodified upstream OMP **18.4.10**. RTX 4090 and RTX 3090 keep their runtime
packages, native model and serving profiles; their client and product pins change.

| Lane | Component tag | Bytes | Server | Source | Profile / configuration |
| --- | --- | --- | --- | --- | --- |
| RTX 5090 | `v0.6.15-qwen38-5090-beta.1` | image `sha256:fff4ee38…` | `7a8908e8` | `eaf221ac` | `qwen38-5090-v0.10.0` / `8b2f4959`; two requests in flight |
| RTX 4090 (runtime unchanged) | `v0.6.10-qwen38-4090-beta.1` | package `a0ea4c81` (574,717,115 bytes) | `e0498fad` | `cba7eb93` | `qwen38-4090-native-v0.6.10-beta.1` / `7a69481f`; one request |
| RTX 3090 (runtime unchanged) | `v0.6.2-qwen38-3090-beta.1` | package `da1d62f2` (595,676,373 bytes) | `11b3f93c` | `f08309da` | `qwen38-3090-native-v0.6.2-beta.1` / `0f700667`; one request |

RTX 5090 uses DFlash2 K=7, BF16 KV, **131,520 KV tokens**, a **131,072-token context ceiling**
and **two device state slots**. Both prompts plus output reservations must fit; the pending
timeout is 180 s. Model `0634abb0` is 20,437,336,576 bytes at revision
`dc370fb6295ae8b786e1af4f90d7142a16255c35`; the native lanes retain model `eec39564`.
The RTX 5090 runtime fingerprint and model change, so predecessor checkpoint reuse is not
claimed. Use the new manifest and quickstart together, not a generic `omp update`.

The [RTX 5090 profile receipt](../releases/v0.10.0/qualification/rtx5090.json) records exact
**130,048-token retrieval in 58.738 s** and **161.39 decode tok/s** (159.92 completion tok/s
wall-clock for 2,048 output tokens). The fourth candidate restored both 62,404-token sessions
in all three restart repeats. Criterion 14 passed under the founder-approved
[proof amendment #74](https://github.com/alphastorm/omp-ninfer/pull/74) and a fresh rerun;
the two failed original limit-2 runs remain failures, preserved in the lane record. The profile
window used a package-local build and stock OMP 18.4.0; fresh published-image/OMP 18.4.10
acceptance is distinct evidence, not a relabeling of that window.

All **five documented routes, 31 steps** passed on candidate
`ca9298222ed09f84e3c0e15ff6ef75218d942fb0` with unmodified upstream OMP **18.4.10**, published
RTX 5090 image `fff4ee38`, RTX 4090 package `a0ea4c81` and RTX 3090 package `da1d62f2`.
The receipts record the pre-cut substitution of that commit for the not-yet-created tag and
an installable check for the ready check; the executable blocks are otherwise bound by hash.

| Route | Steps | Sum of step elapsed seconds | Recorded environment | Receipt |
| --- | ---: | ---: | --- | --- |
| RTX 5090 container host | 2 | 54.869 | Ubuntu 24.04.4 LTS under Windows Docker Desktop/WSL2 | [run](measurements/2026-10-02-v0100-rtx5090-container-host-run.json) |
| RTX 5090 macOS client | 10 | 108.626 | macOS 27.0.1 arm64 | [run](measurements/2026-10-02-v0100-rtx5090-macos-client-run.json) |
| RTX 5090 Windows client | 5 | 48.258 | Windows 11 Pro | [run](measurements/2026-10-02-v0100-rtx5090-windows-client-run.json) |
| RTX 4090 native Windows | 7 | 418.322 | Windows 11 Pro | [run](measurements/2026-10-02-v0100-rtx4090-native-run.json) |
| RTX 3090 native Windows | 7 | 1,142.220 | Windows 11 Pro | [run](measurements/2026-10-02-v0100-rtx3090-native-run.json) |

These are sums of the recorded step timers, not end-to-end installation durations. Both native
routes performed fresh canonical upgrade installations after preserving the active published
instances; they do not establish an idempotent-reinstall claim.
[Documented routes](../releases/v0.10.0/acceptance/documented-routes.json) ·
[RTX 4090 public install](../releases/v0.10.0/acceptance/rtx4090-public-install.json) ·
[RTX 3090 public install](../releases/v0.10.0/acceptance/rtx3090-public-install.json).

The upstream macOS arm64, Windows x64 and Linux x64 binaries each passed an authenticated typed
tool turn, exact continuation and fail-closed request against the published RTX 5090 image
([composed acceptance](../releases/v0.10.0/acceptance/composed-external-installation.json)). macOS remains preview:
the upstream client has no managed installation or appliance lifecycle. Linux ran under Ubuntu
WSL2, not a separately qualified non-WSL Linux OS. Vision passed on the RTX 5090; native lanes
remain text/tools. All observations are maintainer-operated, not independent external-user
installation or repeat-use outcomes.

The RTX 5090 window passed on its **first attempt**, in the c2 workspace, from the maintainer's
Apple silicon workstation over the tailnet, with production downtime at most **387.499 s
(6.5 min)**. The earlier candidate `20a75bd5` failed both native routes on the native-model
block before any install effect. On the accepted candidate, RTX 4090 passed in **attempt c4**
after two refusals before any install effect: staged-model timestamps changed by the first
candidate's resumed download, then an interactive GPU owner (Desktop Window Manager above
1 GiB, with nobody signed in). RTX 3090 passed in **attempt c5**, with the console signed out,
after refusals for an interactive GPU owner (NVIDIA Overlay on the signed-in console).
All hosts were restored after every attempt; the accepted runs' receipt records the original
RTX 5090 runtime healthy, native state and task definitions unchanged, and no production upgrade
activated ([restoration](measurements/2026-10-02-v0100-acceptance-restoration.json)).

Checkpoint saves remain best effort under traffic, and the multisession control lost warm reuse
on 2/8 continuations/forks. Two requests in flight provide neither preemption nor universal warm
reuse; predecessor performance is not a speed-up baseline for this runtime/model. Native starts
refuse any GPU owner holding at least 1 GiB. RTX 3090 rollback remains proven against its
**unpublished v0.6.0-beta.1** predecessor, whose stop is a termination. Native lanes are
text/tools; vision remains RTX 5090 only. The fleet RTX 3090 scout role and upstream engine
merge remain deferred. Owner-operated exact profiles only; no SLA.

[Release notes](../releases/v0.10.0/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.10.0/manifest.json) · [Qualification](../releases/v0.10.0/qualification.json).

### v0.9.1 historical public release — RTX 3090 on the native Windows runtime

The 2026-10-01 lane release adds **RTX 3090 native Windows** with the unmodified upstream
OMP 18.4.0 client. RTX 5090 and RTX 4090 components, profiles, model and memory floors are
byte-identical to v0.9.0. The three runtime identities are:

| Lane | Component tag | Bytes | Server | Source | Profile / configuration |
| --- | --- | --- | --- | --- | --- |
| RTX 5090 (unchanged) | `v0.6.14-qwen38-5090-beta.1` | image `sha256:4c816b0c…` | `f62a570e` | `e20060b6` | `qwen38-5090-v0.9.0` / `cf1de114`; two requests in flight |
| RTX 4090 (unchanged) | `v0.6.10-qwen38-4090-beta.1` | package `a0ea4c81` (574,717,115 bytes) | `e0498fad` | `cba7eb93` | `qwen38-4090-native-v0.6.10-beta.1` / `7a69481f`; one request |
| RTX 3090 (new) | `v0.6.2-qwen38-3090-beta.1` | package `da1d62f2` (595,676,373 bytes) | `11b3f93c` | `f08309da` | `qwen38-3090-native-v0.6.2-beta.1` / `0f700667`; one request |

RTX 3090 source `f08309da` is the RTX 5090 runtime's `e20060b6` plus one controller fix,
built for sm_86. Its managed scheduled task, protected state root, graceful stop that saves
live sessions, durable checkpoints and rollback follow the RTX 4090 lifecycle. The profile
serves **one request at a time**, with a **30 s** pending timeout, **131,072 tokens of INT8
KV with MTP3**, an **8192 MiB** host-KV pool and **24 host-state slots**. Keep-warm is off;
no host-memory floor is declared because the lane was qualified on one host. While serving,
the GPU-owner controller holds the card at **300 W**, restoring the owner's **370 W** limit
on stop. Both native lanes are text/tools; vision remains an RTX 5090 container capability.

The [RTX 3090 lane receipt](../releases/v0.9.1/qualification/rtx3090.json) records the
qualified package on the physical RTX 3090:

- **130,048-token retrieval was exact in 221.0 s** at the 131,072-token ceiling.
- C1 reached **102.64 tok/s decode** and **93.43% MTP acceptance**, with peak power
  **299.92 W** under the 300 W cap. This trajectory-sensitive fixture has no like-for-like
  predecessor on this lane; no speed-up over the historical v0.7.2 RTX 3090 route is claimed.
- Restart took **104.5 s**, including a managed-stop flush of an unpublished session.
- Rollback passed in both directions against the lane's **unpublished v0.6.0-beta.1** package.
  That predecessor predates the stop-event channel, so its stop is a termination.
- Protected state refused two low-privilege reads; the 15-check agent protocol passed at the
  shipped host pool and with 8 host-state slots, as did the unmodified OMP 18.4.0 typed tool call.

The first qualification window, on `e20060b6`, failed rollback because the shared Windows
controller read `context_cache.host_kv_mib` under PowerShell strict mode from a predecessor
configuration that did not declare it. Source `f08309da` passes `--host-kv-mib` only when
the release's own configuration declares the field. Every published RTX 4090 package declares
it, so the unchanged RTX 4090 lane was never exposed.

From v0.9.0, RTX 5090 and RTX 4090 owners change nothing: the OMP binary, `models.yml`,
`PI_OPENAI_STATEFUL=1` and their launch remain unchanged. RTX 3090 owners follow the
[quickstart](QUICKSTART.md) and merge `ninfer-native-3090: 1` under
`providers.maxInFlightRequests` in `~/.omp/agent/config.yml`, as the shared
[fail-closed config](../examples/manual-tunnel/fail-closed.yml) now does. OMP leaves an
unlisted provider unlimited; excess requests wait at the server and can expire after 30 s.
All three lanes serve the unchanged model artifact `eec39564…`.

All five documented routes passed **31 steps** on candidate `c55185dd`
(`c55185dd39cbdb440620721c2a9d0dc06de010f4`) with unmodified OMP 18.4.0 and the published
components: RTX 5090 container host 2, macOS client 10, Windows client 5, RTX 4090 native
Windows 7 and RTX 3090 native Windows 7; all three hosts were restored. The upstream macOS
arm64 (preview), Windows x64 and Linux x64 binaries each passed a typed tool turn, an exact
continuation and a fail-closed request against image `4c816b0c`. Linux ran under **WSL2**,
not a separately qualified Linux OS. macOS remains preview without a managed installation
or appliance lifecycle.
[Documented routes](../releases/v0.9.1/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.9.1/acceptance/composed-external-installation.json).

Both native lanes installed from their public assets. The RTX 3090 documented route performed
a **fresh canonical upgrade installation** of the published package after preserving the active
qualified instance; all moved originals were restored. This is not an idempotent-reinstall
claim. A separate pre-route public-asset probe downloaded every manifest-bound asset, verified
the closed checksum set, had the downloaded installer accept the installed qualified bytes
(`already_installed`), started, served, refused an anonymous status request with HTTP 401
and stopped the release.
[RTX 3090 public install](../releases/v0.9.1/acceptance/rtx3090-public-install.json) ·
[RTX 4090 public install](../releases/v0.9.1/acceptance/rtx4090-public-install.json).

The RTX 5090 routes ran in **two production windows** from the maintainer's Apple silicon
workstation over the tailnet. Downtime was at most **408.4 s (6.8 min)** and **386.5 s
(6.4 min)** ([restoration](measurements/2026-10-01-v091-acceptance-restoration.json)).
The first window passed every route, client probe and restoration check, but its summary
refused an unchanged Windows scheduled task that was `Running` at baseline and `Ready`
at the end. The summary now requires byte-identical hold markers and tasks with unchanged
definitions and enabled states; that window's evidence passed the corrected summary. One
corrected window on the same candidate passed in fresh workspaces.

The RTX 3090 route ran with its console signed out: managed start refuses while any process
holds at least 1 GiB of GPU memory, and the signed-in desktop's compositor alone held about
1,070 MiB. The standalone lane does not activate the deferred RTX 3090 fleet scout role.
The historical v0.7.2 RTX 3090 route remains a separate durable v0.2 lineage with the OMP
18.0.9 fork client; its sessions do not carry over. The upstream engine merge remains deferred.

[Release notes](../releases/v0.9.1/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.9.1/manifest.json) · [Qualification](../releases/v0.9.1/qualification.json).

### v0.9.0 historical public release — two requests in flight on the RTX 5090

The RTX 5090 serves **two requests at once** with `v0.6.14-qwen38-5090-beta.1`
(image `4c816b0c`, server `f62a570e`), deployment profile `qwen38-5090-v0.9.0` and
configuration `cf1de114`. The eight-token MTP3 verify round now uses the Q5 tensor-core route
instead of SIMT kernels. Two decoding requests reached **281.1-283.0 tok/s together**, against
166.7-167.1 one at a time (**1.68-1.70x**), up from v0.6.13's 190.0-191.1 with two requests.
The candidate answered the role corpus byte-identically to v0.6.13, two cases at a time and one
at a time (**89/89**); the published image matched both the candidate and v0.6.13 (**89/89**)
([EXP-077](measurements/2026-09-29-rtx5090-two-requests-in-flight.json)).

The profile adds `--max-concurrency 2 --pending-timeout-ms 180000`. A request that cannot fit
beside the running one can wait **180 s**: the wait plus the longest root prefill, **130,048
tokens in 58.4 s** on the published image, stays inside OMP's **300 s** stream-idle watchdog.
The server ends a too-long wait and OMP resends. KV capacity auto-resolves to **160,256 tokens**;
VRAM after load is **30,242-30,244 MiB** of 32,607 MiB, against 28,144 MiB with one request.
Keep-warm, 16384 MiB host KV, the 24 GiB checkpoint quota, BF16 KV, MTP3, 131,072-token context
and the 28672 MiB runtime-host floor are unchanged.

The config every documented route installs,
[`examples/manual-tunnel/fail-closed.yml`](../examples/manual-tunnel/fail-closed.yml), sets the RTX 5090
providers to two requests in flight and keeps the RTX 4090 providers at one:

```yaml
providers:
  maxInFlightRequests:
    ninfer-beta: 2
    ninfer-native-4090: 1
    ninfer-main: 2
    ninfer-heavy: 1
```

**Upgrade the RTX 5090 server first**, then merge these limits into `~/.omp/agent/config.yml`,
including any other NInfer provider id you declare. A limit of 2 against the old one-at-a-time
server queues requests at its 30 s deadline, where they can expire. RTX 5090 checkpoints saved
by v0.8.7 re-prefill once after the build change. RTX 4090 stays on
`v0.6.10-qwen38-4090-beta.1` (package `a0ea4c81`, server `e0498fad`, configuration
`7a69481f`), one request at a time with a 30 s pending timeout; its checkpoints carry over.
The unmodified OMP 18.4.0 binary, `models.yml`, `PI_OPENAI_STATEFUL=1` and model are unchanged.

The [final-profile lane evidence](../releases/v0.9.0/qualification/rtx5090.json) was collected on the
candidate image with the same server binary and arguments as the published image:

- Stock OMP durable sessions passed. EXP-072 long sessions at limit 2 had no root prefill over
  60K tokens; the third planting run stopped at the same harness precondition as v0.8.7.
- With 35 short sessions filling the 24 GiB store, a 60,026-token session reused **60,057 cached
  tokens after a crash in 2.99 s**.
- EXP-050's workload and resume restored **4/4 stored sessions** from checkpoints; stop saved 1
  and refused 0. EXP-051's held turn resumed exactly, but deferred save before eviction did not
  arise at two requests: the evicting session was admitted beside the held one.
- Fanout, warm-arrival, restore and multisession probes passed; **2 of 8** multisession
  continuations/forks lost reuse, as in v0.8.7. None of **24 fresh agent sessions** fell back to
  root, with median time to first token **0.092-0.100 s**.
- Restarting with two requests in flight ended both streams with `response.incomplete`; both
  continuations reused **62,404 cached tokens**, with first output in **5.07-5.53 s** and no
  refused shutdown saves.

On the published image, **130,048-token retrieval was exact in 58.4 s**, decode reached
**169.79 tok/s over 2,048 tokens**, the agent protocol passed across a restart, and VRAM after
load was **30,242 MiB**. Lane qualification and documented-route acceptance are separate evidence.

The costs remain visible: decode beside a 71,641-token prefill ran at **30.4-30.6 tok/s**, and a
request arriving during a staged prefill waited **26.6-26.7 s**. Two sessions above about **47K
tokens each take turns** (inferred from the admission rule; not measured with OMP). Two
alternating 62.4K-token sessions re-prefilled some continuations from root at both limits.
Stock OMP wall time followed generated tokens, with one run per limit per window: **no claim
that OMP work finishes sooner**. The robust gain is aggregate decode. Checkpoints remain best
effort; after the concurrency probe's evictions, stop refused 7 saves at two requests and 5
at one because the newest turns were no longer resident.

All four documented routes passed **24 steps** on candidate `0d2a7468`
(`0d2a746814aaddca328af7bf2582e48dbf6ce950`) with unmodified OMP 18.4.0 and the published
components: RTX 5090 container host 2, macOS client 10, Windows client 5 and RTX 4090 native
Windows 7; both hosts were restored. The upstream macOS arm64
(preview), Windows x64 and Linux x64 binaries each passed a typed tool turn, an exact
continuation and a fail-closed request against image `4c816b0c`. Linux ran under **WSL2**, not
a separately qualified Linux OS.
[Documented routes](../releases/v0.9.0/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.9.0/acceptance/composed-external-installation.json).

The RTX 5090 routes ran in **three production windows** from the maintainer's Apple silicon
workstation over the tailnet. Downtime was at most **101.5 s (1.7 min)** and **324.3 s
(5.4 min)** in the two failed windows and **499.3 s (8.3 min)** in the accepted window; total
downtime was at most **925.0 s (15.4 min)**
([restoration](measurements/2026-09-30-v090-acceptance-restoration.json)).

Candidate `54f1402e` passed the RTX 4090 route, but its RTX 5090 window failed at the
container-host route's start step: the launcher still required the server to report one request
in flight, and the v0.9.0 profile serves two. The launcher now checks the concurrency, context
and KV type its profile declares. Production was back within 101.5 s, but the window's Windows
hold stayed up 10 min longer, because its WSL-side release went through an interop relay that
cannot start Windows processes; the host script now picks a live relay. Candidate `9eca7bae`
passed the RTX 4090 route and the container-host route, but in its RTX 5090 window the Linux
client sent no request in 210 s: OMP 18.4.0's print mode reads piped stdin to EOF before it
starts, and the window's drivers had forwarded a terminal that never closes. Every acceptance
client now reads an empty stdin. Candidate `0d2a7468` passed the RTX 4090 route and a third
RTX 5090 window.

RTX 3090 was deferred in v0.9.0. [Release notes](../releases/v0.9.0/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.9.0/manifest.json) · [Qualification](../releases/v0.9.0/qualification.json).

### v0.8.7 historical public release — long sessions keep their cache

Long sessions no longer re-prefill from root at compaction handoffs, near-capacity turns, crashes
after a compaction, or when short sessions fill the checkpoint store. Both lanes move to runtimes
with the same fixes: RTX 5090 `v0.6.13-qwen38-5090-beta.1` (image `d71e34c3`, server `b8ae62ae`)
and RTX 4090 `v0.6.10-qwen38-4090-beta.1` (package `a0ea4c81`, server `e0498fad`). The config every
documented route installs, [`examples/manual-tunnel/fail-closed.yml`](../examples/manual-tunnel/fail-closed.yml),
limits each NInfer provider to one request in flight and leaves compaction at OMP's default, so OMP
compacts in the background again and the turn that meets a running summary waits in OMP instead of
expiring at the server ([EXP-074](measurements/2026-09-29-long-session-cache.json)):

- RTX 4090 compaction handoffs reused **78.0-79.9K cached tokens** and reached the first token in
  **0.58-0.70 s**; v0.6.9 prefilled 97.4-97.5K tokens from root in 63.8-66.3 s.
- Near-capacity turns whose planner search runs out of time keep their continuation. In three
  stock OMP sessions on the RTX 5090, the three fallback turns reused **78.0-80.5K cached tokens**
  (12.4-12.5 s to the first token) and **no turn prefilled more than 60K tokens from root**;
  v0.6.12 production's log holds four such turns of 93.7-105.1K tokens, each prefilled from root.
- After a hard kill following a compaction, the next RTX 4090 turn reused **32,167 cached tokens
  in 2.9 s**; v0.6.9 prefilled 32,173 tokens from root in 29.2 s.
- With 35 short sessions filling the RTX 5090's 24 GiB checkpoint store, a 60,026-token session
  kept its checkpoint and after a crash reused **60,057 cached tokens in 2.9 s** (3.1 s on the
  RTX 4090); v0.6.9 had reclaimed that checkpoint first and failed the turn with
  `previous_response_not_found`.
- With the provider limit, three RTX 4090 handoff compactions and a restart ran **55 requests with
  none expired**, and 22 turns took **365.4 s** where v0.8.6's inline compaction took 678.2 s for
  24. The limit must name the route's own provider id: OMP leaves an unlisted provider unlimited.

The kernels are unchanged. The RTX 5090 candidate and published image answered the 89-case role
corpus byte-identically to v0.6.12, and the published image prefilled **130,048 tokens exactly in
58.3 s** and decoded **170.36 tok/s**. The RTX 4090 package passed all 15 canonical phases with
OMP 18.4.0: 130,048-token retrieval in 91.2 s and C1 decode at **157.91 tok/s** with 87.59% MTP
acceptance. Stock OMP 18.4.0 kept one session across graceful restarts on both runtimes, and every
turn after the seed reused its cache
([EXP-075](measurements/2026-09-29-stock-omp-1840-durable-sessions.json)).

These are one run per configuration, with synthetic build-log filler, one seed and thinking
`low`. A restart of the OMP process still costs one prefill of a resumed session's context:
OMP 18.4.0's first request after resuming omits the session's reasoning (56,174 tokens from root,
32.0 s, in EXP-074). A server restart alone restores hot, so v0.8.6's stale-checkpoint account of
that cold turn was wrong. Both server builds change, so each saved session re-prefills once after
the upgrade. To upgrade from v0.8.6, follow the quickstart for your lane, remove
`compaction.asyncEnabled: false` from `~/.omp/agent/config.yml` and merge:

```yaml
providers:
  maxInFlightRequests:
    ninfer-beta: 1
    ninfer-native-4090: 1
    ninfer-main: 1
    ninfer-heavy: 1
```

The OMP binary, `models.yml` and `PI_OPENAI_STATEFUL=1` do not change. RTX 3090 remains deferred.

All four documented routes passed **24 steps** on candidate `a1e51a70`
(`a1e51a7064a1b0a5e862f9b77ae8815f8144012d`) with unmodified OMP 18.4.0 and the published
components: RTX 5090 container host 2, macOS client 10, Windows client 5 and RTX 4090 native
Windows 7; both hosts were restored. The upstream macOS arm64 (preview), Windows x64 and
Linux x64 binaries each passed a typed tool turn, an exact continuation and a fail-closed
request against image `d71e34c3`. Linux ran under **WSL2**, not a separately qualified Linux OS.
[Documented routes](../releases/v0.8.7/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.7/acceptance/composed-external-installation.json).

The RTX 5090 routes ran in **two production windows** from a separately hosted Apple silicon
Mac mini. Downtime was at most **264.5 s (4.4 min)** in the failed window and
**384.1 s (6.4 min)** in the accepted window; total downtime was at most
**648.6 s** ([restoration](measurements/2026-09-29-v087-acceptance-restoration.json)).

Candidate `9474326f` passed the RTX 4090 route, but its RTX 5090 window failed at the macOS
restart step. That step seeds its session with the release's own documents, which quoted the
misspelled nonce copy from v0.8.6's first window, and after a hot restore (71,791 of 71,839
tokens reused) the model returned that quoted copy. The seed now drops every line holding the
nonce's digits: the RTX 4090 recall returned the quoted copy in 4 of 30 trials with the old seed
and in none of 30 with the new one ([EXP-076](measurements/2026-09-29-restart-seed-decoy.json)). Candidate
`a1e51a70` passed the RTX 4090 route and a second RTX 5090 window.

[Release notes](../releases/v0.8.7/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.8.7/manifest.json) ·
[Qualification](../releases/v0.8.7/qualification.json).

### v0.8.6 historical public release — long sessions compact inline

- Status: accepted exact-profile product, 2026-09-28.
  [Manifest](../releases/v0.8.6/manifest.json) · [guide](QUICKSTART.md) ·
  [qualification](../releases/v0.8.6/qualification.json).
- Eligibility: RTX 5090 on Windows 11 + Docker Desktop/WSL2, or RTX 4090 native Windows 11.
  RTX 3090 remains deferred. Owner-operated exact profiles only; no SLA or silent cloud fallback.

Long sessions no longer fail a turn while OMP compacts them. The config every documented
route installs, [`examples/manual-tunnel/fail-closed.yml`](../examples/manual-tunnel/fail-closed.yml),
sets `compaction.asyncEnabled: false`, so unmodified upstream OMP 18.4.0 compacts before
the turn instead of in the background. Both lanes admit one request at a time. On the RTX 4090,
the background handoff took 56-61 s; the next turn's attempts expired at the 30 s admission
deadline, and the third of three compactions ended in `503 request_queue_timeout`.

[EXP-072](measurements/2026-09-28-omp-long-sessions.json), using the new
[`scripts/omp_long_session_proof.py`](../scripts/omp_long_session_proof.py), measured repeated
automatic compaction with stock OMP 18.4.0 on both lanes:

- RTX 4090: three inline handoffs took **77.0-83.7 s** each with **no expired admission**.
  The newest identifier survived every compaction and a graceful restart; all three older
  identifiers were also recalled. The turn carrying a compaction took **91-101 s**.
- RTX 5090: two snapcompact compactions took **0.07-0.08 s** on the client. Both identifiers
  held only inside frames were recalled; `detail: "auto"` reaches the model at native resolution.
  The bounded archive dropped **76,832 and 192,080 characters** of older middle history.
- A single-admission mock reproduced the failure behind a 45 s handoff after six expired
  attempts with the old config; inline compaction expired none. OMP recognizes the runtime's
  `context_length_exceeded` response on both fragments, compacts and retries.

These are one run per configuration on each lane, with synthetic build-log filler, one seed
and thinking `low`; the failure rate is not measured. Older-identifier recall is recorded,
not gated. The RTX 5090 was not restarted after compaction. RTX 4090 handoffs re-prefill the
whole session because `tool_choice: none` omits the usual tool block; a second full replay
just below the threshold also re-prefills about 102,600 tokens (68 s). After compaction, its
first turn after a graceful restart re-prefills about 32,000 tokens (17 s); without compaction
the restore is hot. On the RTX 5090, one chained turn per run re-prefilled 93,696-105,066 tokens
from root (40-46 s), with cause unidentified. These remain runtime work, not fixes in this release.

The documented resume and restart checks now plant the nonce with an OK-only reply and ask for
a verbatim recall. On the RTX 5090 runtime, v0.8.5's plant made the model restate the nonce
visibly in 87 of 92 trials and v0.8.6's in none
([EXP-073](measurements/2026-09-28-omp-acceptance-sampling.json)); a restated,
misspelled copy is what the first RTX 5090 window's recall returned.

The client, provider fragments, both runtimes, model, memory floors, serving configurations and
lane receipts are unchanged from v0.8.5. RTX 5090 keeps `v0.6.12-qwen38-5090-beta.1`, image
`cd9e10b1`; RTX 4090 keeps `v0.6.9-qwen38-4090-beta.1`, package `6492588e`. Checkpoints carry
across. To upgrade from v0.8.5, merge this into `~/.omp/agent/config.yml`:

```yaml
compaction:
  asyncEnabled: false
```

The OMP binary, `models.yml` and `PI_OPENAI_STATEFUL=1` do not change. The documented resume
and restart checks now plant the nonce with an OK-only reply and ask for a verbatim recall,
rather than asking the model to restate it in its acknowledgment. RTX 3090 remains deferred.

All four documented routes passed **24 steps** on candidate `4f49fce7`
(`4f49fce7d52c62422e4f67cf15a3fa3a63dd72d9`) with unmodified OMP 18.4.0 and the published
components: RTX 5090 container host 2, macOS client 10, Windows client 5 and RTX 4090 native
Windows 7; both hosts were restored. The upstream macOS arm64 (preview), Windows x64 and
Linux x64 binaries each passed a typed tool turn, an exact continuation and a fail-closed
request against image `cd9e10b1`. Linux ran under **WSL2**, not a separately qualified Linux OS.
[Documented routes](../releases/v0.8.6/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.6/acceptance/composed-external-installation.json).

The RTX 5090 routes ran in **two production windows** from a separately hosted Apple silicon
Mac mini. Downtime was at most **186.9 s (3.1 min)** in the failed window and
**392.1 s (6.5 min)** in the accepted window;
total downtime was at most **579.0 s**
([restoration](measurements/2026-09-28-v086-acceptance-restoration.json)).

Candidate `be49962c` was refused by the RTX 4090 preflight before touching the lane: the lane
stage had left its manifest a draft; tooling was fixed. On `1fa202fd` the RTX 4090 route passed,
but the first RTX 5090 window failed at macOS resume: the acknowledgment wrote `COBOLT-493817`
and recall returned that copy. Production was restored after **186.9 s**; nonce checks were
hardened. On `60b5d82d` the documented RTX 4090 route passed, but its harness refused two
tool calls where it required exactly one. The harness now accounts each request to a documented
turn or tool call. Candidate `4f49fce7` passed the RTX 4090 route and a second RTX 5090 window.

[Release notes](../releases/v0.8.6/NINFER_RELEASE_NOTES.md) ·
[Manifest](../releases/v0.8.6/manifest.json) ·
[Qualification](../releases/v0.8.6/qualification.json).

Individual route receipts: [RTX 5090 host](measurements/2026-09-28-v086-rtx5090-container-host-run.json),
[macOS client](measurements/2026-09-28-v086-rtx5090-macos-client-run.json),
[Windows client](measurements/2026-09-28-v086-rtx5090-windows-client-run.json), and
[RTX 4090 native](measurements/2026-09-28-v086-rtx4090-native-run.json).

### v0.8.5 historical public release — OMP 18.4.0 and long-session compaction

- Status: superseded accepted exact-profile product, 2026-09-28.
  [Manifest](../releases/v0.8.5/manifest.json) · [guide](QUICKSTART.md) ·
  [qualification](../releases/v0.8.5/qualification.json).
- Eligibility: RTX 5090 on Windows 11 + Docker Desktop/WSL2, or RTX 4090 native Windows 11.
  RTX 3090 remains deferred. Owner-operated exact profiles only; no SLA or silent cloud fallback.

OMP compacts a 131,072-token session automatically at 111,412 tokens. For an image-capable
model, its first usable method, snapcompact, archives earlier turns as PNGs at
`detail: "original"`. NInfer refuses that with HTTP 400 `image_detail_not_supported`, so
long RTX 5090 sessions on stock OMP 18.3.0-18.4.0 (releases v0.8.0-v0.8.4) failed at their
first compaction. The RTX 5090 fragments now declare `compat.supportsImageDetailOriginal: false`,
so OMP sends `auto`. On the RTX 5090 runtime, one compacted continuation completed with
26,075 input tokens and the exact nonce; `original` was refused in 9 ms
([EXP-071](measurements/2026-09-28-omp-snapcompact-image-detail.json)). The text-only RTX 4090
model is never compacted into images. Readback beyond that nonce and repeated compactions
in one session were not measured in EXP-071; EXP-072 above adds those measurements.

The first v0.8.5 route candidate hit this at the macOS restart step when its seed, the
release's own documents, grew from 332,331 to 343,205 bytes. That step now seeds the first
200,000 ASCII bytes (about 64,000 tokens), keeping checkpoint restoration distinct from
compacted-prompt acceptance.

The v0.8.5 release also repins unmodified upstream OMP from 18.3.5 to
[18.4.0](https://github.com/can1357/oh-my-pi/releases/tag/v18.4.0). On Windows, 18.3.5
printed a false `ended before completing` line after finished `omp -p` turns and exited 1
after a complete `omp models` listing. Upstream fix `9d3e0d4975` resolves
[#13470](https://github.com/can1357/oh-my-pi/issues/13470).

[EXP-070](measurements/2026-09-28-omp-1840-windows-completion-status.json) compared the
Windows x64 binaries with the documented RTX 4090 provider fragment against a local mock
Responses endpoint: 18.3.5 exited 1 after 5/5 complete listings and printed the false line
after 5/5 completed turns that exited 0; 18.4.0 exited 0 without that line in all 10 runs.
Both versions retain the existing `Working...` stderr indicator. This is client-status
proof on Windows x64, not a GPU inference or performance measurement. The RTX 4090 route
harness again requires exit 0 plus exactly the documented selector; the 18.3.5-only
exit-status tolerance and false-line troubleshooting entry are removed.

Both lanes carry the exact v0.8.4 runtime bytes. RTX 5090 keeps
`v0.6.12-qwen38-5090-beta.1`, image `cd9e10b1`, server `3ab266e5`, source `9d1ef748`,
profile `qwen38-5090-v0.8.2`, configuration `56878aed` and its carried v0.8.3 lane receipt.
RTX 4090 keeps `v0.6.9-qwen38-4090-beta.1`, package `6492588e`, server `65364401`, source
`5ac17674`, configuration `ccecfbe3` and 60000 ms keep-warm with the sm_89 50 ms/100 ms spin.
Its carried v0.8.4 lane receipt records qualification with OMP 18.3.5, not a new 18.4.0
runtime qualification. Model and memory floors are unchanged; no performance gain is claimed.

To upgrade from v0.8.4, install the checksummed 18.4.0 client binary and add
`supportsImageDetailOriginal: false` under the RTX 5090 model's `compat` in
`~/.omp/agent/models.yml`, as the updated fragments do. Other fragment fields and
`PI_OPENAI_STATEFUL=1` are unchanged. Neither server build changes, so checkpoints on both
lanes carry across.

All four documented routes passed **24 steps** on candidate `943063e7` with unmodified
OMP 18.4.0 and the published components: RTX 5090 container host 2, macOS client 10, Windows
client 5 and RTX 4090 native Windows 7; both hosts were restored. The upstream macOS arm64
(preview), Windows x64 and Linux x64 binaries each passed a typed tool turn, an exact
continuation and a fail-closed request against RTX 5090 image `cd9e10b1`. Linux ran under
WSL2, not a separately qualified Linux OS.
[Documented routes](../releases/v0.8.5/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.5/acceptance/composed-external-installation.json).

The RTX 5090 routes ran in one production window, with downtime at most
**381.2 s (6.4 min)**, from a separately hosted Apple silicon Mac mini on
macOS 26.6.1 over the tailnet, not the maintainer's workstation
([restoration](measurements/2026-09-28-v085-acceptance-restoration.json)).

[EXP-067](measurements/2026-09-27-stock-omp-1835-durable-sessions.json) (durable sessions)
and [EXP-068](measurements/2026-09-28-omp-1835-live-steering.json) remain OMP 18.3.5
evidence. In 18.4.0, live steering remains Codex-WebSocket-only in
`openai-codex-responses.ts`, gated on `compat.supportsSteering`; these providers do not set it.
The upstream engine merge stays deferred
([EXP-065](measurements/2026-09-27-engine-window-upstream-e31bc99b-vs-shipped.json)); the
sm_89 Q5 tensor-core route stays rejected
([EXP-069](measurements/2026-09-28-rtx4090-q5-small-t-mma.json)). RTX 3090 remains deferred:
its `v0.6.2-beta.1` package is built and tested (99/105 tests) but unpublished; one
`qualify_native.py` window on its physical host remains
([preparedness](measurements/2026-09-28-rtx3090-v062-build-preparedness.json)).

Upstream tag `v18.4.0` points to `401778d0cd30020ce0f9198f751b13c68850562f` and was
published 2026-09-28T03:33:34Z. The pinned binaries are:

| Asset | Bytes | SHA-256 |
| --- | ---: | --- |
| `omp-windows-x64.exe` | 239,441,408 | `5e8637d7f0e86819eb17238f297b4cef07f5239a4f59e2b26f8b4584a9ea95fe` |
| `omp-linux-x64` | 285,148,640 | `fbcdb8f5033c9bf81435f5803d8f0493c53d524a638658d2b8811474a332200f` |
| `omp-darwin-arm64` | 214,917,008 | `90111c710fb861b03e5ef6fd3257319001acdd77ff7d06d3a6207996f2777709` |

Individual route receipts: [RTX 5090 host](measurements/2026-09-28-v085-rtx5090-container-host-run.json),
[macOS client](measurements/2026-09-28-v085-rtx5090-macos-client-run.json),
[Windows client](measurements/2026-09-28-v085-rtx5090-windows-client-run.json), and
[RTX 4090 native](measurements/2026-09-28-v085-rtx4090-native-run.json).

[Release notes](../releases/v0.8.5/NINFER_RELEASE_NOTES.md) ·
[Qualification](../releases/v0.8.5/qualification.json).

### v0.8.4 historical public release — every lane current

- Status: superseded accepted exact-profile product, 2026-09-28.
  [Manifest](../releases/v0.8.4/manifest.json) · [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.8.4/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.8.4/qualification.json).
- Client: unmodified upstream OMP 18.3.5. The model and memory floors are unchanged; eligibility
  remains one RTX 5090 or RTX 4090, with RTX 3090 deferred.

RTX 4090 ships `v0.6.9-qwen38-4090-beta.1` (package `6492588e`, server `65364401`,
source `5ac17674`, configuration `ccecfbe3`). Its `engine.gpu_keep_warm_ms = 60000` uses an
sm_89-specific 50 ms spin every 100 ms: the RTX 5090's 3.5 ms/10 ms pattern did not hold this
card in P2. New sessions after 12-58 s idle prefilled in **0.146-0.148 s**, with time to first
token **0.167-0.178 s**; all 31 outputs were byte-identical. The hold costs about **72 W**
above idle, and a request arriving mid-spin can overlap one warp for up to 50 ms.
[EXP-064](measurements/2026-09-27-rtx4090-engine-keep-warm.json) ·
[EXP-066](measurements/2026-09-27-rtx4090-keep-warm-long-spin.json).

The published package passed all **15 canonical qualification phases**
([lane receipt](../releases/v0.8.4/qualification/rtx4090.json)); this is not a decode-kernel speedup.
RTX 5090 keeps `v0.6.12-qwen38-5090-beta.1`, image `cd9e10b1`, profile `qwen38-5090-v0.8.2`,
configuration `56878aed` and its carried v0.8.3 lane receipt. The model and memory floors are
unchanged. RTX 4090 checkpoints from v0.6.8 re-prefill once on the changed server build;
RTX 5090 carries its v0.8.3 checkpoints.

The v0.8.4 client advanced to unmodified upstream **OMP 18.3.5**. Its macOS arm64 binary kept one
short session across graceful restarts on both lanes with the documented fragments unchanged
([EXP-067](measurements/2026-09-27-stock-omp-1835-durable-sessions.json)). A steer submitted
mid-stream did not abort: OMP sent it **27 ms** after `response.completed` as a new request
chained by `previous_response_id`
([EXP-068](measurements/2026-09-28-omp-1835-live-steering.json)).

All four documented routes passed **24 steps** on candidate `68302298` with unmodified OMP
18.3.5 and the published v0.8.4 components: RTX 5090 container host 2, macOS client 10, Windows
client 5 and RTX 4090 native Windows 7; both hosts were restored. The upstream macOS arm64
(preview), Windows x64 and Linux x64 binaries each passed a typed tool turn, an exact
continuation and a fail-closed request against RTX 5090 image `cd9e10b1`. Linux ran under WSL2,
not a separately qualified Linux OS.
[Documented routes](../releases/v0.8.4/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.4/acceptance/composed-external-installation.json).

The RTX 5090 routes ran in one production window, with downtime at most **421.5 s (7.0 min)**,
from a separately hosted Apple silicon Mac mini on macOS 26.6.1 over the tailnet, not the
maintainer's workstation
([restoration](measurements/2026-09-28-v084-acceptance-restoration.json)).

The RTX 4090 route's first candidate, `0315c5d4`, stopped at its no-effect preflight because
the harness judged the provider-parser check only by `omp models`'s exit status. OMP 18.3.5 on
Windows exits 1 after a complete listing
([can1357/oh-my-pi#13470](https://github.com/can1357/oh-my-pi/issues/13470)). That release judged
the listing; `68302298` passed the literal documented blocks with the published v0.6.9 package
and original state restored byte for byte. Upstream 18.4.0, released 2026-09-28, fixes #13470;
v0.8.4 pinned 18.3.5; v0.8.5 repins to 18.4.0.

The upstream engine merge stays deferred: `e31bc99b` has about **18% slower decode** and
fanout **0/4 versus 4/4**
([EXP-065](measurements/2026-09-27-engine-window-upstream-e31bc99b-vs-shipped.json)). The
RTX 4090 Q5 tensor-core route was rejected by its pre-registered rule: **+0.38% at 26K** and
**+0.40% at 60K**, below required **2.0%/1.0%** gains
([EXP-069](measurements/2026-09-28-rtx4090-q5-small-t-mma.json)). RTX 3090's v0.6.2-beta.1
package built and tested at `5ac17674` remains unpublished, with hardware qualification pending
([preparedness](measurements/2026-09-28-rtx3090-v062-build-preparedness.json)).

[Release notes](../releases/v0.8.4/NINFER_RELEASE_NOTES.md).

### v0.8.3 historical public release — faster RTX 5090 decode

- Status: superseded published exact-profile product, 2026-09-27.
  [Manifest](../releases/v0.8.3/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.8.3/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.8.3/qualification.json).
- Client and model: unmodified upstream OMP 18.3.0 and the model artifact (`eec39564`) are
  unchanged from v0.8.2. Eligibility remains one RTX 5090 or RTX 4090; RTX 3090 is deferred.
- RTX 5090 ships `v0.6.12-qwen38-5090-beta.1`, image
  `sha256:cd9e10b115bbf38df011b201dfdd37ec3b56613da39b2f1701334c8157236b78`, server
  `3ab266e5cd82398be98c2baee6a41a123ce1a4b0d38bd9ddcda75044dcd5dcb1`, source
  `9d1ef7485d9c741c2830fa3d55218f3242cec5d7` (v0.8.2's `32c21f73` plus the EXP-057 route).
  Runtime-image workflow run: `36301090709`. Serving arguments and deployment profile
  `qwen38-5090-v0.8.2`, configuration
  `56878aed92e8f3fb4101884fa889c98d1da75914573ebd167305ca0b4aa83e98`, are unchanged.
  The profile keeps `--gpu-keep-warm-ms 60000`, 16384 MiB host KV and a 28672 MiB host floor.
- The MTP3 verify pass's four Q5 projections (GDN value/z, attention gate/value,
  mixer/attention output and MLP down) use small-T tensor-core MMA at the four-token extent
  on `sm_120` instead of SIMT row kernels. The route is compiled out for `sm_86` and `sm_89`.
  Release-build A/B/B/A measurements show decode **+4.4% at 26K**, **+3.6% at 60K** and
  **+6.3% at 1,024 tokens**. MTP3 rounds are **4.2%**, **3.5%**, **4.4%** and **4.9%** shorter
  at 26K, 60K, 1,024 tokens and no prompt respectively (range **3.5-4.9%**). With no prompt,
  decode is **0.5% slower**; the new build accepted 0.423 of drafts on its own text versus
  0.461. MTP acceptance was unchanged at 26K and 60K.
  Route: [EXP-057](measurements/2026-09-26-q5-small-t-tensor-core.json); measurements:
  [EXP-063](measurements/2026-09-27-powered-redaction-screen.json).
- Accumulation order changes: in isolation, 27 of 118,784 projection outputs moved by one
  bf16 ulp, closer to an FP64 reference. Generated text differs from v0.8.2 on **58 of 89**
  role-corpus cases (31 identical). The published image matched the screened candidate
  byte-for-byte on **89/89**. Other primary role-corpus measures were within 2.0 points of
  v0.8.2 in one run per build; the only criterion-6 regression was redaction-control pass rate.
- The pre-registered EXP-063 paired redaction screen passed. The rule was committed before
  candidate data (`554ac56`, `scripts/redaction_screen.py`); 7 counted redaction controls
  with 72 whitespace variants gave **504 pairs** on fresh v0.8.2 and candidate servers.
  Candidate leaks were **561 vs 582** for v0.8.2 (ratio **0.964**, one-sided 95% upper bound
  **1.012**, below the **1.10** margin). Pass rates were **53.2% vs 52.6%**: difference
  **+0.6 percentage points**, lower bound **-1.2 points** against a **-5-point** margin.
  All validity checks held; both arms reproduced 14 determinism prompts and matched
  EXP-057's outputs on 64 shared prompts. EXP-057's earlier 56-sample point-estimate screen
  had rejected the route (**69 vs 61 leaks**); EXP-063 re-tested the redaction regression
  with power. [EXP-063](measurements/2026-09-27-powered-redaction-screen.json).
- Gates were re-measured on the published RTX 5090 image: 130,048-token exact retrieval in
  **58.7 s**, `decode_2048` at **168.07 tok/s**, and the agent protocol across a restart.
  EXP-050 recorded four saves before eviction, first stop
  `saved 1, nothing to save 3, refused 0`, all four stored sessions restored after restart,
  and second stop `saved 0, nothing to save 4, refused 0`. EXP-051's held publication-barrier
  turn resumed exactly. Fanout (57K/67K), warm-arrival, restore and multisession probes
  passed; root fallback remained 2 of 8 continuations/forks. None of 24 fresh sessions fell
  back to a full prefill; median TTFT was **0.093-0.100 s**. Stock OMP 18.3.0 kept one
  session across graceful restarts; the first request restored from checkpoint.
  [RTX 5090 receipt](../releases/v0.8.3/qualification/rtx5090.json).
- RTX 4090 remains `v0.6.8-qwen38-4090-beta.1` (package `46aa4110`, server `32905865`,
  source `5a774841`), unchanged since v0.8.1 and carrying its
  [v0.8.1 lane receipt](../releases/v0.8.1/qualification/rtx4090.json).

All four documented routes passed **24 steps** with unmodified OMP 18.3.0 on the published
v0.8.3 components: RTX 5090 container host 2, macOS client 10, Windows client 5 and RTX 4090
native Windows 7; both hosts were restored.
The upstream macOS arm64, Windows x64 and Linux x64 binaries each passed a typed tool turn,
an exact continuation and a fail-closed request against the published RTX 5090 image.
[Documented routes](../releases/v0.8.3/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.3/acceptance/composed-external-installation.json).

Checkpoints bind the exact server build: sessions saved by v0.8.2 do not restore on the new
RTX 5090 build in v0.8.3. Each session re-prefills once.
[Release notes](../releases/v0.8.3/NINFER_RELEASE_NOTES.md).

### v0.8.2 historical public release — GPU keep-warm

- Status: superseded published exact-profile product, 2026-09-26.
  [Manifest](../releases/v0.8.2/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.8.2/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.8.2/qualification.json).
- Client and model: unmodified upstream OMP 18.3.0 and the model artifact are unchanged from
  v0.8.1. Eligibility remains one RTX 5090 or RTX 4090; RTX 3090 is deferred.
- RTX 5090: `v0.6.11-qwen38-5090-beta.1`, image
  `sha256:26813f5661e9bab7093349a216543d9391d310c08a207fee4d389d763dd36930`, server
  `0d7e042bca2956bbbe9bd68e8d1dcfaeea2666e326acdcea2d34d9b75d7c31d8`, source
  `32c21f73a7605f76480a6139de0488a14ed1aa48`. The profile advances to
  `qwen38-5090-v0.8.2`, configuration
  `56878aed92e8f3fb4101884fa889c98d1da75914573ebd167305ca0b4aa83e98`, adding
  `--gpu-keep-warm-ms 60000`. Host KV stays 16384 MiB and the host floor stays 28672 MiB.
- Runtime: `ninfer-serve --gpu-keep-warm-ms N` is off by default. After work and while idle,
  a single-warp kernel that touches no memory spins 3.5 ms of every 10 ms on its own stream
  for N ms, skips a launch while the previous spin runs, and stops when a request is pending.
  Idle clock step-down and up to 2.3x slower first prefill were measured in
  [EXP-060](measurements/2026-09-26-idle-gpu-new-sessions.json); a 30% duty held the top
  P-state where 25% did not in [EXP-061](measurements/2026-09-26-keep-warm-load.json).
- Measured effect and cost: new sessions after 12-58 s idle prefilled in **0.155-0.157 s**
  (TTFT **0.173-0.181 s**), the same as back to back, versus **0.253-0.304 s**
  (TTFT **0.316-0.366 s**) without it. The 89-case role corpus was byte-identical to v0.8.1
  on and off. Requests arriving 1-5 ms after the previous one changed TTFT by a median
  **-0.1 ms**, worst **+4.4 ms**. Holding clocks drew **99.5-102.7 W** versus **29.3-29.8 W**
  idle (about **71 W** extra); a 60 s grace replayed over 62 h of logged v0.7.0 traffic
  would cover 84 of 138 requests after at least 5 s idle (74 of 103 new sessions) at about
  **2.3 W average**. A 30 s grace would cover only 11 requests (median wait 52.7 s).
  [EXP-062](measurements/2026-09-26-engine-keep-warm.json).
- RTX 5090 lane receipt on the published image: 130,048-token exact retrieval in **56.4 s**,
  decode **160.07 tok/s** (MTP acceptance 0.412, 2.24 tokens per round), four saves before
  eviction, stop `saved 1, nothing to save 3, refused 0`, all four sessions restored after
  restart, and second stop `saved 0, nothing to save 4, refused 0`. Publication-barrier,
  fanout, warm-arrival, restore and multisession probes passed. None of 24 fresh sessions
  fell back to a full prefill; median TTFT was **0.090-0.098 s**. Stock OMP 18.3.0 kept one
  session across restarts on the RTX 5090; the role corpus was 89/89 identical to production
  v0.8.1. [Lane receipt](../releases/v0.8.2/qualification/rtx5090.json).
- RTX 4090: unchanged `v0.6.8-qwen38-4090-beta.1` (package `46aa4110`, server `32905865`,
  source `5a774841`), carrying its v0.8.1 lane receipt: 15 canonical native phases and
  130,048-token retrieval in **91.0 s**.
  [Lane receipt](../releases/v0.8.2/qualification/rtx4090.json).

All four documented routes passed **24 steps** with unmodified OMP 18.3.0 on the published
v0.8.2 components: RTX 5090 container host 2, macOS client 10, Windows client 5 and RTX 4090
native Windows 7; both hosts were restored.
The upstream macOS arm64, Windows x64 and Linux x64 binaries each passed a typed tool turn,
an exact continuation and a fail-closed request against the published RTX 5090 image.
[Documented routes](../releases/v0.8.2/acceptance/documented-routes.json) ·
[Composed acceptance](../releases/v0.8.2/acceptance/composed-external-installation.json).

Checkpoints bind the exact server build: sessions saved by v0.8.1 do not restore on the new
RTX 5090 build in v0.8.2. OMP resends the full conversation and each session re-prefills once.
[Release notes](../releases/v0.8.2/NINFER_RELEASE_NOTES.md).

### v0.8.1 historical public release — faster decode

- Status: superseded published exact-profile product. [Manifest](../releases/v0.8.1/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.8.1/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.8.1/qualification.json).
- Client: unmodified upstream [OMP 18.3.0](https://github.com/can1357/oh-my-pi/releases/tag/v18.3.0)
  binaries with the same SHA-256 pins as v0.8.0. The model, serving settings and memory
  floors are unchanged too.
- Runtime: the MTP3 verify pass's small-extent Q4/Q5 projections share each activation load
  across weight rows, and the Q4 MLP gate/up kernel pads staged weight rows to avoid
  shared-memory bank conflicts. Arithmetic order is unchanged. RTX 5090 decode is
  **10.3-11.0% faster** from a seed context to 31K tokens with identical outputs. Native
  lanes keep one-row Q5 split2 kernels for MLP down and mixer output, where load sharing
  measured slower; RTX 4090 C1 decode is **157.89 vs 153.54 tok/s**.
  [EXP-055](measurements/2026-09-25-decode-kernel-schedules.json) ·
  [EXP-054 attribution](measurements/2026-09-25-decode-roofline-attribution.json).
- RTX 5090 `v0.6.10-qwen38-5090-beta.1` (image `5ca6e416`, server `5b2f2471`, source
  `8cc0810a`) passed its profile gates on the anonymously pulled published image: exact
  130,048-token retrieval in **59.1 s**, 2,048-token decode at **151.33 tok/s**, and the
  agent protocol across a restart. EXP-050 durability recorded four
  saves before eviction, stop `saved 1, nothing to save 3, refused 0`, all four stored
  sessions restored, and second stop `saved 0, nothing to save 4, refused 0`. EXP-051's
  held publication-barrier turn resumed exactly `V-9241`. Fanout (57K/67K), warm-arrival,
  restore and multisession probes passed; root fallback remained 2 of 8 with no server errors.
  None of 24 fresh sessions fell back to a full prefill; median TTFT was **0.094-0.101 s**.
  [Lane receipt](../releases/v0.8.1/qualification/rtx5090.json).
- RTX 4090 `v0.6.8-qwen38-4090-beta.1` (package `46aa4110`, server `32905865`, source
  `5a774841`; release identity `qwen38-4090-native-v0.6.8-beta.1`) passed all 15 canonical
  native phases on the published package, including exact long-context retrieval in
  **91.0 s**, managed-stop flush of an unpublished session, rollback both directions,
  security, the OMP 18.3.0 typed tool call and C1 benchmark; no start refused.
  [Lane receipt](../releases/v0.8.1/qualification/rtx4090.json).
- Every runtime gate was re-measured on published bytes, matching v0.8.0's behavior. Stock
  OMP kept one session across restarts on both lanes; both restarts exited 0 and
  first-request restore was logged. Automatic checkpoints remain best effort; universal warm
  reuse is not claimed. [#48](https://github.com/alphastorm/omp-ninfer/issues/48) stays open
  for field confirmation.
- All four documented routes passed **24 steps**: RTX 5090 container host 2, macOS client 10,
  Windows client 5 and RTX 4090 native 7. The executed blocks matched the quickstart bytes;
  both hosts were restored. The upstream macOS arm64, Windows x64 and Linux x64 binaries
  passed typed tools, exact continuation and fail-closed checks against the published
  RTX 5090 image. Linux ran in **Ubuntu under WSL2**, not a separate non-WSL OS qualification;
  macOS remains preview because the upstream client has no managed installation.
  [Documented routes](../releases/v0.8.1/acceptance/documented-routes.json) ·
  [composed acceptance](../releases/v0.8.1/acceptance/composed-external-installation.json).
- Eligibility: **RTX 5090 Windows 11 + Docker Desktop/WSL2 container route** and **RTX 4090
  native Windows**. **RTX 3090 remains deferred**; its historical v0.7.2 route stays on OMP
  18.0.9, not a qualification claim for this release.
- Upgrade: checkpoints bind the exact server build (`patch_stack_sha` and `binary_sha256`
  are in the runtime fingerprint). v0.8.0 checkpoints report `incompatible` and do not
  restore on v0.8.1. OMP 18.3.0 treats `previous_response_not_found` as a stale chain and
  resends the full conversation, so each session re-prefills once. Old checkpoints age out
  under the quota.

### v0.8.0 historical public release — bring your own OMP

- Status: superseded published exact-profile product. [Manifest](../releases/v0.8.0/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.8.0/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.8.0/qualification.json).
- Client: unmodified upstream [OMP 18.3.0](https://github.com/can1357/oh-my-pi/releases/tag/v18.3.0)
  binaries, checked against their SHA-256. No fork build, archive, installer or cask. Provider
  fragments keep thinking within `low`, `medium` and `xhigh`, disable encrypted reasoning
  and summaries, and every route exports `PI_OPENAI_STATEFUL=1`. Stock OMP has no
  `omp appliance` commands; lifecycle follows the documented routes.
- Stock clients get durable sessions: with API authentication, `prompt_cache_key` becomes a
  hashed session identity, refused together with `ninfer_session` or `X-NInfer-Session`;
  a returning session's checkpoint is restored on its first request after a restart. Both
  lanes passed stock OMP restart/resume proof ([EXP-053](measurements/2026-09-25-stock-omp-durable-sessions.json)).
  The runtime passed an independent four-model council and four remediation epochs
  ([dispositions](../releases/v0.8.0/review/runtime-ledger.json)).
- RTX 5090 `v0.6.9-qwen38-5090-beta.2` (image `049dc788`, server `d90079e8`, source
  `86733c0e`) passed profile gates, EXP-050 durability (four saves before eviction, stop
  `saved 1, nothing to save 3, refused 0`, all four stored sessions restored), EXP-051's
  publication barrier, and fanout, warm-arrival, restore and multisession probes on the
  anonymously pulled published image. RTX 4090 `v0.6.7-qwen38-4090-beta.2` (package `888a5859`,
  server `e4688dda`, source `b0e8c2fa`) passed all 15 native phases, including the first
  managed start after a fresh install and the OMP 18.3.0 typed tool call.
- New-session shared-prefix reuse on the published RTX 5090 image: three agent types first
  prefilled their 11,887-14,199-token prefixes in 3.8-4.4 s; none of the 24 later fresh
  sessions fell back to a full prefill, and median time to first token was 0.095-0.102 s.
  Content-part image tool outputs reach the model on RTX 5090; text-only RTX 4090 refuses
  the image as `vision_disabled`. The RTX 4090 pinning fix commits and releases each pinned
  allocation's size plus 1/64 before pinning; [#48](https://github.com/alphastorm/omp-ninfer/issues/48)
  remains open for field confirmation.
- Model, serving settings and memory floors are unchanged from v0.7.4. Automatic checkpoints
  remain best effort; saving before eviction costs about 6.5 s per 126K-token session on the
  RTX 5090. The multisession control recorded two root fallbacks among eight continuations/forks;
  universal warm reuse is not claimed. Ceiling-class save-before-evict was exercised on RTX 5090 only.
- The macOS arm64, Windows x64 and Linux x64 upstream binaries passed live inference against
  the published RTX 5090 image (Linux in **Ubuntu under WSL2**). All four documented routes
  passed: RTX 5090 host 2 blocks, macOS client 10, Windows client 5 and RTX 4090 native 7;
  both hosts were restored. [Documented routes](../releases/v0.8.0/acceptance/documented-routes.json) ·
  [composed acceptance](../releases/v0.8.0/acceptance/composed-external-installation.json).
- Eligibility: **RTX 5090 Windows 11 + Docker Desktop/WSL2 container route** and **RTX 4090
  native Windows**. **RTX 3090 remains deferred**; its historical v0.7.2 route stays on OMP
  18.0.9. Upgrade by installing the upstream binary and replacing the provider fragment.
  Fork-client `ninfer_session` checkpoints are not reachable from stock OMP: each session takes
  one cold first turn, and old checkpoints age out under the quota.

### v0.7.4 historical public release — live sessions survive a graceful stop

- Status: superseded published exact-profile product. [Manifest](../releases/v0.7.4/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.7.4/docs/QUICKSTART.md) ·
  [qualification](../releases/v0.7.4/qualification.json).
- Runtime rebind on both lanes to source `1c17c3facfbfd1243cf7711a412119302e6dbd74`: runtime
  `a4d26ccb` plus a packaging-only RTX 4090 lane version bump. Transient automatic checkpoint
  refusals retry, admission saves a session's newest turn before evicting it (waiting while its
  reply is still being stored), and quota re-saves keep other sessions' checkpoints
  ([#45](https://github.com/alphastorm/omp-ninfer/issues/45),
  [#46](https://github.com/alphastorm/omp-ninfer/issues/46)). An independent four-model council
  and a remediation epoch reviewed the runtime delta
  ([dispositions](../releases/v0.7.4/review/runtime-ledger.json)).
- RTX 5090 `v0.6.8-qwen38-5090-beta.1` (image `f193b746`, server `72aa57dd`) passed its profile
  gates, the EXP-050 durability workload (stop `saved 1, nothing to save 3, refused 0`; all four
  stored sessions restored after a restart), EXP-051's publication barrier, and the fanout,
  warm-arrival, restore and multisession probes, all on the anonymously pulled published image.
  RTX 4090 `v0.6.6-qwen38-4090-beta.1` (package `cd9ab90f`, server `7a923c21`) passed all 15
  canonical native phases with the OMP 18.2.3 client.
- OMP 18.2.3 client, model, serving arguments and memory floors are unchanged from v0.7.3.
  Automatic checkpoints remain best effort; saving before eviction delays the admitting request;
  the multisession control recorded two root fallbacks among eight continuations/forks. The
  RTX 4090 workload evicted no checkpoint-tagged session, so save-before-evict is exercised on the
  RTX 5090 only.
- The published macOS arm64, Windows x64 and Linux x64 clients passed live inference against the
  new RTX 5090 image (Linux in **Ubuntu under WSL2**), and RTX 5090 host (2), macOS client (10),
  Windows client (5) and RTX 4090 native (7) passed **24 documented steps** on the published
  components, with pre-cut substitutions recorded and all hosts restored.
  [Documented routes](../releases/v0.7.4/acceptance/documented-routes.json).
- Eligibility: **RTX 5090 on Windows 11 + Docker Desktop/WSL2** and **RTX 4090 native Windows 11**.
  **RTX 3090 remains deferred**; its immutable v0.7.2 guide and manifest stay on OMP 18.0.9.

### v0.7.3 — OMP 18.2.3 client repin

- Status: superseded published exact-profile product. [Manifest](../releases/v0.7.3/manifest.json) ·
  [guide](https://github.com/alphastorm/omp-ninfer/blob/v0.7.3/docs/QUICKSTART.md) · [qualification](../releases/v0.7.3/qualification.json).
- Client-only change from OMP 18.0.9 to `omp-18.2.3-cross-platform-beta-1`, built from public
  source `5ade242de59ac0f4606a1158bf564410c96918d4`. The macOS arm64, Windows x64 and Linux x64
  archives and all three provider-free hosted qualification receipts are public; hosted proof
  and live inference are distinct, and both passed for these clients.
- Fresh live Linux-client proof ran in **Ubuntu under WSL2**, not on a separately qualified
  non-WSL Linux OS. RTX 5090 host (2), macOS client (10), Windows client (5), and RTX 4090 native
  (7) passed **24 documented steps** on frozen product source
  `096c8b889eef4bc89ee2dc316694b847bdf8a39d`, with pre-cut substitutions recorded and all
  hosts restored. [Documented routes](../releases/v0.7.3/acceptance/documented-routes.json).
- Eligibility: **RTX 5090 on Windows 11 + Docker Desktop/WSL2** and **RTX 4090 native Windows 11**.
  **RTX 3090 is deferred**, not qualified with OMP 18.2.3. Its immutable
  [v0.7.2 guide](https://github.com/alphastorm/omp-ninfer/blob/v0.7.2/docs/QUICKSTART.md) and
  [manifest](https://github.com/alphastorm/omp-ninfer/blob/v0.7.2/releases/v0.7.2/manifest.json)
  remain separately available with OMP 18.0.9; new-client qualification waits for its host’s return.
- Capability vocabulary uses OMP’s existing `durable-checkpoint`; the old
  `process-restart-continuation` name was rejected by the closed client schema. This fixes
  authority vocabulary, not runtime behavior; the verifier rejects unsupported names.
- RTX 5090 `v0.6.7-qwen38-5090-beta.1` and RTX 4090 `v0.6.5-qwen38-4090-beta.1` remain
  the exact v0.7.2 image/package bytes. Model, serving arguments and memory floors are unchanged.
  Runtime measurements are **carried v0.7.2 evidence, not fresh measurements**. Automatic
  checkpoints remain best effort; three unsaved predecessor sessions and two root fallbacks
  among eight continuations/forks remain disclosed limitations. No throughput gain is claimed.

### v0.7.2 historical public release (bounded checkpoint-backed restore reclaim)

- Status: published exact-profile product. Both changed components and their documented routes
  passed acceptance; unchanged client-platform and RTX 3090 qualification are explicitly carried.
  [Release notes](../releases/v0.7.2/NINFER_RELEASE_NOTES.md).
- Both mainline components target exact reviewed source
  `d125ffffd87ef38d9a221f9830e19dfa274ddd34`: RTX 5090 `v0.6.7-qwen38-5090-beta.1`,
  image `sha256:74667e7334e51bb8d5eca99c6ae5994fef8b9e727885c89eef0812cd2bb15c24`;
  RTX 4090 native `v0.6.5-qwen38-4090-beta.1`, package
  `b26643d735d58eafac33f1595c0588baf0e6682a69af73e8e82f96839f4b7646`.
- Restore can save and reclaim reproducible resident sessions when host-KV capacity is occupied,
  then retry with a fresh reader. Bounded progress and refusal before commit preserve the
  capacity/admission contract rather than promising that every save or restore succeeds.
- [EXP-047 `final_reviewed_candidate`](measurements/2026-09-17-restore-reclaim.json) restored
  both target 126K-token RTX 5090 sessions in 5.96 s and 23.57 s. The combined probe process
  reported `shutdown_saved=2`, `shutdown_refused=3`: three unsaved predecessor sessions remain
  a measured limitation, not a loss-free-shutdown result. Automatic checkpoints remain best
  effort. The extra multisession control recorded root fallback on 2 of 8 continuations/forks
  without server errors; a zero probe exit code is not proof of universal warm reuse. The final
  native RTX 4090 package passed 15 qualification phases.
- No public serving knobs or floors change: RTX 5090 keeps `qwen38-5090-v0.7.0`, configuration
  `762e6bf4…`, 16384 MiB host KV and a 28672 MiB runtime-host floor; RTX 4090 keeps 11264 MiB
  host KV, 24 host-state slots and its 32768 MiB floor. Scratch qualification settings are
  separate. RTX 3090, the model and `omp-18.0.9-cross-platform-beta-2` remain unchanged.
- The quickstart targets v0.7.2. RTX 5090 host/macOS/Windows and RTX 4090 native routes passed
  24 documented steps, with pre-cut clone substitutions recorded. Both host windows restored
  their incumbent state. Do not bypass the ready gate or relabel carried receipts as new runs.

### v0.7.1 public release (a reported save is a restorable save)

- Product release: `alphastorm/omp-ninfer@v0.7.1`, GitHub `Latest`. Published-component
  [composed acceptance](../releases/v0.7.1/acceptance/composed-external-installation.json) passed;
  the RTX 4090 route downloaded and installed the newly published component from its public URLs
  (7/7 blocks) and both RTX 5090 routes were re-run
  ([routes](../releases/v0.7.1/acceptance/documented-routes.json)).
- Fixes a durability defect on the RTX 4090 native lane. Restore materialises a continuation's KV
  into the host-KV pool, and the lane shipped 4096 MiB against the 5.02 GiB a 131,072-token session
  needs: an explicit checkpoint reported 4,834,325,255 B saved and the session answered HTTP 404
  after a graceful stop and restart. New component `v0.6.4-qwen38-4090-beta.1` ships an 11264 MiB
  pool, a declared `runtime_host.minimum_runtime_memory_mib` of 32,768, and an export that is
  refused when the configuration could not admit the checkpoint back
  ([requalification](../releases/v0.7.1/qualification/rtx4090.json)).
- Two ceiling-sized sessions on that lane now keep reuse (125,906 cached tokens in 1.97 s), both
  checkpoint (4.99 GB each), the graceful stop reports `saved 2, nothing to save 0, refused 0`, and
  both resume exactly in 5.63 s and 7.78 s.
- RTX 5090 component, image `5e3e1558` and deployment profile `qwen38-5090-v0.7.0` unchanged; its
  two-session restore boundary is the same bound and is now reported with a named reason
  ([EXP-043](measurements/2026-09-16-restore-bound-host-kv-pool.json)).
- Support boundary unchanged: prerelease, no SLA, one owner-operated machine per lane, one active
  request per qualified profile, no silent cloud fallback.

### v0.7.0 public release (two long sessions keep their reuse)

- Product release: `alphastorm/omp-ninfer@v0.7.0`, superseded by v0.7.1. Published-component
  [composed acceptance](../releases/v0.7.0/acceptance/composed-external-installation.json)
  passed; both RTX 5090 documented routes were re-run on the new serving configuration
  ([routes](../releases/v0.7.0/acceptance/documented-routes.json)).
- No component, image, model, client, or KV dtype changed from `v0.6.9`; the RTX 5090 serving
  configuration did. Deployment profile `qwen38-5090-v0.7.0`, configuration identity
  `762e6bf4…` (was `5eb8a557…` from v0.6.2 through v0.6.10), Host KV pool 8 GiB to 16 GiB.
  Checkpoints written under the previous identity do not carry across.
- Two sessions at the 131,072-token ceiling keep prefix reuse: 0 of 8 continuations and forks
  lost, each reusing about 125,900 cached tokens in 1.6-3.5 s, against 4 of 4 lost to a 58 s root
  re-prefill on the shipped pool. Entering the steady state from an occupied pool costs one
  re-prefill per session, once
  ([EXP-041](measurements/2026-09-16-two-long-session-capacity.json)).
- The lane was requalified on the new configuration rather than carried
  ([receipt](../releases/v0.7.0/qualification/rtx5090.json)): exact 130,048-token retrieval at
  2,203.0 tok/s, 2,048-token decode at 133.03 tok/s wall, the agent protocol across a restart,
  hot sibling forks at two template sizes before and after a restart, warm arrival in both
  orders, and a 4.51 GB checkpoint restored in 3.5-3.7 s. VRAM 28,144 MiB.
- New host requirement: the profile declares `runtime_host.minimum_runtime_memory_mib` 28,672
  and `examples/manual-tunnel/start-ninfer.sh` refuses a host that cannot back the pool, naming
  the `.wslconfig` remedy. The same configuration in a 24 GiB WSL utility VM is OOM-killed
  mid-request (container exit 137). A host that cannot meet the floor runs `v0.6.10`.
- Both 8-bit KV dtypes fix the same reuse loss and were rejected on quality, re-scored on one
  runtime against the private role corpus: fp8 and int8 each drop the redaction control pass
  rate from 0.750 to 0.625 and add a secret leak; int8 also adds unsupported claims and critical
  misses. fp8 remains the lever to revisit if an artifact closes the grounding gap.
- Stated boundary, not a passing gate: with two sessions at the ceiling both checkpoint
  (9.24 GB each) and a graceful stop saves both, but after a restart one of the two is declined -
  `the engine did not accept the checkpointed continuation` - and re-prefills from its
  transcript. Sessions below the ceiling are unaffected. On the RTX 4090 native lane the same
  workload loses every continuation and its automatic checkpoints are refused while both sessions
  are live; that pool change and the restore-admission work are follow-ups.
- Support boundary unchanged: prerelease, no SLA, one owner-operated machine per lane, one active
  request per qualified profile, no silent cloud fallback.

### v0.6.10 public release (the documented route refuses a launch the engine cannot stage)

- Product release: `alphastorm/omp-ninfer@v0.6.10`, superseded by v0.7.0. Published-component
  [composed acceptance](../releases/v0.6.10/acceptance/composed-external-installation.json)
  passed; both RTX 5090 documented routes were re-run
  ([routes](../releases/v0.6.10/acceptance/documented-routes.json)).
- No component, model, client, or serving configuration changed from `v0.6.9`, so no lane
  requalification was required: RTX 5090 `v0.6.5-qwen38-5090-beta.1` (image
  `sha256:5e3e1558…`), RTX 4090 native `v0.6.3-qwen38-4090-beta.1`, and the RTX 3090 component
  all stand under their v0.6.9 identities and receipts.
- `examples/manual-tunnel/start-ninfer.sh` proves the route's bind mounts inside a throwaway
  container before loading the 18 GB artifact and refuses a route the engine has staged
  incompletely. Docker Desktop stages those mounts once, at creation, so after the WSL distro
  holding them restarts - which every reboot does - an existing container either refuses to start
  (`not a directory`, exit `127` with `RestartCount 0`) or starts with empty mounts until the
  server rejects its own empty `--api-key` and a restart policy loops on it.
- Recovery on this route is recreation, not `docker start`: `stop-ninfer.sh` then the same
  `start-ninfer.sh`, which the durable store makes a continuation. Both signatures and the
  recovery are in [troubleshooting](TROUBLESHOOTING.md#the-container-exists-but-will-not-start-after-a-host-reboot).
- Acceptance on 2026-09-16: documented host route 2/2 blocks
  ([receipt](measurements/2026-09-16-rtx5090-v0610-host-route-run.json)) and the macOS client
  route 10/10 blocks from an isolated HOME
  ([receipt](measurements/2026-09-16-rtx5090-v0610-macos-route-run.json)) - pinned client
  18.0.9, tool turn, image input, nonce resume, the same nonce after a container restart, and an
  authenticated request refused with the tunnel closed. The Windows client and RTX 4090 native
  routes carry explicitly attributed v0.6.9 evidence; their blocks are byte-identical.
- Field evidence for the class: [EXP-040](measurements/2026-09-16-lane-reboot-survivability.json)
  records the owner appliance's 26 h 51 min outage, four authorised reboots recovering the lane
  unattended (282 s, 646 s, 442 s, 158 s), and the first receipt of the RTX 4090 native lane's
  documented post-reboot start with its checkpointed session resuming exactly.

### v0.6.9 public release (Qwen tool-parser semantic port)

- Product release: `alphastorm/omp-ninfer@v0.6.9`, superseded by v0.6.10. Published-component
  [composed acceptance](../releases/v0.6.9/acceptance/composed-external-installation.json) passed.
- Published components: RTX 5090 `v0.6.5-qwen38-5090-beta.1`, image
  `sha256:5e3e15581cb44a2dff5e1be0c64cad206f3048e9f01c98b04ef13f61195a9bb8`; RTX 4090
  native `v0.6.3-qwen38-4090-beta.1`. Both build from reviewed source
  `696e78c7b4e3ac28ffcffafc73acc1496e65ef03`.
- Independently implemented semantics from upstream `3b50962b` / `0c5d570c`, not a wholesale
  serve-adapter rebase: supported scalar unions, case-insensitive booleans, precise numeric
  lexemes and mathematically integral values, duplicate parameters, balanced embedded markup.
  Custom raw input, history, opaque IDs, and stream ownership are preserved. Review remediation
  prevents malformed-region rescans and recursive union traversal; bytewise regressions and an
  8,192-deep union case pass.
- The model, OMP client, RTX 3090 component, and serving settings are unchanged. The RTX 5090
  public profile stays `qwen38-5090-v0.6.3` / configuration `622ab621`; candidate lifecycle
  qualification uses `qwen38-5090-v0.6.2` / `5eb8a557`, unchanged. These identities are not
  interchangeable evidence of route acceptance.
- Lane qualification on 2026-09-13 ([5090](../releases/v0.6.9/qualification/rtx5090.json) ·
  [4090](../releases/v0.6.9/qualification/rtx4090.json)): exact 130,048-token retrieval on
  each; 5090 prefill 2,193.3 tok/s and decode 134.87 tok/s wall; 4090 retrieval 91.2377 s,
  C1 decode 153.464 tok/s at 87.58865% MTP acceptance, 15/15 native phases, saved and
  never-published sessions restored across managed stop/flush, graceful rollback with the
  `68a0722f` predecessor in both directions.
- Build verification: appliance focused suites 13/13, Windows parser/wire suites 4/4; Blackwell
  CI 95 passed, 7 skipped, 0 failed out of 102 registered. See the
  [release notes](../releases/v0.6.9/NINFER_RELEASE_NOTES.md) for the complete measurement
  boundary and upgrade intent.
- RTX 4090 public-URL acceptance passed
  ([receipt](../releases/v0.6.9/acceptance/rtx4090-public-install.json)): downloaded installer
  accepted the exact already-installed bytes, changed no lifecycle pointers, and requested no
  runtime start; authenticated status 200, anonymous status 401, completion marker accepted;
  stopped state and 450 W restored. This does not claim a fresh install. The published RTX
  5090 image was pulled with an empty Docker configuration and its binary hash matched
  `b8a0a2c3`. Its separate public-profile run retrieved 130,048 tokens exactly at 2,153.6 tok/s
  and decoded at 133.76 tok/s wall. Documented host 2/2 and macOS 10/10 blocks passed
  ([routes](../releases/v0.6.9/acceptance/documented-routes.json)).

### v0.6.8 public release (both mainline lanes on one runtime, and a fork bug fixed)

- Product release: `alphastorm/omp-ninfer@v0.6.8`, superseded by v0.6.9. Both mainline runtime
  components advance to source `68a0722f`: RTX 5090 `v0.6.4-qwen38-5090-beta.1` (image
  `d346174a…`), RTX 4090 native `v0.6.2-qwen38-4090-beta.1` - v0.6.3 plus the live-sibling
  entitlement fix (ninfer#43), the GDN gating launcher partition and its review remediation;
  deployment profile `qwen38-5090-v0.6.3` and configuration `622ab621` unchanged; the RTX 3090
  component and the client unchanged.
- Lane qualification on 2026-09-13 ([5090](../releases/v0.6.8/qualification/rtx5090.json) ·
  [4090](../releases/v0.6.8/qualification/rtx4090.json)): every 5090 gate within noise of v0.6.7
  and the live sibling at 200; 15/15 orchestrated phases on the 4090 lane host; full 102-test suite
  on an ephemeral sm_120a GPU. The 4090 C1 fixture's shift is bisected and explained (EXP-037).
- Route acceptance on 2026-09-13 ([receipt](../releases/v0.6.8/acceptance/documented-routes.json) ·
  [composed](../releases/v0.6.8/acceptance/composed-external-installation.json)): the published
  image by digest on the documented host route, profile gates through the documented tunnel, macOS
  client route 10 of 10, the RTX 4090 component accepted from its public URLs through the
  documented installer; Windows client route carried with reasons.
- Review: two councils on frozen subjects; two P2 findings on the GDN capacity contract closed
  by `68a0722f` before the cut; the strong critic's selector resolves again.
- Upgrade: RTX 5090 - re-clone the tag and rerun the inference-host start block; RTX 4090 -
  install the new component with its `Install-Release.ps1`; sessions and checkpoints carry.

### v0.6.7 public release (the RTX 5090 runtime takes the upstream engine work)

- Product release: `alphastorm/omp-ninfer@v0.6.7` (superseded by v0.6.8). The RTX 5090 runtime component
  advances to `v0.6.3-qwen38-5090-beta.1` (source `8818b88b`, image `fc244576…`): the mainline
  runtime plus a selective backport of 18 upstream commits and one downstream adaptation; deployment
  profile `qwen38-5090-v0.6.3` and configuration `622ab621` unchanged; native components and the
  client unchanged.
- Lane qualification on 2026-09-13 ([receipt](../releases/v0.6.7/qualification/rtx5090.json)): every
  gate within noise of v0.6.2; full 102-test suite on an ephemeral sm_120a GPU.
- Route acceptance on 2026-09-13 ([receipt](../releases/v0.6.7/acceptance/documented-routes.json) ·
  [composed](../releases/v0.6.7/acceptance/composed-external-installation.json)): the published image
  by digest on the documented host route, profile gates through the documented tunnel, macOS client
  route 10 of 10; Windows client and RTX 4090 routes carried with reasons.
- Review: one full council on the frozen subject; the cross-family supplement completed with zero
  findings; the strong critic is recorded missing (harness selector regression) - see the release notes.
- Upgrade: re-clone the tag and rerun the inference-host start block; sessions and checkpoints carry.

### v0.6.6 public release (the pinned client stays on its channel)

- Product release: `alphastorm/omp-ninfer@v0.6.6` (superseded by v0.6.7). No component changed; the
  config every documented route installs turns the pinned client's startup update check off, so
  it no longer advertises an out-of-channel `omp update` (#18, EXP-034).
- Component bytes, deployment profile `qwen38-5090-v0.6.3` and configuration `622ab621...` are
  byte-identical to v0.6.3.
- Route acceptance on 2026-09-12 ([receipt](../releases/v0.6.6/acceptance/documented-routes.json) ·
  [composed](../releases/v0.6.6/acceptance/composed-external-installation.json)): the macOS route
  10 of 10 from an isolated HOME, the native Windows client route 5 of 5, the RTX 4090 native
  route 7 of 7, each reading `startup.checkUpdate` back from the client its own route installed,
  and each fail-closed check still failing its outage request.
- Correction of record: v0.6.5's receipts claimed the appliance's production lane had been
  restored after that window; it had been stopped for a route window with its restart policy
  pinned off and stayed down through the v0.6.5 cut. No v0.6.5 measurement is affected. See
  [the v0.6.6 qualification receipt](../docs/measurements/2026-09-12-client-channel-contract-qualification.json).
- Nothing to reinstall; re-clone the tag and rerun the config install step.

### v0.6.5 public release (the macOS route, as a stranger runs it)

- Product release: `alphastorm/omp-ninfer@v0.6.5` (superseded by v0.6.6). No component changed; the
  quickstart's primary macOS route runs from its own blocks on a Mac with every outcome decided
  by the shell, so every documented route is covered by the runner (EXP-033).
- Component bytes, deployment profile `qwen38-5090-v0.6.3` and configuration `622ab621...` are
  byte-identical to v0.6.3; the three Windows routes carry their v0.6.4 acceptance by hash.
- Route acceptance on 2026-09-12 ([receipt](../releases/v0.6.5/acceptance/documented-routes.json) ·
  [composed](../releases/v0.6.5/acceptance/composed-external-installation.json)): client install
  from the public URL, tunnel, key, provider, fail-closed configuration, tool, Vision, resume, a
  server restart from the Mac with the session continued, fail-closed with the tunnel stopped -
  10 of 10 steps.
- Three documentation defects fixed at source (the key copy and restart blocks against a Windows
  OpenSSH destination; an interactive acceptance no runner could score) and three runner defects
  (a backgrounded block ending the run early as a pass, an inherited ERR trap, a tunnel whose
  exec'd `ssh` outlived its wrapper), each a regression test.
- Nothing to reinstall; re-clone the tag for the corrected blocks.

### v0.6.4 public release (the documented routes, as a stranger runs them)

- Product release: `alphastorm/omp-ninfer@v0.6.4` (superseded by v0.6.5). No component changed; every
  documented Windows route runs from its own quickstart blocks on a stock host, and a clone
  yields the recorded bytes on every platform (EXP-032).
- Component bytes (RTX 5090 image `a62dd5b8...`, RTX 4090 `v0.6.1-qwen38-4090-beta.1`, RTX 3090
  `v0.2.5-qwen38-3090-beta.1`, the model, the OMP client), deployment profile
  `qwen38-5090-v0.6.3` and configuration `622ab621...` are byte-identical to v0.6.3.
- Route acceptance on 2026-09-11 ([receipt](../releases/v0.6.4/acceptance/documented-routes.json) ·
  [composed](../releases/v0.6.4/acceptance/composed-external-installation.json)): RTX 4090 native
  from an uninstalled host through acceptance, twice (first install with the 18 GB artifact from
  Hugging Face, then the rerun path); RTX 5090 host and client halves including Vision and the
  fail-closed check.
- Six documentation defects fixed at source: Windows' Restricted execution policy, the Store's
  `python3` shortcut, `core.autocrlf` rewriting the hash chain, .NET 5 APIs in Windows
  PowerShell, a menu block run as a sequence, provider blocks opening the interactive session.
- Re-clone the tag if an earlier clone was made with `core.autocrlf=true`; installed lanes and
  sessions are unaffected.

### v0.6.3 public release (the documented route is durable)

- Product release: `alphastorm/omp-ninfer@v0.6.3` (superseded by v0.6.4). The documented RTX 5090
  container route mounts a durable session store, and the identity its server reports is the
  identity of the configuration it runs (EXP-031).
- No component changed. The RTX 5090 runtime `v0.6.2-qwen38-5090-beta.1` (image `a62dd5b8...`,
  binary `6ab904d7...`), the RTX 4090 component `v0.6.1-qwen38-4090-beta.1`, the RTX 3090
  component `v0.2.5-qwen38-3090-beta.1`, the model and the OMP client are byte-identical to
  v0.6.2 and carry their receipts by hash.
- Deployment profile `qwen38-5090-v0.6.3` (configuration `622ab621...`): the v0.4.8 tuning plus
  the session store the published route now mounts at `/checkpoints`, under the repository's
  io_uring seccomp profile.
- What the predecessor route did instead, measured on the same host and bytes: `POST
  /v1/ninfer/checkpoints` answered 404, a continuation after a container restart answered
  `previous_response_not_found`, and the server reported configuration `5eb8a557` - the identity
  of a checkpointed configuration it was not running. Its host-network bind was also unreachable
  from both Windows and the WSL2 distro.
- Route acceptance on 2026-09-11 from a clean clone
  ([route receipt](../releases/v0.6.3/acceptance/rtx5090-public-route.json) ·
  [composed](../releases/v0.6.3/acceptance/composed-external-installation.json)): explicit save
  302 MB in 1.3 s, full container stop with the store intact and operator-owned, ready again in
  25.5 s, continuation exact in 1.17 s with 122 cached input tokens, 5.2 GB restored in 3.9 s and
  3.7 s, flipped payload byte refused, anonymous status 401, host restored.
- Upgrading from v0.6.2: stop the old container and start the route with `--checkpoint-dir`.
  Sessions on the old route were never saved, so there is nothing to migrate.

### v0.6.2 public release (three cards, one runtime tree)

- Product release: `alphastorm/omp-ninfer@v0.6.2` (superseded by v0.6.3). The RTX 5090 container lane
  moves onto the mainline runtime, so all three lanes are built from one commit (EXP-030).
- RTX 5090 runtime component `ninfer@v0.6.2-qwen38-5090-beta.1` (runtime fork `63f28c95`,
  archive `05aa9c4b...`, 319,416,469 bytes, server binary `6ab904d7...`, image `a62dd5b8...`),
  deployment profile `qwen38-5090-v0.6.2` (configuration `5eb8a557...`): the v0.4.8 argument set
  unchanged - BF16 KV, MTP3, prefill chunk 1,024, 131,072-token context, four device-state
  slots, 24 host-state slots, eight private continuations. Qualified on the owner appliance
  7/7 gates ([receipt](../releases/v0.6.2/qualification/rtx5090.json), EXP-030), then every gate
  a published artifact can answer re-run against the anonymously pulled image.
- The RTX 4090 component `v0.6.1-qwen38-4090-beta.1`, the RTX 3090 component
  `v0.2.5-qwen38-3090-beta.1`, their profiles, and the OMP client are unchanged from v0.6.1 and
  carry by hash. The RTX 3090 mainline candidate ships separately when its host returns.
- Composed external-installation acceptance on 2026-09-11 from the published URLs
  ([receipt](../releases/v0.6.2/acceptance/composed-external-installation.json)): all four RTX
  5090 assets downloaded anonymously and hashed exactly, the closed checksum set matched, the
  image pulled anonymously by digest with an empty credential store, and the lane's own
  acceptance ([receipt](../releases/v0.6.2/acceptance/rtx5090-public-image.json)) matched the
  served identity, refused anonymous status (401), completed exactly, held the lane's gates on
  the published bytes, and restored the host.
- Numbers are within run-to-run noise of v0.5.1: 2,169.9 tok/s prefill at 130,048 tokens,
  132.53 tok/s decode, a 5.2 GB session restored in 3.6-4.0 s, 8/8 sibling forks on the shared
  anchor across a verified restart.
- Known limitations are v0.6.1's, unchanged. Sessions checkpointed under the v0.5.1 runtime
  replay once from the OMP transcript on this upgrade: checkpoints bind the runtime fingerprint.

### v0.6.1 public release (a managed stop saves your session)

- Product release: `alphastorm/omp-ninfer@v0.6.1` (superseded by v0.6.2). A managed stop of the RTX
  4090 native lane now reaches the server's graceful shutdown (EXP-028, EXP-029).
- RTX 4090 native component `ninfer@v0.6.1-qwen38-4090-beta.1` (runtime fork `63f28c95`,
  package `4390a8cb...`, 573,795,974 bytes, configuration `a938aaa1...`, server binary
  `39490a44...`): the same engine and profile as v0.6.0 with the manager-signalled stop, the
  per-release capability record, the shutdown report, and the fail-closed controller. Qualified
  on the owner rig through the lane's own lifecycle tool, 15/15 phases and 103/103 registered
  tests, after two rounds of independent focused review
  ([receipt](../releases/v0.6.1/qualification/rtx4090.json), EXP-029).
- RTX 5090 runtime `v0.5.1-qwen38-5090-beta.1`, deployment profile `qwen38-5090-v0.5.1`, the
  RTX 3090 component `v0.2.5-qwen38-3090-beta.1`, and the OMP client are unchanged from v0.6.0
  and carry by hash. The RTX 3090 mainline candidate ships separately when its host returns.
- Composed external-installation acceptance on 2026-09-10 from the published URLs
  ([receipt](../releases/v0.6.1/acceptance/composed-external-installation.json)): all ten RTX
  4090 assets downloaded anonymously and hashed exactly; the lane's public-URL install
  acceptance ([receipt](../releases/v0.6.1/acceptance/rtx4090-public-install.json)) had the
  downloaded installer accept the installed release as the exact qualified bytes, matched the
  served identity, refused anonymous status (401), completed, and restored the host.
- Known limitation, RTX 4090: a crash, a power loss, or a stop whose graceful wait expires still
  loses what was never published; the stop receipt records which happened. The RTX 3090 lane
  keeps the v0.2.5 behaviour - a managed stop terminates - until its mainline candidate ships.
- A rollback to v0.6.0 is stopped by termination as before: the capability lives in each
  release's record, and the shared controller passes the new flags only to a release that
  declares them. Do not delete `release/v0.2.0-beta.1-final` from origin; the tag gate reads
  pinned client receipts from it.

### v0.6.0 public release (RTX 4090 on the mainline runtime)

- Product release: `alphastorm/omp-ninfer@v0.6.0` (superseded by v0.6.1). The RTX 4090 native lane
  moves off its divergent `v0.2.x` branch onto the mainline runtime (EXP-025 to EXP-027).
- RTX 4090 native component `ninfer@v0.6.0-qwen38-4090-beta.1` (runtime fork `075d442e`,
  package `da343d64...`, 573,714,539 bytes, configuration `5ee3fb71...`, server binary
  `b3f9374f...`): the mainline runtime built for Ada with the Windows platform code, replacing
  the divergent `v0.2.x` lane branch. Qualified on the owner rig through the lane's own
  lifecycle tool, 15/15 phases, and 101/101 registered tests with the artifact exported
  ([receipt](../releases/v0.6.0/qualification/rtx4090.json), EXP-027).
- RTX 5090 runtime `v0.5.1-qwen38-5090-beta.1`, deployment profile `qwen38-5090-v0.5.1`, and
  the OMP client are unchanged and carry by hash. The RTX 3090 lane stays on
  `v0.2.5-qwen38-3090-beta.1`: its host is unavailable until about 2026-09-21, so its mainline
  candidate is neither built nor cut here. Precedent for a single-lane release: v0.4.2 (RTX
  4090 alone) and v0.4.5 (RTX 3090 alone).
- Composed external-installation acceptance on 2026-09-10 from the published URLs
  ([receipt](../releases/v0.6.0/acceptance/composed-external-installation.json)): all ten RTX
  4090 assets downloaded anonymously and hashed exactly; the lane's public-URL install
  acceptance ([receipt](../releases/v0.6.0/acceptance/rtx4090-public-install.json)) had the
  downloaded installer accept the installed release as the exact qualified bytes, matched the
  served identity, refused anonymous status (401), completed, and restored the host; the RTX
  5090 lane's served identity was re-read live and every RTX 5090 and RTX 3090 asset URL
  answers.
- Known limitation carried on both native lanes: a managed stop on Windows terminates the
  server, so a session that was never published - automatically above 32,768 frontier tokens,
  or explicitly through `POST /v1/ninfer/checkpoints` - does not survive a deliberate stop.

### v0.5.1 public release (warm arrival across a restart)

- Product release: `alphastorm/omp-ninfer@v0.5.1` (superseded by v0.6.0). The second v0.5 deliverable
  on the RTX 5090: a checkpointed template arrives warm across a restart (EXP-022 to EXP-024).
  - RTX 5090 runtime component
    [`ninfer@v0.5.1-qwen38-5090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.5.1-qwen38-5090-beta.1)
    (source `d956e6d6`, archive `c0189387...`, SBOM `9f965373...`,
    [source archive](https://github.com/alphastorm/ninfer/releases/tag/v0.5.1-qwen38-5090-source.1)
    `4359c814...`), runtime image `ghcr.io/alphastorm/ninfer-runtime@sha256:12ef2d9e...` from the
    [runtime receipt release](https://github.com/alphastorm/ninfer/releases/tag/v0.5.1-qwen38-5090-runtime-beta.1);
    the binaries inside the published image measure byte-identical to the qualified candidate
    (`71edc2f6`). Deployment profile `qwen38-5090-v0.5.1` (configuration `efacac23...`) keeps the
    `qwen38-5090-v0.4.8` context-cache arguments.
  - RTX 4090 `ninfer@v0.2.3-qwen38-4090-durable.1` and RTX 3090 `ninfer@v0.2.5-qwen38-3090-beta.1`
    are byte-identical to v0.5.0; their receipts and public-URL install acceptances carry by hash.
- RTX 5090 requalified on 2026-09-08 through the lifecycle tool from the published image: exact
  130,048-token retrieval at 2,180 tok/s, 138.2 decode tok/s, agent protocol with no
  resurrection, 4/4 fanout forks on the anchor path at 57.9K and 67.7K in-process and again after
  a verified restart, warm arrival in both post-restart orders, 5.2 GB restore in 3.8-4.4 s and a
  tampered payload refused ([receipt](../releases/v0.5.1/qualification/rtx5090.json)).
- Composed external-installation acceptance on 2026-09-08 from the published URLs: anonymous pull
  by digest, lifecycle launch bound to the manifest identities, anonymous status refused (401),
  identity re-read, one authenticated completion
  ([receipt](../releases/v0.5.1/acceptance/composed-external-installation.json)); the five RTX 5090
  assets and the runtime-image receipt downloaded anonymously and hashed exactly, and every native
  asset URL answers.
- Correction carried in this release: through v0.5.0 the compatibility authority's native
  variant rows still named the v0.2.2/v0.2.0 components (and a 65,536-token RTX 3090 ceiling), the
  root profiles' `--binary-sha256`/`--config-sha256` launch arguments named the v0.4.3 runtime,
  the qualification summary's runtime identity carried a stale upstream commit and source-archive
  hash, and the RTX 5090 receipt URLs pinned a commit that never contained them. The manifests
  themselves were exact; the derived records had drifted. v0.5.1 rebinds every derived record
  from the manifest and `scripts/verify_release.py` now refuses a ready release whose derived
  records disagree with it, and (with `--check-pins`) whose pinned URLs do not serve their
  recorded bytes.
- The owner's appliance promotes to `qwen38-5090-v0.5.1` through its own gate after the product
  release.

### v0.5.0 public release (sessions leave the machine)

- Product release: `alphastorm/omp-ninfer@v0.5.0`, GitHub `Latest`. The first v0.5 deliverable
  (EXP-018): origin-authenticated checkpoints on every lane and verified replication out and
  back, each native lane requalified on its own rig on 2026-09-05:
  - RTX 4090: `ninfer@v0.2.3-qwen38-4090-durable.1` (qualified head `e186e04e`, packaging
    `ccdac145`), origin-authenticated checkpoint manifests, qualified on the owner rig
    ([receipt](../releases/v0.5.0/qualification/rtx4090.json)).
  - RTX 3090: `ninfer@v0.2.5-qwen38-3090-beta.1` (commit `9719ea09`), origin-authenticated
    checkpoint manifests, 14/14 orchestrator phases
    ([receipt](../releases/v0.5.0/qualification/rtx3090.json)).
  - RTX 5090 runtime, profile `qwen38-5090-v0.4.8`, and the OMP client are unchanged.
- Replication proof on all three lanes with `scripts/sync_probe.py`
  ([5090](measurements/2026-09-05-sync-probe-rtx5090.json) ·
  [4090](measurements/2026-09-05-sync-probe-rtx4090.json) ·
  [3090](measurements/2026-09-05-sync-probe-rtx3090.json)).
- Composed external-installation acceptance rerun on 2026-09-05 from the published component URLs
  ([receipt](../releases/v0.5.0/acceptance/composed-external-installation.json)) with native
  public-URL install acceptances on the
  [RTX 3090](../releases/v0.5.0/acceptance/rtx3090-public-install.json) and
  [RTX 4090](../releases/v0.5.0/acceptance/rtx4090-public-install.json).

### v0.4.9 public release (native-lane restore path fixed; superseded by v0.5.0)

- Product release: `alphastorm/omp-ninfer@v0.4.9`, GitHub `Latest`. The checkpoint restore path on
  both native Windows lanes is fixed at source (EXP-017,
  [ninfer#36](https://github.com/alphastorm/ninfer/issues/36)) and each lane requalified its exact
  release binary on its own rig on 2026-09-05:
  - RTX 4090: `ninfer@v0.2.2-qwen38-4090-durable.1` (qualified head `9834bf58`, packaging
    `e16fa354`, package `d6f162cb...`), qualified on the owner rig with the post-restart
    continuation of the 102,060-token session in 9.5 s (225.6 s on v0.2.1)
    ([receipt](../releases/v0.4.9/qualification/rtx4090.json)).
  - RTX 3090: `ninfer@v0.2.4-qwen38-3090-beta.1` (commit `cd06e782`, package `e4fbbfca...`),
    14/14 orchestrator phases ([receipt](../releases/v0.4.9/qualification/rtx3090.json)).
  - RTX 5090 runtime, profile `qwen38-5090-v0.4.8`, and the OMP client are unchanged.
- Restore probe, shipped versus candidate on the same sessions: RTX 4090 146.6 s / 133.4 s ->
  5.6 s / 5.6 s ([shipped](measurements/2026-09-05-restore-probe-rtx4090-v0.2.1.json) ·
  [candidate](measurements/2026-09-05-restore-probe-rtx4090-candidate.json)); RTX 3090
  91.8 s / 92.2 s -> 10.8 s / 10.7 s ([shipped](measurements/2026-09-05-restore-probe-rtx3090.json) ·
  [candidate](measurements/2026-09-05-restore-probe-rtx3090-candidate.json)).
- Composed external-installation acceptance rerun on 2026-09-05 from the published component URLs
  ([receipt](../releases/v0.4.9/acceptance/composed-external-installation.json)) with native
  public-URL install acceptances on the
  [RTX 3090](../releases/v0.4.9/acceptance/rtx3090-public-install.json) and
  [RTX 4090](../releases/v0.4.9/acceptance/rtx4090-public-install.json).

### v0.4.8 public release (requalified lane configurations; superseded by v0.4.9)

- Product release: `alphastorm/omp-ninfer@v0.4.8`, GitHub `Latest`. Each lane ships on its own
  best measured configuration, requalified on its own rig on 2026-09-05 and accepted from the
  published URLs:
  - RTX 5090: same runtime component (`v0.4.5-qwen38-5090-beta.1`, image `876c7809...`) under
    the new deployment profile `qwen38-5090-v0.4.8` (configuration `95765a38...`:
    `--max-private-continuations 8 --device-state-slots 4 --host-state-slots 24`, so sibling forks
    of a stored template keep the shared base anchor) - measured through the lifecycle tool
    ([receipt](../releases/v0.4.8/qualification/rtx5090.json)).
  - RTX 4090: [`ninfer@v0.2.1-qwen38-4090-durable.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.2.1-qwen38-4090-durable.1)
    (commit `b9c4636b`, package `1c66f7d5...`), prefill chunk 2,048
    ([receipt](../releases/v0.4.8/qualification/rtx4090.json)).
  - RTX 3090: [`ninfer@v0.2.3-qwen38-3090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.2.3-qwen38-3090-beta.1)
    (commit `2ce6c9dc`, package `96c9c37f...`), 131,072-token context
    ([receipt](../releases/v0.4.8/qualification/rtx3090.json)).
- Composed external-installation acceptance rerun on 2026-09-05
  ([receipt](../releases/v0.4.8/acceptance/composed-external-installation.json)) with native
  public-URL install acceptances on the
  [RTX 3090](../releases/v0.4.8/acceptance/rtx3090-public-install.json) and
  [RTX 4090](../releases/v0.4.8/acceptance/rtx4090-public-install.json), driven by
  [`scripts/hosts/accept-native-public-install.ps1`](../scripts/hosts/accept-native-public-install.ps1).

### v0.4.7 public release (corrects v0.4.6 asset URLs)

- Product release: `alphastorm/omp-ninfer@v0.4.7`, GitHub `Latest`. Identical components to
  v0.4.6; the v0.4.6 manifest bound product-versioned runtime asset names that 404 (tags are
  immutable, so the correction ships as a new release).

### v0.4.6 public release (superseded)

- Product release: `alphastorm/omp-ninfer@v0.4.6`, GitHub `Latest`.
- The RTX 5090 durable container moves to
  [`ninfer@v0.4.5-qwen38-5090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.4.5-qwen38-5090-beta.1)
  (image digest `876c7809...`): checkpoint manifest ORIGIN authentication (closes
  [ninfer#32](https://github.com/alphastorm/ninfer/issues/32)) - every save publishes an HMAC
  tag keyed outside the checkpoint root, loads verify before trusting manifest content, and
  `--session-checkpoint-require-origin-auth` is the strict posture for future NAS/S3 import
  (council CRS-origin-auth). Rollback-safe additive design: prior binaries read the same store.
  4090/3090 components rebound unchanged.

### v0.4.5 public release

- Product release: `alphastorm/omp-ninfer@v0.4.5`, GitHub `Latest`.
- The RTX 3090 native Windows lane joins the durable train at
  [`ninfer@v0.2.2-qwen38-3090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.2.2-qwen38-3090-beta.1):
  buffered checkpoint export off the engine lock, every-turn automatic saves with sustained-idle
  debounce and redundant-frontier skip, explicit `POST /v1/ninfer/checkpoints`, lineage-aware
  lazy-restore freshness guard, idempotent exact-endpoint restore, and constant-time
  session-ownership comparisons (council CRS-durable-3090, 14/14 rig qualification: 90.0 tok/s
  at 93.4% MTP under 300 W, 310 MB durable restart with exact recall). 5090/4090 components
  rebound unchanged.

### v0.4.4 public release

- Product release: `alphastorm/omp-ninfer@v0.4.4`, GitHub `Latest`.
- The RTX 5090 durable container moves to
  [`ninfer@v0.4.4-qwen38-5090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.4.4-qwen38-5090-beta.1)
  (image digest `546bb6a8...`): checkpoint export decoupled from the engine through a bounded
  buffered writer (fail-before-publication preserved), automatic saves debounced to
  sustained-idle with a redundant-frontier skip, and lazy restore repairing partially resident
  sessions (council CR-20260831-ckptdecouple). Warm follow-up during checkpoint traffic
  15.26 s → 0.91 s; explicit save 31.6 s → 13.8 s; four fanout branches 0.90-1.01 s with
  automatic saves at defaults. 4090/3090 components rebound unchanged.

### v0.4.3 public release

- Product release: `alphastorm/omp-ninfer@v0.4.3`, GitHub `Latest`.
- The RTX 5090 durable container moves to
  [`ninfer@v0.4.3-qwen38-5090-beta.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.4.3-qwen38-5090-beta.2)
  (image digest `f66708f5...`): same-lane agent fanout through private long anchors,
  checkpoint-import integrity (streamed re-hash, fail-closed coverage, corrupt-generation
  quarantine), symlink-refusing export writes, constant-time credential equality, an explicit
  compute-to-transfer export fence, and the session-isolation set proven on the 4090 durable
  train (council CR-20260831-fanout43). 4090/3090 components rebound unchanged.

### v0.4.2 public release

- Product release: `alphastorm/omp-ninfer@v0.4.2`, GitHub `Latest`.
- The RTX 4090 native Windows lane moves to the durable v0.2 package
  ([`ninfer@v0.2.0-qwen38-4090-durable.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.2.0-qwen38-4090-durable.1)):
  the durable-train rebase (council CR-20260831-durable4090), the ninfer#28 pinned-client
  status fix, and five upstream ports. Requalified on the owner rig; the pinned client now
  cold-starts on every lane. 5090/3090 components rebound unchanged.

### v0.4.1 public release

- Product release: `alphastorm/omp-ninfer@v0.4.1`, GitHub `Latest`.
- The RTX 5090 durable container moves to
  [`ninfer@v0.4.1-qwen38-5090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.4.1-qwen38-5090-beta.1)
  (image digest `ce3cd215...`): health-gated checkpoint quota transition, post-publish
  reclamation that never fails an acknowledged save, and named skip reasons in server logs
  (council CR-20260831-v041delta). 4090/3090 components rebound unchanged.
- Release bytes were built in the pinned CI container on the owner appliance after a RunPod
  SECURE allocation outage; the route is documented in the component-release receipt.

### v0.4.0 public release

- Product release: `alphastorm/omp-ninfer@v0.4.0`, GitHub `Latest`.
- The RTX 5090 container lane moves to a new durable runtime image
  ([`ninfer@v0.4.0-qwen38-5090-beta.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.4.0-qwen38-5090-beta.1),
  image digest `8de5efdf...`): transactional session checkpoints restored across docker restarts.
  Durability now ships on all three lanes. 4090/3090 components unchanged.

### v0.3.2 public release

- Product release: `alphastorm/omp-ninfer@v0.3.2`, GitHub `Latest`.
- Corrective release: fixes the v0.3.1 RTX 4090 qualification summary whose limitations block
  contradicted its own MTP3 receipts (template residue). Component bytes and receipts unchanged.

### v0.3.1 public release

- Product release: `alphastorm/omp-ninfer@v0.3.1`, GitHub `Latest`.
- Change over v0.3.0: the RTX 4090 lane moves to its qualified MTP3 package
  ([`alphastorm/ninfer@v0.3.1-qwen38-4090-mtp3.2`](https://github.com/alphastorm/ninfer/releases/tag/v0.3.1-qwen38-4090-mtp3.2)),
  promoted by the recorded two-arm comparison decision; all other component identities unchanged.

### v0.3.0 public release

- Product release: `alphastorm/omp-ninfer@v0.3.0`.
- OMP source/client: `alphastorm/oh-my-pi@omp-v18.0.9-ninfer-beta.2`; the unchanged native archives
  remain at `alphastorm/homebrew-omp@omp-18.0.9-cross-platform-beta-2`.
- RTX 3090 runtime component: release-cut slot
  [`alphastorm/ninfer@v0.3.0-qwen38-3090.1`](https://github.com/alphastorm/ninfer/releases/tag/v0.3.0-qwen38-3090.1),
  which must resolve before cut; package
  `ninfer-rtx3090-omp-v0.2.1-beta.1-windows-x86_64-cuda13.3-rtx3090.tar.gz`, SHA-256
  `e7642d7069e85de497731735bde92a0c9b23f5b486848ab8cbe5c4da222baf97`,
  `573,355,399` bytes, source commit `872ee508c1f9c46fa38f4170c7e21f254a79e21f`, and
  [qualification receipt](measurements/2026-08-30-rtx3090-parity.json).
- RTX 4090 runtime component: rebinds the published
  `alphastorm/ninfer@v0.2.0-qwen38-4090-beta.1` component without changing its bytes.
- RTX 5090 runtime component: source `alphastorm/ninfer@6efa06505` from
  `vendor/neroued-dev`; OCI digest, SBOM identity, and qualification receipt are pending publication
  and remain release blockers until the product manifest binds them.

### Prior release record: v0.2.0-beta.1

- Product prerelease: `alphastorm/omp-ninfer@v0.2.0-beta.1`.
- RTX 5090 runtime component: `alphastorm/ninfer@v0.2.0-qwen38-5090-beta.2`.
- Native client component: `alphastorm/homebrew-omp@omp-18.0.9-cross-platform-beta-2`.
- Public OMP source/client mirror: `alphastorm/oh-my-pi@omp-v18.0.9-ninfer-beta.2`.
- Native runtime components: RTX 3090 preview at
  `alphastorm/ninfer@v0.2.0-qwen38-3090-beta.1` and qualified RTX 4090 beta at
  `alphastorm/ninfer@v0.2.0-qwen38-4090-beta.1`.

A component tag does not make the product release ready. The product tag must carry the exact ready
manifest and qualification summary.

### Post-v0.4.7 development evidence (shipped in v0.4.8 where noted)

The corrected 2026-09-04 agent-shaped MTP0/3/5/7 campaign changes no released component or
profile. MTP3 was fastest on every lane and in both repetitions; K5/K7 were 13.57%/24.72% slower
on RTX 5090, 7.29%/20.17% slower on RTX 4090, and 11.34%/22.46% slower on RTX 3090. Analysis
revision 5 therefore retains the qualified MTP3 incumbent and rejects deeper drafting for the
current artifacts. Missing campaign and fresh-process MTP0 controls leave exact-output attribution
unresolved, but do not invalidate this no-change throughput decision. Public receipts:
[5090](measurements/2026-09-04-rtx5090-mtp-agent-ablation.json) ·
[4090](measurements/2026-09-04-rtx4090-mtp-agent-ablation.json) ·
[3090](measurements/2026-09-04-rtx3090-mtp-agent-ablation.json).
