# Phase 5 A0 Runtime Migration Audit

**Audit baseline:** `5732b75c71b15f574d044a1afaa120c13467aeef`  
**Scope:** Phase 1B project adaptation to Phase 5 EngineCore production integration  
**GPU execution:** not performed by this audit  
**Historical archives:** read-only and unchanged

## Executive finding

The Phase 5 Formal project-side systems did not execute the Full-system A0
described by the runtime contract.  They executed the Phase 5 EngineCore
pressure/physical-outcome integration with a cache-only retention foundation:
terminal snapshots directly constructed a fixed cold-start `TTLDecision`, while
`RuntimeCoordinator`, `estimate_ttl`, lifecycle histories and
`ContinuumSchedulingPolicy` were not on the live request path.

The existing Phase 5 EngineCore architecture can be retained.  The minimum
repair is to connect the already implemented Phase 1B runtime coordinator and
scheduler policy to the existing Phase 5 identity, terminal-snapshot, pressure
and physical-eviction seams.  Native vLLM objects remain owned by EngineCore.

Two configuration semantics are not authoritative enough to select in code:

1. `T_default` appears as 30 seconds in the Phase 5 production integration,
   1 second in the Part A retention fixture, and 0 seconds in the Phase 1B
   representative-profile concretization.
2. Phase 5 records a 0.01-second PrefillReload approximation and a profile
   identity, but its production runtime never calls a Provider.  The referenced
   Phase 1B profile is not a CUDA measurement and must not be silently promoted
   to one.

These values require an explicit M1/M4 versioned diagnostic contract before the
repair can produce a truthful Full-system identity.

## Mechanism migration matrix

| Mechanism | Phase 1B implementation | Phase 5 expected definition | Phase 5 live path at audit baseline | Minimum repair | Status |
|---|---|---|---|---|---|
| Program / Session identity | Explicit typed identities carried by lifecycle events | Workload/orchestrator identities persist across requests | Program map is provided for Formal runs, but the runtime coordinator never consumes it | Pass the frozen map and request order through Utility RPC; never infer from APC hash or parse an untrusted request ID | PARTIAL |
| History | `RuntimeCoordinator` records server gaps, tool durations, eligible evicted-request queue delay and completed-program ETA | Real, causal history available to TTL decisions | Histories are permanently empty because no coordinator is installed | Emit `RequestArrived`, `RequestAdmitted`, `ToolGapStarted/Ended`, `TurnFinished` and eligible eviction-linked queue records inside EngineCore | MISSING |
| Dynamic TTL | `estimate_ttl(TTLInput, threshold)` with cold/global/tool-specific modes | Actual history and Phase 5 inputs determine deadline | `observe_terminal_request_snapshot` directly constructs fixed 30-second `TTLDecision` | Route terminal lifecycle through `RuntimeCoordinator`; bind emitted input/decision into G9 | MISSING |
| PrefillReload | Provider lookup by observed context-token count, with provenance | Frozen Phase 5 approximation or qualified CUDA Provider | Fixed 0.01 seconds is written directly; Provider is not called | Bind an explicitly approved Phase 5 provider/constant contract and record invocation plus provenance | BLOCKED_CONFIG |
| Retention | `RetentionManager` stores prefix, deadline, protection and lazily expires | Soft protection shared by A0/A1/A3/DVA | Real prefix/block identities are stored, but always under fixed cold-start decisions | Share `RuntimeCoordinator.retention` with the existing Phase 5 pressure integration | PARTIAL |
| Expiry | `expire_due()` before planning/scheduling reads | Lazy expiration at live Native decision seams | Manager supports expiration, but fixed deadlines and absent scheduler prevent full path | Preserve manager calls at pressure and scheduler snapshot boundaries | PARTIAL |
| Pressure release | `RetentionRuntimeIntegration` and frozen coordinator rules | Existing Phase 5 SelectionPlan and PhysicalOutcome chain | Live and evidenced | Keep unchanged; only replace its retention-state producer | PRESENT |
| Program-aware scheduler | Read-only candidates ordered by `ContinuumSchedulingPolicy`; Native queue performs mutation | Project systems use program-aware admission | Project systems run Native scheduler; only Official selects its separate scheduler mode | Install narrow waiting-queue hook in the same EngineCore; observe invocation and admitted IDs; do not change preemption | MISSING |
| Physical eviction | Native BlockPool owns refcount, free queue and actual eviction | Same | Live Native BlockPool remains owner and physical outcomes are observed | Keep unchanged; feed `BlockEvicted` to runtime history/retention cleanup | PRESENT |
| G9 | Snapshot reflects actual runtime inputs and decisions | Actual TTL/history/profile/scheduler evidence | G9 serializes directly constructed cold-start values | Populate from runtime-emitted events and decisions; prohibit declaration-only PASS | MISREPRESENTED_INPUT_PATH |

