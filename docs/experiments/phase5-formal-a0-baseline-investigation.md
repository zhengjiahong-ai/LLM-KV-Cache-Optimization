# Phase 5 Formal A0 Baseline Investigation — M6 Engineering Finding

**Review HEAD:** `0b217ba703348d2e84e65c67c131c49ea1b1b411`  
**Scope:** source path, frozen configuration, and accepted 192-run Archive evidence  
**Execution boundary:** read-only CPU analysis; no GPU execution; no Archive mutation

## Executive finding

The Phase 5 Formal project-side arms did **not** run the full Continuum Adapted
foundation described by the frozen protocol.  They ran a narrower cache policy:

> Native vLLM scheduling + retention-aware entry release + Native LRU block
> victim selection, using a directly constructed 30-second cold-start TTL with
> empty histories, `next_tool_type=None`, queue delay `0`, eta `1`, and a fixed
> `0.01 s` PrefillReload value.

The correct research label for the observed A0 mechanism is therefore
`CONTINUUM_ADAPTED_CACHE_ONLY_WITH_FIXED_COLD_START_INPUTS`, not the protocol's
`PROJECT_A0_DERIVED_FULL_SYSTEM`.

This is an implementation/wiring omission, not an Archive corruption issue.
The accepted runs remain valid observations of the mechanisms that actually
executed, but comparisons must be interpreted under that narrower identity.

## 1. Actual Formal execution path

`run_phase5_formal.py` explicitly reuses these Calibration components:

1. `create_calibration_asyncllm` creates the engine;
2. `install_project_calibration_runtime` installs every project-side arm;
3. the EngineCore plugin calls
   `build_phase5_calibration_production_integration`;
4. that factory creates `Phase5EProductionIntegration` with execution role
   `SWE_CALIBRATION` (also for Formal and for BFCL);
5. terminal Native prefix snapshots directly create `TTLInput` and
   `TTLDecision`.

The terminal path does not call `estimate_ttl`, does not construct or call
`RuntimeCoordinator`, and does not load a PrefillReload provider.  It fixes:

| TTL input | Formal project-side value |
|---|---:|
| TTL | 30 seconds |
| history mode | `COLD_START` |
| global/tool history | empty / empty |
| next tool type | `None` |
| queue delay | 0 seconds |
| eta / memoryfulness | 1 |
| PrefillReload | 0.01 seconds |

The repository already contains the omitted full implementation:

- `continuum.runtime.RuntimeCoordinator` maintains server-gap, tool-duration,
  queue-delay and eta histories;
- `continuum.ttl.estimate_ttl` selects cold-start/global/tool-specific history
  and estimates a dynamic TTL;
- `continuum.composition.build_runtime_from_config` loads the persisted
  PrefillReload profile;
- `runtime.vllm.observer.install_scheduler_hook` connects
  `ContinuumSchedulingPolicy` to the vLLM waiting queue.

None of these composition/install calls is present in the Formal project-side
runtime path.

## 2. Scheduler finding

`create_calibration_asyncllm` passes `scheduling_policy="continuum"` only for
`CONTINUUM_OFFICIAL`.  Project-side A0/A1/A3/DVA receive no scheduling-policy
override, so the pinned project vLLM uses its native scheduler.

The EngineCore Calibration installer patches terminal snapshots, Native APC
observation, retention pressure and (for DVA) allocation lineage.  It does not
call `install_scheduler_hook`.  Its installation report also contains no
program-aware scheduler installation or conformance evidence.

This contradicts the protocol rows that name all four project policy arms as
`PROJECT_PROGRAM_AWARE`.  The protocol itself required relabelling A0 to
`CONTINUUM_ADAPTED_CACHE_ONLY` if scheduler conformance was absent; that
relabelling did not happen before execution.

By contrast, the Official arm:

- starts the frozen upstream environment with `scheduling_policy="continuum"`;
- verifies in EngineCore that the live scheduler policy is `continuum`;
- uses an observation-only project plugin, so project policies do not replace
  upstream scheduling/cache behavior.

## 3. Difference from Official and early project A0

| Mechanism | Official | Early/full project A0 | Formal observed A0 |
|---|---|---|---|
| Scheduler | upstream Continuum | project program-aware hook | Native vLLM |
| TTL | upstream implementation | `estimate_ttl` | fixed 30 s |
| Gap history | upstream recorder | RuntimeCoordinator histories | empty |
| Tool type | upstream estimator | lifecycle-derived | `None` |
| Queue delay | upstream/runtime-derived | QueueDelayHistory | fixed 0 |
| Memoryfulness/eta | upstream/runtime-derived | CompletedProgramEtaHistory | fixed 1 |
| PrefillReload | upstream implementation | persisted profile provider | fixed 0.01 s |
| Entry release | upstream | A0 retention-aware | A0 retention-aware |
| Physical block victim | upstream | Native LRU after eligibility | Native LRU after eligibility |

