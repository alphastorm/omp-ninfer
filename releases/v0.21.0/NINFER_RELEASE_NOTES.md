# OMP NInfer v0.21.0 — stock Oh My Pi 19.4.4 with unchanged GPU lanes

> Stock Oh My Pi **19.4.4** replaces **18.20.2** on macOS arm64, Windows x64, and Linux x64 under WSL2. The RTX 5090 container and both native Windows runtimes, the Qwen3.8 27B model, and their serving configurations are unchanged from v0.20.0.
>
> Support boundary: an RTX 5090 container on Windows 11 with Docker Desktop and WSL2 serves Windows x64 and WSL2 Linux x64 clients over loopback `127.0.0.1:18089`. On Windows 11 with WSL2 or on Linux it also serves macOS arm64 over a manual SSH tunnel (preview). The RTX 4090 and RTX 3090 native Windows 11 lanes can install together but serve one at a time on `127.0.0.1:18082`. Other GPUs, non-WSL Linux clients, and concurrent native serving are unsupported. See the [manifest](manifest.json), [qualification summary](qualification.json), [quickstart](../../docs/QUICKSTART.md), [security model](../../docs/SECURITY.md), and [limitations](#limitations).

## Selected identities

Runtime components: RTX 5090 container `v0.7.0-qwen38-5090-beta.9` carried unchanged from v0.20.0; RTX 3090 native Windows `v0.8.0-qwen38-3090-beta.5` carried unchanged from v0.20.0; RTX 4090 native Windows `v0.8.0-qwen38-4090-beta.5` carried unchanged from v0.20.0. They were built from 1 distinct NInfer source commits.

- NInfer source: [`ca4c39179921e85defa9141db5fff7c2b05d7136`](https://github.com/alphastorm/ninfer/tree/ca4c39179921e85defa9141db5fff7c2b05d7136).
- RTX 5090: image `sha256:dc89893b90db89fe44b9605c4adca76ec5eb2a9dd314c68f284fa2fcbbe47ca6`, profile `qwen38-5090-v0.13.0`, configuration `751d22dc405595c17ef129b9b57d3582908567e47e6aa39507c02b9b9da82a47`, DFlash2 K7, BF16 KV, C2. This product tag uses host store `checkpoints-v021`; the container mount is still `/checkpoints-v013`.
- RTX 3090 native Windows: `native-v0.8.0-beta.5-tc-rtx3090`, package `873bbba30f9d63f3d43e4e93222b846ee7a451d23eefadcee2838612de8753b9`, DFlash2 K7, INT8 KV, C2 over a shared context pool.
- RTX 4090 native Windows: `native-v0.8.0-beta.5-rtx4090`, package `89f14b7b7b3b340c9afb7c37f97722b23f3dbbc122b809789c1685ff12fb111c`, DFlash2 K7, INT8 KV, C1.
- Qwen3.8 27B: published v3 model `81f924d440c27261d820c19a9f8d45794c5aee410f8a68bd358133fa8c0375da`, 20,437,521,664 bytes, Hugging Face revision `1cbd84e7221e51186bd7f093a149912d2489625b`.
- Stock unmodified Oh My Pi **19.4.4**, source `a9fcb2a51bc7fc9f35796d872ade47c9298e114e`, tree `f83adc2b5f70f65be432be8fffb2fdc18a0bf31c`, upstream release `469595507`. The [client descriptor](qualification/client-components.json) binds the exact assets.

| Platform | Upstream raw asset | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| macOS arm64 (preview) | [omp-darwin-arm64](https://github.com/can1357/oh-my-pi/releases/download/v19.4.4/omp-darwin-arm64) | 292,505,904 | `6a1e00c7cfc55019e4dd064ce34e13743f3425d16dba672d035441e683571e5b` |
| Windows x64 | [omp-windows-x64.exe](https://github.com/can1357/oh-my-pi/releases/download/v19.4.4/omp-windows-x64.exe) | 321,485,568 | `1d45dcd283fb75bff3582f1d7b0bfc3a9ceaa8da67a8ca3c8999342e3a1dfd78` |
| Linux x64 (WSL2 route) | [omp-linux-x64](https://github.com/can1357/oh-my-pi/releases/download/v19.4.4/omp-linux-x64) | 316,377,264 | `4dd0a99606debdb0cc3bf374583ef687216cf977837d06c6d3cc998ce550f9f6` |

## What changed for users

- **Shared client request limits need a reachable stock daemon.** The configured C1/C2 provider limits are unchanged. In the macOS loopback rehearsal, independent stock client processes queued excess requests before dispatch while the daemon was reachable. Without it, each client process enforces the configured limit on its own, as 18.20.2 always did. Restore daemon access before relying on a shared client queue.
- **Keep the local Responses configuration.** The declared effort list is unchanged; `high` selects `medium`, and ordinary `off` selects `low`. Keep stateful Responses, omit encrypted reasoning and reasoning summaries, and clear `PI_OPENAI_STATEFUL`. Chaining can use `store=true` without enabling stored-response polling. A rejected stale anchor can replay full input without changing providers. Do not opt in to server-side compaction or result polling.
- **Keep fail-closed settings and local-only credentials.** The structured HTTP 400 context-overflow code and HTTP 413 can trigger local history compaction; compactable mock histories continued on the selected model and irreducible ones failed visibly. The retry and fallback pins do not remove bounded same-endpoint transport attempts. A local outage must not switch models or providers.
- **Prompt and tool projection changed.** The macOS comparison observed different system instructions and a different advertised read tool. Replacing the client does not establish warm reuse, tool-execution equivalence, or model quality on any lane.

## Upgrade from v0.20.0

1. Use the [immutable v0.20.0 guide](https://github.com/alphastorm/omp-ninfer/blob/v0.20.0/docs/QUICKSTART.md) until v0.21.0 is published. Then clone tag `v0.21.0` and run `python3 scripts/verify_release.py --require-ready` (`py -3 scripts\verify_release.py --require-ready` on Windows). Install only from a tag that passes.
2. Verify the appropriate stock binary against the [client descriptor](qualification/client-components.json) before replacing it. Keep a copy of the installed 18.20.2 client binary (Windows `omp.exe`, Linux and macOS `omp`) so rollback does not depend on re-downloading it. Keep the model fragments and `fail-closed.yml`, clear `PI_OPENAI_STATEFUL`, and do not run `omp update`.
3. RTX 5090: stop the v0.20.0 container with its own published stop script and use this release's launcher with `checkpoints-v021`. The image is unchanged. Preserve `checkpoints-v020` and all older stores for rollback. Replay client transcripts rather than importing checkpoint generations into the new store.
4. Native Windows: keep an existing matching beta.5 installation, key, and checkpoint roots. There is no native runtime or store migration for this upgrade. Use the verified native installer for a clean setup, stopping the other native lane first. Rolling back only OMP does not require a native runtime rollback.

## Qualification

The [v0.20.0 qualification](../v0.20.0/qualification.json) records the original component results for the exact runtime bytes. This release makes no new runtime performance, quality, or durability measurement claim.

## Reviews

The [host-free client review](../../docs/measurements/2026-12-05-omp-1944-client-upgrade-review.json) checked the route-sensitive source changes, independently matched all three published asset hashes, and exercised a stock macOS binary against loopback stubs. It identified no host-free blocker but does not establish Windows or Linux execution, live compaction, real NInfer restoration, or supported-route acceptance. It is separate from the product review of the frozen guide candidate.

## Limitations

- macOS remains manual-SSH preview; Linux client coverage is WSL2 only. Image input is limited to macOS and Windows clients on the RTX 5090 container lane.
- Shared client admission requires a reachable stock daemon; without it, limits apply per process. The fail-closed example does not check the daemon ([#210](https://github.com/alphastorm/omp-ninfer/issues/210)). Native lanes serve sequentially; C2 means two active requests in one serving lane, not two serving GPUs.
- Checkpoint saves are best effort. Restore requires the bound runtime, model, configuration and key. Within one authenticated key principal, use unique, high-entropy session keys; do not share that principal among mutually untrusted clients.
- No predecessor waiver, live-client acceptance, public install or product review passes this release. Publication and production promotion are separate operator decisions.

## Acceptance

Owner-operated, tester-equivalent acceptance of frozen candidate `c35c05eda9669ae773e7c37b7ae7f747b28db0c2` closed on 2026-12-05. It is not independent external-user acceptance.

| Documented route | Executable blocks | Result |
| --- | --- | --- |
| RTX 5090 container host | 2 | passed |
| macOS arm64 client over a manual SSH tunnel (preview) | 10 | passed |
| Native Windows x64 client | 5 | passed |
| RTX 4090 native, `v0.8.0-qwen38-4090-beta.5` (`C1`) | 7 | passed |
| RTX 3090 native, `v0.8.0-qwen38-3090-beta.5` (`C2`) | 7 | passed |

- Stock OMP 19.4.4 platform checks: macOS arm64 passed (preview), Windows x64 passed and WSL2 Linux x64 passed ([macOS](acceptance/darwin-arm64-19.4.4.json), [Windows](acceptance/windows-x64-19.4.4.json), [Linux](acceptance/linux-x64-19.4.4.json)). Acceptance does not separately prove shared queueing through the stock daemon.
- The RTX 5090 window held the production lane for 437.007 s; the native windows held their lanes for 538.745 s (RTX 4090) and 1469.7 s (RTX 3090). Independent restoration passed: the same incumbent container, immutable image, checkpoint mounts, restart policy, Windows and WSL2 health and fleet health were checked; both stopped native canonical lineages, documented stages, tasks, power, leases, processes, listeners, holds and client files matched their before-window census.
- Native post-route campaigns and anonymous public installs: RTX 4090 C1: sequential fleet branches 4; transient retries 0; compaction, concurrent fanout, subagent and session overlap proofs not exercised for the C1 profile; anonymous public install passed. RTX 3090 C2: sequential fleet branches 4; transient retries 0; committed compactions 2; fanout HTTP 200 count 5; HTTP 503 count 0; subagents proof passed (max in flight 2, overlap 31.815 s); sessions proof passed (max in flight 2, overlap 20.924 s); anonymous public install passed.
- Reviews: `CR-20261205T051912Z-1919cbfc-product` closed-by-disposition after reviewing guide candidate `1919cbfc84ccfedebcf35592b58d077809fe293e`; frozen candidate `c35c05eda9669ae773e7c37b7ae7f747b28db0c2` adds only two acceptance-tooling fixes for the stock 19.4.4 client: the daemon teardown join found during that review and a parallel proof setting the client removed. Deferred product residuals: https://github.com/alphastorm/omp-ninfer/issues/207, https://github.com/alphastorm/omp-ninfer/issues/208, https://github.com/alphastorm/omp-ninfer/issues/209 and https://github.com/alphastorm/omp-ninfer/issues/210. The combined content-safe ledger is [review/runtime-ledger.json](review/runtime-ledger.json).

The final receipt audit, the platform, acceptance and manifest pins and the strict ready check bind these receipts. No predecessor acceptance receipt, waiver, transcript or review approval is renewed. macOS remains preview, Linux evidence stays WSL2-scoped, vision remains RTX 5090 container-only, and native lanes remain sequential on their shared port. Promoting an existing production deployment to these components is a separate operator decision.
