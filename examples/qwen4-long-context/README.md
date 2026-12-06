# Qwen4: 256K parallel, 512K FP8, and 1M candidates

These are runnable **experiments and release templates**, not new qualified defaults.
They retain the Qwen4 artifact pinned in `profiles/rtx5090/qwen4.json`:
revision `9d2d7d030a6266a15daec5eb447374420c244a95`, SHA-256
`e9a56be3a40a0976a3cb1a6fe9d9bffcd8da44afcf72d96daeed51f5e1854d85`.
The original 131,072-token setting was the initial C2 host-memory/durability candidate;
it is not the model's architectural ceiling. This artifact supports 1,048,576 tokens.

## Choose the capacity and concurrency together

| Hardware / template | Per-request context | Main KV | Scheduler cap | Full contexts budgeted simultaneously | Shared Device pool | Shared Host pool | Full retained contexts budgeted |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| RTX 5090 `qwen4-256k-fp8-c2.json` | 262,144 | FP8 | 2 | 2 | 7 GiB | 8 GiB | 2 |
| RTX 5090 `qwen4-512k-fp8-c1.json` | 524,288 | FP8 | 1 | 1 | 7 GiB | 8 GiB | 1 |
| RTX 5090 `qwen4-1m-nvfp4-c1.json` | 1,048,576 | NVFP4 | 1 | 1 | 7.5 GiB | 8 GiB | 1 |
| RTX PRO 6000 Blackwell 96 GB experiment | 1,048,576 | FP8 | 4 | 4 | 48 GiB | 48 GiB | 4 |

The scheduler cap is admission concurrency; it does not multiply the pool. A 512K
window with C2 would allow two long requests to compete for one shared pool. The
5090 512K and 1M candidates deliberately admit one request at a time. They can serve
several shorter sessions, but budget **one full retained session**, not two full
512K/1M sessions. Use 256K/C2 for two full parallel contexts, or the PRO 6000 C4
experiment for the larger multi-session target. A Host cache retains evicted context;
it cannot replace the minimum active Device working set.

These are sizing budgets. NInfer's actual admission, allocator layout, available VRAM,
vision/graph workspace, checkpoint pressure, and Windows/WSL memory remain acceptance
gates. No GPU, timing, quality, or durable-session result is produced by this change.

## Memory arithmetic and its limits