Official is explicitly not paper-exact and uses a distinct environment, so its
advantage cannot be assigned to a single feature.  Nevertheless, the observed
Official > A0 result is plausibly affected by scheduler admission order,
dynamic protection lifetime, history accumulation, tool timing and profile
quality.  It is **not** an algorithm-only comparison, and the existing runs do
not identify which one caused the difference.

## 4. Effect on A1, A3 and DVA-ER

All three systems share the same incomplete A0 foundation.  Their executed
entry-release algorithms are real, and their comparisons with observed A0 are
still controlled comparisons of entry-release ordering under common fixed
inputs.  The narrower conclusions are:

- **A1:** evaluated with constant PrefillReload, eta, queue delay and history
  mode.  Cost-feature diversity was materially reduced; the run does not test
  A1 on the intended dynamic Continuum inputs.
- **A3:** the SWE improvement remains evidence for suffix-aware ordering under
  the fixed-cold-start cache-only foundation.  It is not evidence that A3
  improves a fully wired Continuum system.  Because suffix/block structure
  still varies, A3 retained more real differentiation than A1.
- **DVA-ER:** real controller timers and its selection path executed, but the
  retention candidates supplied to it inherited fixed A0 TTL/history/profile
  inputs.  Its measured time overhead is real for this implementation; its
  lack of benefit must not be generalized to a correctly wired dynamic
  foundation.

The 192 runs should be preserved and relabelled in research interpretation;
they should not be deleted or silently rewritten.

## 5. Reproducible Archive audit

The new read-only audit command checks all 192 archives and reports:

- project runtime installation mode;
- observed TTL/history/profile candidate inputs;
- presence of TTL-history events;
- presence of Native scheduler landmarks;
- source-path connection to the dynamic estimator and scheduler hook.

It fails closed unless the corpus contains 192 unique runs and the evidence is
sufficient to confirm or reject the implementation-gap hypothesis.

```bash
python scripts/spikes/audit_phase5_formal_a0_baseline.py \
  --catalog artifacts/phase5-formal-first-final-archive-82b5007e/formal-run-catalog.json \
  --output artifacts/phase5-formal-a0-baseline-audit.json
```

Expected status for the accepted corpus:

```text
PASS_BASELINE_IMPLEMENTATION_GAP_CONFIRMED
```

## 6. Minimal repair plan (not implemented in this investigation)

1. Create one EngineCore-owned project foundation that composes the existing
   `RuntimeCoordinator`, frozen PrefillReload profile and
   `ContinuumSchedulingPolicy`.
2. Feed the existing Native lifecycle observations into that coordinator;
   replace direct `TTLDecision` construction with the coordinator's decision.
3. Install the scheduler hook inside the same EngineCore process and emit
   explicit installation plus per-admission evidence.
4. Keep A0/A1/A3/DVA selection coordinators unchanged above that common
   foundation.  Do not change the frozen algorithms while repairing wiring.
5. Add CPU tests covering cold-start-to-history transition, profile lookup,
   tool/global history selection, queue/eta updates, real queue reordering, and
   fail-closed missing lineage.
6. Perform offline counterfactual replay of existing inputs only as a diagnostic;
   do not relabel it as Formal evidence.

If M1 later authorizes GPU validation, the minimum informative diagnostic is
two representative Groups (one SWE, one BFCL), one repeat, and four arms:
Official, observed/cache-only A0, restored A0, and restored A3 — **8 runs**.
This can verify wiring, mechanism exposure and effect direction.  It cannot
replace Formal inference.  Any revised Formal claim about the affected
project-side systems would require a separately frozen rerun plan.

## M6 disposition

```text
A0_FULL_SYSTEM_PROTOCOL_CONFORMANCE = FAIL
DYNAMIC_TTL_WIRING = NOT_CONNECTED
HISTORY_WIRING = NOT_CONNECTED
PREFILL_PROFILE_WIRING = NOT_CONNECTED
PROGRAM_AWARE_SCHEDULER_WIRING = NOT_CONNECTED
OBSERVED_A0_CACHE_POLICY = VALID_AS_EXECUTED
OFFICIAL_VS_A0_ALGORITHM_ONLY_ATTRIBUTION = NOT_SUPPORTED
A1_A3_DVA_FOUNDATION_IMPACT = CONFIRMED
NEW_GPU_EXECUTION = NOT_PERFORMED
```
