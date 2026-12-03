# Phase 5 Dual-Stratum M6 Engineering Adaptation

**Status:** final M4 SAP bound; M6 engineering integration under joint review
**GPU execution:** not authorized
**Formal execution:** not authorized

## Scope

This change implements the M6-owned engineering adaptation requested by M1 and
binds the byte-exact M4 SAP at
`docs/experiments/phase5-dual-stratum-sap-v1.md` (SHA-256
`74bb4eded77686866a56e3afb0d28bb98d19b142f319efbef1ef30ef20d4fb89`).
It does not change frozen SWE or BFCL members or start a GPU campaign.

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
`df_between=3` and `df_within=8` in each stratum. It also emits the 8x8
contrast covariance, rank/PSD status, MDE, noncentral-t power curve and
required Group count under the final SAP.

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
paired t and exact sign-flip results, bootstrap intervals, Holm/BH-adjusted
families, hierarchical claim status, and descriptive Welch BFCL-minus-SWE
interactions. It never pools the two strata and never grants a confirmatory
claim when the Calibration power condition is not met.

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
reused through versioned compatibility. Dual-stratum v2 manifests bind the SAP
hash/version, Stratum, analysis role and right-censoring status. Whole-campaign
archive validation requires exactly 144 Calibration or 192 Formal runs for a
dual-stratum package while retaining the historical single-stratum path.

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

The final M4 SAP is now byte-exactly bound. The remaining work is limited to
M4 review of the implemented field mapping, complete CPU/Mock regression,
resource-budget finalization from accepted runtime evidence, and the joint
M4/M6 acceptance report. GPU execution remains prohibited until M1 accepts the
unified package and issues a new execution authorization.

## M4 conditional-review closure

The two blockers from the M4 limited review are closed in the engineering
candidate:

- multiplicity families retain their frozen members by assigning `p=1.0` to
  unavailable tests, and an incomplete Primary Stratum disables confirmatory
  decisions in both strata;
- v2 Run Input, Run Result, Archive Envelope and whole-campaign Archive
  validation require equality with the byte-exact `SAP_SHA256`, not merely a
  syntactically valid digest.

The covariance PSD report now includes Jacobi eigenvalues, the minimum
eigenvalue and its scale-aware tolerance rather than relying on a constant PSD
label. Dedicated negative tests cover the incomplete-stratum family and wrong
but well-formed SAP digest cases.