## Actual call-chain gap

Observed Phase 5 path:

```text
AsyncLLM
  -> Utility RPC
  -> EngineCore plugin
  -> Phase5EProductionIntegration.observe_terminal_request_snapshot
  -> direct TTLInput + fixed TTLDecision construction
  -> RetentionManager.upsert
  -> Phase 5 pressure / selection / Native BlockPool eviction
```

Required minimal path:

```text
AsyncLLM
  -> Utility RPC (frozen identities and diagnostic contract)
  -> EngineCore plugin
  -> RuntimeCoordinator lifecycle observations
  -> qualified PrefillReload input
  -> estimate_ttl
  -> RuntimeCoordinator.retention
  -> existing Phase 5 pressure / selection / Native BlockPool eviction

Scheduler waiting snapshot
  -> RuntimeCoordinator.scheduler_candidates
  -> ContinuumSchedulingPolicy.order
  -> Native Scheduler queue operation
```

## Provenance requirements

Every restored TTL input must retain one of the frozen source classes:
`NATIVE`, `OBSERVED`, `EXTERNAL`, `APPROXIMATED`, or `UNAVAILABLE`.
Missing values must remain unavailable or fail closed.  They may not be
relabelled as observed.  In particular:

- a 0.01-second approved constant, if retained, is `APPROXIMATED`;
- raw Native queue timing is not automatically an eligible evicted-request
  queue-delay history sample;
- a tool type is unavailable unless supplied by the workload contract;
- future request metadata may define identity/order but may not be consumed as
  a history observation before its event time.

## Minimum file set

Expected implementation changes are limited to:

- `src/kvopt/workload/phase5e_production_integration.py`
- `src/kvopt/workload/phase5e_native_runtime.py`
- `src/kvopt/workload/phase5e_engine_core_plugin.py`
- the Formal/diagnostic runtime-contract adapter that transports frozen
  identities and approved A0 configuration
- focused CPU and Native-runtime conformance tests
- new versioned diagnostic protocol/configuration and reports

The Phase 1B TTL, history, retention, pressure and scheduler algorithms should
be reused without redefining A0/A1/A3/DVA selection semantics.

## Required configuration ruling before repair completion

The diagnostic contract must explicitly freeze:

1. `T_default` and its derivation/provenance;
2. duration-history threshold and queue-delay window;
3. PrefillReload mode: approved 0.01-second approximation or a qualified CUDA
   provider;
4. how workload-provided tool type is represented when available, and the
   fail-closed/unavailable behavior when it is not;
5. scheduler mode for Repaired A0 and Repaired A3.

Until those fields are authoritative, the implementation can expose and
validate the seams but must not claim `PASS_FULL_SYSTEM_CONFORMANCE`.

## Historical interpretation

- Existing Formal `CONTINUUM_ADAPTED` results describe
  **A0-CacheOnly-FixedTTL30** in research prose; stored identifiers remain
  unchanged.
- Historical A1/A3/DVA results inherit that cache-only foundation.
- A3's SWE result remains an observed historical effect, not evidence of an
  effect on the repaired Full-system foundation.
- Official versus historical A0 remains a system-level comparison and cannot
  identify one causal mechanism.

## Current conformance state

`PARTIAL_CONFORMANCE`: pressure selection, Native physical eviction and the
evidence stream are live, while dynamic TTL/history and program-aware scheduler
are not connected.  PrefillReload and default-TTL semantics require an explicit
versioned ruling before the minimal repair can be completed and subjected to
the authorized 8-run diagnostic.
