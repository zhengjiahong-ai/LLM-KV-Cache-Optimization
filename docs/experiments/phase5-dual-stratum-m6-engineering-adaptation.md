# Phase 5 Dual-Stratum M6 Engineering Adaptation

**Status:** engineering candidate complete; awaiting M4 Statistical Analysis Plan binding and joint M4/M6 review
**GPU execution:** not authorized
**Formal execution:** not authorized

## Scope

This change implements only the M6-owned engineering adaptation requested by
M1. It does not change frozen SWE or BFCL members, infer statistical methods on
M4's behalf, or start a GPU campaign.

The execution design now contains two distinct strata:

- `SWE_BENCH`: 4 Calibration Groups and 8 Formal Groups;
- `BFCL_DERIVED_CONTROLLED_TIMING`: the existing frozen 4+8 child partitions.

The BFCL interpretation remains limited to deterministic controlled timing.
It is not evidence about natural tool latency or natural task termination. The
two strata are never treated as 16 IID Groups.

## Engineering deliverables

### Protocol and Schema

- `configs/phase5/phase5-dual-stratum-formal-protocol-v2.json`
- `configs/phase5/schema/phase5-dual-stratum-formal-protocol-v2.schema.json`

The protocol binds the six systems, exact Group identities, 144+192 run
organization, M1 hypothesis hierarchy, M0--M5 collection requirements, claim
boundaries and existing BFCL partition file hashes. It remains
`execution_authorized=false`.

### Calibration Backend

`estimate_dual_stratum_calibration()` validates the complete 144-cell matrix
and emits per-stratum between-Group and repeat variance components with
`df_between=3` and `df_within=8` in each stratum. It emits the stratum
interaction estimate but no confirmatory p-value or power claim until M4's
final SAP is hash-bound.

### Formal Runner and Campaign Plan

`materialize_dual_stratum_campaign_plan()` creates:

- 144 Calibration Runs: 2 strata × 4 Groups × 6 systems × 3 repeats;
- 192 Formal Runs: 2 strata × 8 Groups × 6 systems × 2 repeats.

Run order uses the existing six-system balanced Latin square. Every Run has a
new process and Engine, workload/arrival identities remain Group-bound, and the
plan itself has no execution authority.

The existing six-system CPU orchestrator accepts the resulting plan shape.
Formal input manifests now accept `BFCL_DERIVED_CONTROLLED_TIMING`, while all
existing cross-system identity and isolation checks remain binding.

### Evaluator and output contract

`analyze_dual_stratum_formal_groups()` emits separate SWE and BFCL estimates,
the M1 hypothesis tier for each registered contrast, and descriptive
BFCL-minus-SWE interactions. It does not pool the strata or emit confirmatory
decisions before the SAP binding exists.

`build_dual_stratum_run_output()` binds:

- primary `E-C`;
- secondary `N-C`, `C/E`, and `C/N`;
- serving throughput and completion metrics;
- GPU memory, policy overhead, wall time and archive size;
- complete M0--M5 observation counts;
- explicit right-censoring counts and no-future-imputation status.

Zero M0--M5 differences are valid observations. No mechanism level is a
positive-result execution gate.

### Manifest and Archive

The existing two-layer Input/Result Manifest and external Archive Envelope are
reused. BFCL is added as a legal Stratum; evidence names and content hashes are
unchanged. Whole-campaign archive validation accepts the new 144-run
Calibration package and 192-run Formal package while retaining historical
single-stratum compatibility.

## Resource budget

The exact budget function is:

```text
sum over Stratum and System of:
  12 × (Calibration runtime + startup + restart + archive + evaluator)
+ 16 × (Formal runtime + startup + restart + archive + evaluator)
```

The engineering preparation report also gives a conservative planning ceiling:

```text
336 Runs × 600 seconds × 1.10 reserve / 3600 = 61.6 GPU-hours
```

This is not an empirical p95 estimate and not an authorization. Before M1
freezes the resource ceiling, existing measured SWE timing and the BFCL
controlled-timing pilot/execution estimate must populate the per-System,
per-Stratum budget inputs. No extra dataset construction is required.

## Remaining joint-review inputs

M6 engineering is fail-closed on the following M4-owned binding:

- final SAP SHA-256;
- Primary A3-vs-A0 test and estimand;
- Secondary multiplicity rule;
- stratum effect and interaction method;
- low-df/small-sample method;
- right-censoring sensitivity rule;
- exact confirmatory versus descriptive hypothesis set.

These are not additional engineering phases. Once supplied, they are inserted
as byte-exact protocol bindings, the targeted CPU/Mock suite is rerun, and the
joint M4/M6 package can be submitted to M1. GPU execution remains prohibited
until that unified acceptance and a new execution authorization.
