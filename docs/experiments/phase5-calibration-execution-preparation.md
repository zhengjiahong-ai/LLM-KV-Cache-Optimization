# Phase 5 SWE Calibration execution preparation

**Status:** `READY_FOR_FIRST_CALIBRATION_RUN`

This preparation is CPU/interface work only. It does not authorize or claim a
GPU Calibration run.

## Frozen execution population

- 4 Calibration Groups: `SWE_G01` through `SWE_G04`.
- 6 systems and 3 runtime repeats: 72 runs.
- 16 independent Programs.
- 1,506 observed model requests across the four shared Group replay templates.
- 1,490 observed within-Session tool gaps; no missing or negative gap.
- Frozen-Poisson Program starts and empirical within-Session timing are reused
  by all six systems and all repeats.

The private preparation root contains the exact normalized-trace,
token-materialization and tool-fixture file bindings. The public repository
does not contain third-party trace bodies or derived token arrays.

## Implemented pre-execution contracts

1. The exact 72-run inventory binds Group, system, repeat, policy identity,
   private inputs and shared replay-template SHA-256.
2. Every run requires a fresh process, fresh EngineCore, empty-cache preflight,
   no preheat and no automatic retry.
3. Native, project A0, A1 and A3 use the same EngineCore Utility-RPC execution
   foundation. A3 retains the accepted P5E-A-01 Native evidence binding.
4. Official Continuum is pinned to upstream revision
   `316a58794a6ff86b216e579b74fd56ed0c5a911f`; its observation-only plugin does
   not install project policies. Its CUDA extensions are built from that frozen
   source against Torch `2.8.0+cu128` with the CUDA 12.4 compiler; the accepted
   distribution identity is `0.1.dev9+g316a58794.cu124`. The incompatible
   generic-nightly `.precompiled` build is rejected fail closed.
   The Official Python environment is additionally pinned to
   `transformers==4.55.2` and `tokenizers==0.21.4`. Both distribution identity
   and a local Qwen tokenizer API load are validated before the one-shot run
   claim, so dependency drift cannot consume an execution authorization.
   Its released single-output AsyncLLM keeps the supplied Request ID unchanged
   inside EngineCore but returns a collector without a `request_id` attribute.
   The Official adapter therefore binds that external ID as the Native ID only
   for this arm; all five project-runtime arms continue to require the Native
   collector identity and fail closed if it is absent.
   Because that released AsyncLLM does not start its frontend output handler
   from `add_request()`, the Official installation starts it explicitly only
   after the lifecycle proxy is installed and verifies that an asyncio Task was
   created before submitting any frozen request.
   The released scheduler also requires a stable `job_id` to isolate its tool
   history. For this arm only, each cloned `SamplingParams` carries the already
   known frozen `program_id` through `extra_args.job_id`; no future tool call,
   tool duration, request content or reuse outcome is injected.
5. Controller timer commands contain only identities already observed at the
   predecessor terminal boundary and the remaining delay to the frozen
   absolute successor arrival. EngineCore samples the armed timestamp in its
   own clock domain. The command does not carry future Turn content, future
   reuse outcomes or a frontend timestamp.

## Current execution boundary

`DVA_ER_V1` is ready for its first Calibration run to provide Native readiness
evidence. The live BlockPool/FreeQueue/refcount/
protection provider, frozen CPU selector and EngineCore entry-release
coordinator are installed. Controller timer commands are armed only after the
predecessor terminal and are timestamped inside EngineCore. Its first valid
Calibration run has not yet supplied Native readiness evidence. This is allowed
by M1's first-valid-run rule and is not a preliminary GPU run.

The execution-identity conflict has been resolved under M1 route 1.

All 48 accepted SWE Programs were deterministically rematerialized from their
frozen Normalized Trace messages with `Qwen/Qwen2.5-Coder-1.5B-Instruct`
revision `d18ecad881a290f0c792f1c2b5dbee1820d4a424`. The resulting chat-template
SHA-256 is
`44d5f08f3f72b837eaad09f13a54c1f9f4eb58d75240334548b7fd52a5437fa5`.
All 48 Sessions pass the unchanged Q1--Q9 mechanical qualification, including
the exact-token/context Q6 check. The original 3B token evidence remains
immutable and is retained as prior lineage rather than overwritten.

The shared 72-run Calibration runner is implemented. Each run is bound to one
immutable run contract, atomically consumed once immediately before engine
initialization, executed in a fresh process and EngineCore, and archived as
either `PASS` or `FAIL_CLOSED`. The dispatcher enforces the complete frozen
enqueue order, the predecessor-terminal boundary and the remaining delay to
the frozen absolute successor arrival. It does not add a delayed predecessor's
runtime to the empirical tool gap a second time.

Project-side systems install and validate their exact System/Policy inside the
EngineCore process. Official Continuum uses its separate observation-only
plugin and cannot fall back to a project policy. The preparation now emits:

- `blockers = []`
- `execution_ready = true`
- `status = READY`

No A0/A1/A3 coordinator is used as a fallback. No timer is synthesized
from a future request or future outcome. The exact DVA selector is wired and
CPU-validated, but the 72-run Calibration must not start until the exact runner
is implemented against the now-resolved 1.5B identity.

The private Official source-build review archive is bound by SHA-256
`e574daaef5faea57491d5810532c9b1accd8bdaf20a815f1491797fdb67f740e`.
The rebuilt `vllm/_C.abi3.so` SHA-256 is
`0b6141b71e35b62f9c497271572929d868526c56aa9ba469d7d88d5474dff90c`.
Import, dynamic-link and a CUDA tensor probe pass. These checks establish the
environment identity only; they are not a Calibration result or a replacement
execution authorization.

## Execution boundaries

- SWE Calibration GPU execution: authorized by M1 and mechanically ready for
  the first frozen run; no run is started by preparation.
- SWE Formal Campaign: not authorized.
- BFCL Derived GPU execution: not authorized.
- Positive benefit, Native conformance for all six systems and Formal sample
  size: not claimed by this preparation.