At [NInfer `8c115d92`](https://github.com/Neroued/ninfer/tree/8c115d92dbb1b11701acc0073e265142281f4227),
[`test_state.cpp`](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/tests/models/qwen4/test_state.cpp)
tests per-QSA-layer, 64-token page sizes: FP8 70,144 bytes; K8V4 55,552;
NVFP4 40,960. The 35B model has ten QSA layers, giving 10,960 / 8,680 / 6,400
bytes per token for main KV plus index storage. At 1M tokens these are **10.703125 /
8.4765625 / 6.25 GiB**. NInfer K8V4 means FP8 K plus NVFP4 V. These are not
interchangeable with another engine's quantization format or memory formula.

[`kv_cache.cpp`](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/src/models/qwen4/state/kv_cache.cpp)
and [`paged_kv_storage.h`](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/src/core/paged_kv_storage.h)
define storage. Fixed recurrent state, DFlash2's separate BF16 cyclic KV, allocation
blocks, page tables, and workspace are additional. The staging check rounds to
64-token pages, adds a conservative 128 MiB state allowance per full session plus
1 GiB reserve per pool, and checks explicit Device and Host budgets independently.
This is an early rejection screen, not an exact runtime memory prediction.

For 512K FP8, raw main KV is 5.3515625 GiB. For 1M NVFP4 it is 6.25 GiB. K8V4
1M already needs 8.4765625 GiB before state/rounding, so it is not offered as a
5090 template. FP8 1M exceeds the measured ~8.67 GiB 5090 DFlash2 Device pool;
NVFP4 is the experimental way to test 1M on that card, with a separate quality gate.
See the [upstream measured configuration](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/docs/performance/qwen4-35b-a3b.md).

For four full 1M FP8 requests, main KV alone is 42.8125 GiB. The 48 GiB PRO 6000
pool leaves room for the state/reserve screen while preserving more VRAM for PLE
than a 64 GiB pool. PLE `auto` tries Device first; record its observed placement.
There is **no** supported `ple_placement = "device"` option. Device PLE is a
performance target, not a claim that this SKU or configuration has passed testing.
Both GPUs are CUDA capability 12.0 on [NVIDIA's list](https://developer.nvidia.com/cuda/gpus);
the upstream `rtx5090` build targets 120a, but PRO 6000 still needs a real build/run.

All three 5090 templates increase Host cache from 4 to 8 GiB, container memory to
32 GiB, and Linux runtime floor to 34 GiB. The check preserves the initial candidate's
24 GiB non-cache container envelope. On the 48 GB Windows host, a proposed 38 GiB
WSL cap must still leave measured Windows headroom; it is not permission to exhaust
the host. Verify actual MemTotal/MemAvailable, Host PLE admission, cgroup peak, pinned
memory, swap, and Windows available RAM before the pressure run. Keep the 24 GiB
checkpoint quota and test generation replacement plus reclaim at the larger window.
The PRO experiment needs its own measured RAM envelope for its 48 GiB Host pool;
the 5090's host floor does not apply to it.

## Authenticated standalone run

Use a binary built from the pinned upstream source above, or a recorded fork commit
containing it. The `.ninfer` file must match the SHA-256 above. These standalone
configs exercise the actual upstream context/KV path without claiming the product's
checkpoint and restart contract. Keep logs, source/binary/model hashes, driver,
toolkit, GPU identity, and resolved startup capacity with every result.

Create a private, authenticated config. This script appends a local key under the
template's final `[server]` section; no environment expansion in TOML is assumed.
Run from the repo root, choose the appropriate template, and set the real model path:

```sh
umask 077
mkdir -p acceptance-output/qwen4-context
python3 - <<'PY'
import json, os, secrets
from pathlib import Path
directory = Path('acceptance-output/qwen4-context')
key_file = directory / 'api.key'
if not key_file.exists():
    with key_file.open('x', encoding='utf-8') as stream:
        stream.write(secrets.token_urlsafe(32) + '\n')
key = key_file.read_text(encoding='utf-8').strip()
if not key:
    raise SystemExit('API key file is empty')
# On the 96 GB card, select pro6000-1m-fp8-c4.toml instead.
template = Path('examples/qwen4-long-context/rtx5090-512k-fp8-c1.toml')
text = template.read_text(encoding='utf-8')
model = '/srv/models/qwen4_35b_a3b.ninfer'  # set your absolute artifact path
text = text.replace('path = "/srv/models/qwen4_35b_a3b.ninfer"', 'path = ' + json.dumps(model))
config = directory / 'private.toml'
with os.fdopen(os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
    stream.write(text + '\napi_key = ' + json.dumps(key) + '\n')
PY
ninfer-serve --config acceptance-output/qwen4-context/private.toml
```

The server binds only `127.0.0.1:19091`. Stop it before switching arms. With the
5090 private config, the bounded ladder uses these **CLI overrides**, all supported
by the pinned runtime:

```sh
# Two full 256K FP8 requests: measure before the larger C1 arms.
ninfer-serve --config acceptance-output/qwen4-context/private.toml \
  --max-context 262144 --max-concurrency 2 --context-capacity 7GiB
# One full 512K FP8 request: the file's defaults.
ninfer-serve --config acceptance-output/qwen4-context/private.toml
# One full 1M NVFP4 request: mandatory serving-quality comparison against FP8.
ninfer-serve --config acceptance-output/qwen4-context/private.toml \
  --max-context 1048576 --kv-dtype nvfp4 --context-capacity 7680MiB
```

With the PRO 6000 private config, test `--max-concurrency 1`, then `2`, then the
file's C4 default, keeping FP8, the 1M ceiling and 48 GiB pools fixed. Require the
resolved startup record to show actual KV dtype, admitted context, free VRAM and
PLE placement. If admission fails, stop and record that result; do not silently
lower the context, switch KV formats, or call a smaller test a 1M pass.

The PRO client fragments in this directory advertise exactly 1,048,576 and C4.
Copy them into an isolated OMP home, supply the same key through
`NINFER_EXPERIMENT_API_KEY`, and use
`ninfer-qwen4-pro6000-experiment/q4-ninfer-pro6000-experiment`. Match its admission
limit to C1/C2 while running those ladder steps. OMP 19.4.4 needs its shared daemon
for a limit shared across processes. Model context includes input, reasoning and
output; `maxTokens: 32768` is an output ceiling, not extra context beyond 1M.

## Count, probe, compare, then qualify

The builder uses the running artifact's
[`/v1/responses/input_tokens`](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/docs/serving.md)
endpoint, with the same model/input/reasoning fields used for generation. It creates
two needles at separated depths and targets within 256 tokens of the window minus
4,096 reserved tokens. No character-to-token estimate is accepted as evidence.

```sh
python3 scripts/make_qwen4_context_fixture.py \
  --base-url http://127.0.0.1:19091 \
  --api-key-file acceptance-output/qwen4-context/api.key --model q4-ninfer \
  --max-context 524288 --seed 1 --needle-fraction .15 \
  --output acceptance-output/qwen4-context/512k-seed1.json \
  --probe-receipt acceptance-output/qwen4-context/512k-seed1-receipt.json
```

Use `--max-context 262144` and `1048576` for the other arms; on PRO 6000 use its
model ID. A probe fails if generation's actual input count disagrees with counting,
if the prompt is below the recorded floor, if input plus reserved output exceeds
the candidate ceiling, or if either answer is wrong. `--probe-receipt` is a single
synthetic capacity/retrieval experiment, explicitly not full qualification.
The existing `qualify_rtx5090_profile.py --long-fixture FILE` accepts this counted
fixture too; `--maximum-context-tokens` must match it. Don't set prefill request
overrides for a counted fixture. Older chat fixtures can use
`--minimum-prompt-tokens` and `--maximum-context-tokens` for an explicit size gate.

For each candidate, run this bounded acceptance sequence:

1. Preserve the startup admission and hardware/RAM record. Warm up the same way for
   each arm; measure at least three cold and three warm runs at 128K, 256K, 512K,
   then 1M where admitted. Change the seed and needle depths (.05, .15, .45) to
   avoid accidental prefix-cache reuse. Verify reuse counters for cold/warm claims.
2. Compare NVFP4 against FP8 at common 128K/256K/512K depths with identical artifact,
   engine, reasoning budget, sampling, prompts, tools, output limits, DFlash settings,
   vision state and concurrency. Report completed-work latency, TTFT, decode rate,
   throughput, p50/p95, request/token counts, failures and retries. Compare actual
   prompt usage, not a shared nominal length. Separate short-request and long-prefill
   results. A faster quantized arm must retain retrieval, code/tool and task quality.
   Upstream `ninfer-perplexity` forces FP8 KV in
   [`prepare_options`](https://github.com/Neroued/ninfer/blob/8c115d92dbb1b11701acc0073e265142281f4227/src/product/config/options.cpp); it cannot certify
   NVFP4 KV quality. Use real serving workloads and startup-confirmed dtype instead.
3. Exercise the declared full-context concurrency with distinct simultaneous sessions:
   two at 256K on the 5090; one at 512K/1M; and C1/C2/C4 near 1M on PRO 6000. Run
   short interactive requests alongside long prefill; check queue fairness, p95,
   cancellation, no OOM/reset, and no retry-hidden failures. More queued requests do
   not prove more full contexts fit. Check the Host pool at the declared retained
   count, including eviction and resume after other sessions use the Device pool.
4. Before product promotion, run stock OMP tools, siblings, compaction and continuation,
   actual larger checkpoint save/reclaim, independent process restart/restore, storage
   and memory pressure, and vision at the same capacity. An upstream standalone
   process does not provide the fork's full durable-session contract. Missing fork
   services or failing durability keep the release a candidate; do not disable those
   gates or borrow the original 131K tracer's evidence.

For product staging, select one exact
`profiles/rtx5090/qwen4-{256k-fp8-c2,512k-fp8-c1,1m-nvfp4-c1}.json` via
`stage_release.py --lane-template`, alongside the runtime's full pins and a fresh
`--lane-receipt` bound to this configuration. Freeze the comparison plan for
the candidate and ready predecessor under the `rtx5090-model-change-plan`
scope decision. Supply the plan, independent GPU custody record and passing card
with its candidate seal to `release.py candidate --model-change DIR` (or include
all three in the runtime handoff). The same weights and model ID do not let a
larger profile reuse the 131K receipts, card or seal. See
[RELEASES.md](https://github.com/alphastorm/omp-ninfer/blob/main/docs/RELEASES.md)
for the other product gates.

Staging projects the server model ID and window into both OMP routes. Promotion
sets both container provider admission aliases from the selected concurrency;
live client acceptance uses the bound model ID, context and concurrency even
before the guide is promoted. The PRO 6000 config remains a hardware experiment,
not a product lane.

Only the three new RTX 5090 candidate shapes bind request-log schema 35.
[PR #206](https://github.com/alphastorm/omp-ninfer/pull/206)'s original 131K
`qwen4.json` remains bound to schema 34. Pinned upstream `8c115d92` declares schema 33; the rebased fork at
[`165e671e`](https://github.com/alphastorm/ninfer/blob/165e671e8176c459d781a3397463d6659526e593/src/serve/request_log.h)
declares schema 35. Its schema change adds structured fields to `request_error.error`;
`server_start` and `request_done` retain schema 34's fields. The local ablation and
campaign consumers now classify that exact compatibility, preserve the shared-pool
capacity semantics, and still refuse a terminal `numerical_failure`, an unknown
schema or an unclassified startup field. This admits the new log format, not a product release:
the actual source/binary/model/configuration bindings, hardware measurements and
fresh durability qualification remain required. No logs are relabelled as another schema.
