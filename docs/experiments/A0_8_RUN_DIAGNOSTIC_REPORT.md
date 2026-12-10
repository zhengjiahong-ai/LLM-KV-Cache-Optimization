# Phase 5 A0 Full-system 8-run Diagnostic Report

**Execution status:** `NOT_STARTED_WAITING_FOR_NATIVE_CONFORMANCE_GATE`  
**Statistical role:** runtime conformance and effect-direction diagnostic only  
**Historical Formal Archive membership:** prohibited

## Pre-frozen matrix

Groups are selected before diagnostic execution by the deterministic rule
“lowest frozen execution-position eligible historical Formal Group in each
Stratum,” not by observed effect.

| Stratum | Frozen Group | System variant | Repeat | Status |
|---|---|---|---:|---|
| SWE_BENCH | SWE_G05 | CONTINUUM_OFFICIAL | 1 | NOT_STARTED |
| SWE_BENCH | SWE_G05 | A0_CACHE_ONLY_FIXED_TTL30 | 1 | NOT_STARTED |
| SWE_BENCH | SWE_G05 | A0_FULL_SYSTEM_DIAGNOSTIC_V1 | 1 | NOT_STARTED |
| SWE_BENCH | SWE_G05 | A3_FULL_SYSTEM_DIAGNOSTIC_V1 | 1 | NOT_STARTED |
| BFCL_DERIVED_CONTROLLED_TIMING | BFCL_DERIVED_G04 | CONTINUUM_OFFICIAL | 1 | NOT_STARTED |
| BFCL_DERIVED_CONTROLLED_TIMING | BFCL_DERIVED_G04 | A0_CACHE_ONLY_FIXED_TTL30 | 1 | NOT_STARTED |
| BFCL_DERIVED_CONTROLLED_TIMING | BFCL_DERIVED_G04 | A0_FULL_SYSTEM_DIAGNOSTIC_V1 | 1 | NOT_STARTED |
| BFCL_DERIVED_CONTROLLED_TIMING | BFCL_DERIVED_G04 | A3_FULL_SYSTEM_DIAGNOSTIC_V1 | 1 | NOT_STARTED |

Each cell must use the same historical input, tokenization, arrival realization,
sampling parameters and model/runtime configuration within its Stratum. Every
cell uses a fresh EngineCore and isolated runtime history.

## Required runtime evidence

- exact runtime and diagnostic-contract identity;
- TTL input, decision, history mode and separate TTL validation state;
- history counts and causal source events;
- observed context-token count and explicit Provider query;
- retention deadline and protection state;
- scheduler candidates, policy order and Native admission output;
- pressure release, Native victim and physical outcome;
- E-C, hit/miss, available latency and fail-closed events.

## Stop conditions

The campaign stops without automatic retry if the plugin, TTL/history input,
G9 binding, scheduler invocation, Native ownership or physical outcome cannot
be proven. A failed attempt consumes one of the eight authorized runs.

## Interpretation boundary

No confirmatory p-value or new Formal claim will be produced. If all GPU runs
remain cold-start, `EMPIRICAL_HISTORY_BRANCH` will be reported `NOT_PROVEN`
even when the call path and fallback are valid.
