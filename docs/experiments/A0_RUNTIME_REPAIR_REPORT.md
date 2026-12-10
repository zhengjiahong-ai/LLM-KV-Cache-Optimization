# Phase 5 A0 Full-system Runtime Repair Report

**Contract:** `Phase5-A0-Full-System-Diagnostic-v1`  
**Scope:** minimal wiring repair; no algorithm redesign  
**Historical 192-run archives:** unchanged  
**Current result:** `PARTIAL_CONFORMANCE`

## Implemented repair

The repair is opt-in. Existing Phase 5 runs continue to default to
`CACHE_ONLY_HISTORICAL`; only a new diagnostic contract may request
`FULL_SYSTEM_DIAGNOSTIC_V1`.

The diagnostic path now:

1. creates one `RuntimeCoordinator` inside each EngineCore integration;
2. shares its `RetentionManager` with the existing Phase 5 pressure and
   physical-eviction integration;
3. consumes workload-supplied Program and Request identities;
4. records real request arrival, Native admission, server-gap, completed
   Program ETA and queue delay only for the frozen successor of a request whose
   retained reusable Prefix has an observed physical Block eviction;
5. records real terminal Prefix/Block associations and context token counts;
6. invokes the existing `estimate_ttl()` path through `RuntimeCoordinator`;
7. calls an explicit M1-approved 0.01-second approximate PrefillReload
   Provider and emits a query event containing the actual context-token count;
8. installs `ContinuumSchedulingPolicy` in controlled mode on the live
   Scheduler hook;
9. records candidate order, policy order and Native
   `SchedulerOutput.scheduled_new_reqs` admission identity;
10. leaves Native preemption, bookkeeping, free queue, refcount and BlockPool
    ownership unchanged.

## Frozen diagnostic configuration

The new versioned contract is
`configs/phase5/phase5-a0-full-system-diagnostic-v1.json`.

- cold-start fallback: 30 seconds, `APPROXIMATED`;
- PrefillReload: explicit Provider returning 0.01 seconds,
  `APPROXIMATED`, not a CUDA measurement;
- duration-history threshold: 100;
- queue-delay window: 100 eligible eviction-linked samples;
- missing Tool Type: `UNAVAILABLE`, never inferred;
- scheduler mode: `CONTROLLED` with `ContinuumSchedulingPolicy`;
- shared Foundation systems: Repaired A0 and Repaired A3;
- permitted difference: frozen Entry Release/Selection policy only.

## Key code entry points

- `phase5_a0_full_system_foundation.py`: contract-bound Foundation and explicit
  Provider;
- `phase5e_engine_core_plugin.py`: exact contract binding and EngineCore-local
  construction;
- `phase5e_native_runtime.py`: controlled scheduler installation alongside the
  existing retention/physical path;
- `phase5e_production_integration.py`: lifecycle wiring and shared retention;
- `runtime/vllm/observer.py`: read-only Scheduler snapshot, policy ordering and
  Native SchedulerOutput admission evidence;
- `phase5_calibration_runner.py`: transports only JSON-like diagnostic bindings
  through Utility RPC.

## CPU regression

Focused repair suite:

```text
113 passed
```

Covered behavior includes:

- exact diagnostic contract values;
- explicit Provider invocation and positive observed token-count requirement;
- 100/101 history boundary;
- cold-start 30-second decision and deadline;
- terminal Program cleanup and ETA update;
- server-gap history transition;
- eviction-qualified queue-delay recording;
- predecessor Prefix/Block eviction to exact frozen follow-up binding;
- rejection of ordinary Native queue duration as TTL queue history;
- A0/A3 shared Foundation configuration;
- diagnostic G9 binding to actual Provider calls and current History state;
- rejection of Full-system mode for non-diagnostic systems;
- controlled policy order and admission derived from Native SchedulerOutput;
- historical mode compatibility.

The full repository run with the legacy dirty-worktree authorization test
explicitly deferred produced `2605 passed, 16 skipped, 1 deselected`. The
deselected Phase 2E test intentionally rejects any dirty working tree and must
be rerun after the repair commit in a clean checkout.

## TTL validation states

| State | CPU evidence | Native runtime evidence |
|---|---|---|
| `DYNAMIC_TTL_CALL_PATH` | PASS | NOT_PROVEN |
| `COLD_START_FALLBACK` | PASS | NOT_PROVEN |
| `EMPIRICAL_HISTORY_BRANCH` | PASS at synthetic 100/101 boundary | NOT_PROVEN |

CPU-created history is not presented as real GPU history.
Cold-start G9 PASS proves input binding only; it does not prove that the
empirical history branch executed.

## Remaining gates

Before GPU execution:

1. install the diagnostic contract in the pinned vLLM EngineCore;
2. prove real SchedulerOutput admission evidence;
3. prove continuous event indices and same-EngineCore G9/Pressure binding;
4. prove Native BlockPool ownership and physical outcome remain intact;
5. confirm Repaired A0 and Repaired A3 installation reports bind the same
   Foundation contract;
6. rerun the CPU suite in a clean checkout.

No GPU run has been started by this repair.
