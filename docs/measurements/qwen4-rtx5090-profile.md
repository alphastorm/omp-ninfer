# Qwen4 on the RTX 5090: launch contract and qualification budget

This is a **candidate profile with measured resource budgets, not a release qualification**.
Only the RTX 5090 container changes. RTX 4090 and RTX 3090 Windows packages retain their Qwen3.8
engine, model and configuration identities. A bring-up binary without durable checkpoints,
authenticated origins and pressure saves is not a public-release subject.

## Which bytes run?

Start from `profiles/rtx5090/qwen4.json`. Its `model` points to
[`neroued/Qwen4-35B-A3B-NInfer`](https://huggingface.co/neroued/Qwen4-35B-A3B-NInfer/tree/9d2d7d030a6266a15daec5eb447374420c244a95):
`qwen4_35b_a3b.ninfer`, 34,205,682,944 bytes, SHA-256
`e9a56be3a40a0976a3cb1a6fe9d9bffcd8da44afcf72d96daeed51f5e1854d85`. The artifact has text,
vision, one MTP layer and five DFlash2 layers (block size eight). The selected backend is
DFlash2 with seven draft tokens, not MTP. The model is a separate read-only mount, not an OCI
layer. Both the engine binary and model are checked before launch.

For a re-cut, give `stage_release.py` `--lane-template FILE`, `--config-sha` from the qualified
launch and `--lifecycle-sha256` of `tools/lifecycle/ninfer_container.py` at the new engine
source commit. Set `--upstream-commit` to the actual new upstream base; never carry the native
engine's upstream identity across the transition. Use the matching underscore-separated fields in a
release-driver stage input. Include the template file itself in the hashed runtime handoff.
Do not also supply predecessor model overrides or `--keep-deployment-profile`. The component
tag is `vX.Y.Z-qwen4-5090-beta.N`; the deployment profile is `qwen4-5090-<product release>`.
Native tags do not accept `qwen4`.

Staging snapshots the shared shape in `releases/<release>/rtx5090-profile.json` and materializes
both route profiles with the same effective server arguments. The manifest's `components.model`
is the container model; `components.native_model` binds the independently carried native rows.
Staging leaves the promoted launcher, profiles and client fragments alone. The historical
root profile filenames remain stable links, not model identifiers. The lane pin promotes the
snapshots and rewrites the two RTX 5090 `models.fragment.yml` files, never the native fragments.

## Configuration and identity

The new engine starts at `Neroued/ninfer` upstream `7475be956c7e6e59875a955f49117318944a9d96`;
its product CLI/TOML mapping lives in the engine's `docs/product/configuration.md`.
The engine accepts TOML followed by explicit CLI overrides. To avoid hashing one configuration
and serving another, this route uses **only the canonical CLI spellings**; there is no ambient
TOML file, `--config` or shell expansion. The positional argument is the mounted model. The
ordered `arguments` in the template supply tuning. `--context-capacity auto` selects the shared
device context budget; `--host-cache-capacity 4GiB` selects the separate host context pool.
`--ple-placement host` (TOML `engine.ple_placement = "host"`) makes insufficient Host RAM
a startup error, not a silent fallback to Disk. The product profile rejects `auto`, `disk`
and an omitted placement.
`--proposal-head full` follows the upstream Qwen4 example; it does not inherit the Qwen3.8
optimized draft-head flag. The example's context/concurrency defaults are **not** product
claims: qualification must exercise 131,072 tokens and two simultaneous requests.

`verify_release.configuration_identity` takes SHA-256 of UTF-8 JSON with sorted keys and
`,`/`:` separators, no final newline. The fields are:

- `args`: exactly the ordered tuning argv (including checkpoint quota, origin auth, autosave
  and pressure-save flags). Remove the value pairs for `--host`, `--port`, `--model-id`,
  `--binary-sha256`, `--artifact-sha256`, `--config-sha256`, `--deployment-profile` and
  `--session-checkpoint-dir` from the materialized profile. Never sort or normalize this array.
- `bind_host`, `port`, `deployment_profile`, `model_id`, `checkpoint_mount_target`,
  `checkpoint_seccomp_sha256`, `restart_policy`: published listener, model and deployment
  identity, checkpoint and container policy from the profile.
- `api_key_configured`, `request_log_configured`, `checkpoint_configured`: all `true`; never
  include key bytes, operator paths or logs.

This is the same envelope the engine lifecycle launcher uses. It is not the digest of a
template file, a TOML serialization, the Docker limits or the server's log. The pinned binary
binds unoverridden engine defaults; the model has its own digest; the release separately binds
deployment floors. The launcher computes the digest before passing `--config-sha256` and
compares the authenticated status reply with the manifest. Request-log schema **34** is not a
status schema: status must still report **2**. A startup token-capacity *estimate* does not
replace a long-context measurement.

## Host and disk budgets

The RTX 5090 Qwen4 tracer run (2026-12-05) used an image built from ninfer `0fba0045` and
the product launcher at concurrency two (C2) with a 131,072-token context limit. All probes
passed: fit, stock session, vision, serve, agent, C2, speed, 100k context and upstream #414.
The profile keeps all existing resource limits and admission rules.

The host pool is sized for the same **two independently retained 131,072-token sessions** as
Qwen3.8, not retention of an arbitrary number of shorter sessions. This is a sizing calculation,
not a measurement of host-cache occupancy.

| Host context calculation | Two sessions, no shared prefix |
| --- | --- |
| Qwen3.8 BF16 KV | 131,072 tokens × ~64 KiB/token ≈ 8 GiB KV/session. Two need ~16 GiB, three ~24 GiB before state. The shipped 20,867.734375 MiB shared budget retains two; see EXP-041 for the two-session reuse measurement. |
| Qwen4 FP8 KV + FP32 state | Ten QSA layers × 1,096 B/token = 10,960 B/token. One full session needs 1,436,549,120 B KV plus ~67 MiB for a state slot, including DFlash2's cyclic state. Two need ~2.81 GiB. A **4 GiB** host pool leaves ~1.19 GiB for allocator blocks, extra state and metadata. |

| Resource | Final floor and margin |
| --- | --- |
| GPU | One **32 GiB RTX 5090** with FP8 KV, FP32 linear state, **512 MiB planner headroom** and PLE on the host. The sampled peak was **30,956 MiB (94.47%)**, leaving **1,812 MiB**. This is thin headroom, not a guaranteed minimum: accept it or re-budget and requalify before public release. |
| Container | **28 GiB cap (30,064,771,072 bytes)**, no extra swap. The kernel cgroup peak was 20,285,939,712 bytes; the sampled container peak was 20,250,770,801 bytes. Size from the larger, kernel peak (~18.89 GiB): the cap leaves 9,778,831,360 bytes (~9.11 GiB) of margin. |
| Runtime host | **30 GiB visible** to Linux (`MemTotal`): the 28 GiB container cap plus 2 GiB for the kernel and Docker. The tracer's 32,861,888 KiB `MemTotal` (~31.34 GiB) clears the floor by ~1.34 GiB; minimum `MemAvailable` during the run was 11,264,676 KiB (~10.74 GiB). Doctor's **28 GiB pre-start `MemAvailable`** floor budgets the full container cap, including its ~9.11 GiB margin; it is not a steady-state requirement. |
| WSL2 VM | Configure **34 GiB** (`memory=34GB`): the 30 GiB visible floor plus 4 GiB for the gap between configured and visible memory. On 48 GB physical RAM (using decimal GB), ~11.49 GB remains outside the VM even at its cap. This is a budget, not measured Windows free RAM. Do not assign all physical RAM to WSL. |
| Disk | **80 GiB** provisioning budget: 31.86 GiB model + 24 GiB checkpoint quota + 0.25 GiB staging leaves ~23.89 GiB for the pinned image, logs, metadata and margin. This is a sizing calculation, not a measured disk peak. A retained prior model/store, builds and large evidence runs require additional space. |

**Admission is separate from peak use.** Upstream `src/models/qwen4/ple/placement.cpp`
requires `MemAvailable − required_runtime ≥ pending_table + 8 GiB`: at cold start the
10.73 GiB table needs at least **18.73 GiB available after the other planned allocations**.
The 8 GiB is a reserve checked at admission, not another allocation to add to peak RSS.
Neither VM size, the Docker cap nor the run's `MemAvailable` low-water mark proves that
this pre-start check will pass.

The C2 and 100k probes do not establish two simultaneously retained full-length sessions or
checkpoint durability. For release qualification, fill both independent sessions and exercise
pressure saves and restart/restore with vision and DFlash2 enabled. Record Windows free RAM,
WSL `MemTotal` and `MemAvailable` at admission, actual PLE placement, context block and slot
usage, cgroup peak and GPU memory. Use a fresh release-specific checkpoint directory; keep
the predecessor's store intact for rollback.

## What the stock client sends

The Windows Docker-local and manual-tunnel routes both use `openai-responses`, model
`q4-ninfer`, text and image input, `contextWindow: 131072`, `maxTokens: 32768`,
`compat.statefulResponses: true`, `includeEncryptedReasoning: false` and
`supportsReasoningSummary: false`. Only key retrieval differs. Do **not** copy the Qwen3
tokenizer hint to the new opaque model ID. Validate client-side token estimates on long turns.

```yaml
thinking:
  mode: effort
  efforts: [minimal, low, high, xhigh]
  effortMap: {"minimal": "none"}
```

Stock OMP 19.4.4's [model schema](https://github.com/can1357/oh-my-pi/blob/v19.4.4/packages/coding-agent/src/config/models-config-schema-bundle.ts)
does not admit `off` as an effort name. Its [Responses policy](https://github.com/can1357/oh-my-pi/blob/v19.4.4/packages/ai/src/providers/openai-shared.ts)
maps the lowest effort for an explicit disable and sends `none` for forced-off requests.
The minimum selection therefore reaches Qwen4 **off** (`none` on the wire); `low`, `high` and
`xhigh` pass through. Do not advertise `medium` as a fifth model effort. The 19.4.4 client
release and its acceptance are separate from this model qualification.
