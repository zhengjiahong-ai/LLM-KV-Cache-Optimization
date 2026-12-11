# Phase 5 A0 Full-system Diagnostic — Scheme 2 Execution

## Status

Engineering implementation complete. GPU execution remains bound to an exact
authorization record and a passing GPU-free preflight.

The GPU-free preflight also requires an explicit executable Ninja directory.
The serial launcher prepends this directory to every EngineCore Run environment
so FlashInfer JIT warmup cannot depend on an incidental interactive-shell PATH.

## Frozen execution rule

The first of the fixed eight diagnostic Runs is the Native Runtime Conformance
Gate and also counts as Run 1/8. It is `SWE_G05 / Repaired A0 / Repeat 1`.

- `PASS_NATIVE_RUNTIME_CONFORMANCE`: archive Run 1 and continue Runs 2–8.
- `FAIL_CLOSED`: stop immediately; do not start Run 2 and do not retry Run 1.

If the first Run itself has an immutable PASS archive but an offline Gate-mapping
defect stops the Campaign, an M1-authorized replacement may import that exact
archive, recompute the corrected Gate read-only, and resume at Run 2. This is a
completed-prefix resume, not a retry of Run 1.

The remaining order is Repaired A3, historical Cache-only A0, and Official for
SWE_G05, followed by the same four arms for BFCL_DERIVED_G04.

## Identity and comparability boundaries

- Repaired A0 and Repaired A3 use `FULL_SYSTEM_DIAGNOSTIC_V1` and the identical
  RuntimeCoordinator, Dynamic TTL, PrefillReload Provider, History, Scheduler,
  Retention Manager, and Native physical-victim foundation.
- Their only permitted difference is the previously frozen Entry Release /
  Selection Policy.
- Historical A0 uses `CACHE_ONLY_HISTORICAL`; its original system identifier is
  retained and it is distinguished by `runtime_variant=CACHE_ONLY_A0`.
- Official uses its pinned official environment and observer plugin.
- Every Run receives a fresh EngineCore and private runtime state.

## Gate evidence

The gate is computed from `native-evidence.json`, not console text. It requires
observed PrefillReload Provider use, TTL decision, program-aware scheduler order,
Native admission, real pressure binding, SelectionPlan, PhysicalOutcome, and a
continuous unique event index.

Cold-start is a valid real-runtime outcome. It is reported separately as:

- `DYNAMIC_TTL_CALL_PATH=PASS`
- `COLD_START_FALLBACK=PASS` when observed
- `EMPIRICAL_HISTORY_BRANCH=NOT_PROVEN` unless an empirical branch actually runs

## Historical evidence

The original 192-run Formal archives and results remain read-only. This
diagnostic does not relabel, replace, or amend them and is not a new Formal
campaign.
