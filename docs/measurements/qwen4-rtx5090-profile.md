# Qwen4 on the RTX 5090: launch contract and qualification budget

This is a **candidate design, not a hardware result**. Only the RTX 5090 container changes.
RTX 4090 and RTX 3090 Windows packages retain their Qwen3.8 engine, model and configuration
identities. A bring-up binary without durable checkpoints, authenticated origins and pressure
saves is not a public-release subject.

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
device context budget; `--host-cache-capacity 20GiB` selects the separate host context pool.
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

| Resource | Planning floor and accounting |
| --- | --- |
| GPU | One 32 GiB RTX 5090. FP8 KV, FP32 linear state, 512 MiB planner headroom and PLE on the host. Measure the remaining device budget with vision and speculative decoding enabled. |
| Container | **40 GiB** memory, no extra swap: 10.7 GiB NF4 PLE + 20 GiB host context + 0.25 GiB checkpoint staging leaves about 9 GiB for process, pinned transfers, media and driver allocations. |
| Runtime host | **48 GiB visible** to Linux/WSL2: 40 GiB container + 8 GiB for the kernel, Docker and other host work. Allocate enough VM memory to reach the visible floor; do not count Windows RAM outside the VM. |
| Disk | **80 GiB** provisioning budget: 31.86 GiB model + 24 GiB checkpoint quota + 0.25 GiB staging leaves about 24 GiB for the pinned image, logs, metadata and margin. A retained prior model/store, builds and large evidence runs require additional space. |

These are starting budgets, not evidence the two long sessions fit. Record peak RSS, actual
context pools, checkpoint pressure/restore, GPU memory and free space on the candidate
hardware before adopting them. Use a fresh release-specific host checkpoint directory;
keep the predecessor's directory intact for rollback.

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
