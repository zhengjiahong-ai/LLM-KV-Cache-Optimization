# Phase 5 Formal-First Dual-Stratum Statistical Analysis Plan (SAP v1.1)

**SAP ID:** `phase5.dual-stratum-sap.v1.1`  
**Version:** `1.1-formal-first-m4-binding`  
**Status:** FINAL M4 SAP v1.1 BINDING — engineering pending; not execution authorization  
**Date:** 2026-12-03  
**Owner:** M4 (research design, estimands, statistical analysis)  
**Engineering counterpart:** M6  
**Protocol:** `phase5-dual-stratum-formal-first-v3`  
**Primary metric:** `recomputed_tokens_E_minus_C` (`E−C`)  
**Independent unit:** Workload Group  
**Execution:** not authorized; no GPU campaign is started by this SAP.

This SAP supersedes SAP v1.0 for the Formal-First campaign. It does not alter the historical SWE 72-run Calibration identity, does not create a BFCL Calibration, and does not relabel historical artifacts as v1.1.

---

## 1. Purpose and scope

The campaign compares six systems:

```text
NATIVE
CONTINUUM_OFFICIAL
CONTINUUM_ADAPTED / A0
A1_ORIGINAL
A3_SUFFIX
DVA_ER_V1
```

on two statistically independent workload strata:

```text
S = SWE_BENCH
    SWE-bench Verified
    48 independent Programs
    8 Formal Groups
    4 Programs per Group

B = BFCL_DERIVED_CONTROLLED_TIMING
    BFCL Derived Controlled-Timing
    88 qualified independent Programs
    8 Evaluation Groups
    4 Programs per Group
```

The campaign is **Formal-First**:

```text
SWE historical Calibration: 72 runs, retained immutable
BFCL Calibration:             cancelled, not executed
New Formal runs:              SWE 96 + BFCL 96 = 192
```

The six systems, eight Groups per stratum and two Formal repeats per Group are unchanged.

The two strata are **not pooled as identically distributed samples**. There is no common mean, no common variance, no common degrees of freedom, no fixed-weight combined estimate and no cross-stratum p-value used as a primary result. BFCL conclusions are limited to the fixed synthetic 1-second controlled-timing schedule.

---

## 2. Independent unit and analysis population

### 2.1 Unit

The independent unit is the **Workload Group**. Program, Session, Turn, Request, Decision and Repeat are not independent samples and are never used as the primary inferential unit.

Within a Group, the six systems are paired on the same frozen workload, arrival realization and pressure conditions. Repeat 1 and Repeat 2 are repeated measurements of the same Group/System.

### 2.2 Formal population

Per stratum:

```text
SWE:  SWE_G05 ... SWE_G12   (8 Groups)
BFCL: BFCL_DERIVED_G04, G05, G12, G13, G16, G17, G21, G22 (8 Groups)
```

A Group enters the primary analysis only if all six systems have both Formal repeats with finite PASS values. No outcome-dependent exclusion, no replacement Group, no imputation and no reuse of historical Calibration Groups.

If fewer than 8 complete Groups remain in a stratum:

```text
FORMAL_STRATUM_STATUS = INCOMPLETE_OR_UNDERPOWERED
CONFIRMATORY_CLAIM = NOT_PERMITTED
```

The stratum is reported descriptively.

### 2.3 Historical SWE calibration

The existing SWE 72-run Calibration remains:

```text
72 runs = 4 Groups × 6 Systems × 3 Repeats
source identity: EXISTING_SWE_72_RUN_CALIBRATION_ARCHIVES_AND_MANIFESTS
status: RETAINED_IMMUTABLE_HISTORICAL_SOURCE
retroactively relabelled as SAP v1.1: NO
formal execution gate: NO
```

It may be used for **historical descriptive context** on SWE variance, MDE and power. It is not re-run, not relabeled, and not used as a Formal Group.

### 2.4 BFCL calibration

```text
BFCL Calibration = CANCELLED_NOT_EXECUTED
```

No BFCL Calibration is a prerequisite for Formal data collection. No BFCL calibration variance exists, and SWE calibration variance may not be substituted for BFCL variance.

---

## 3. Estimands

### 3.1 Group-level paired difference

For each stratum `s`, Group `g`, repeat `r`, and contrast `(k vs A0)`:

```text
D_{s,g,r}(k, A0) = Y_{s,g,r,k} − Y_{s,g,r,A0}
```

where `Y` is the Group-level `E−C` metric.

With two Formal repeats:

```text
D_{s,g}(k, A0) = (D_{s,g,1} + D_{s,g,2}) / 2
```

### 3.2 Stratum-specific estimand

```text
Δ_s(k, A0) = (1 / G_s) Σ_{g=1..G_s} D_{s,g}(k, A0)
```

with `G_s = 8` Formal Groups per stratum. Groups receive equal weight; Programs, Sessions and Requests do not.

Positive `Δ` means more recomputation than A0; negative means less. Lower `E−C` is better.

### 3.3 No pooled estimand

There is no `Δ_SWE+BFCL`, no fixed-weight average, no overall treatment effect and no pooled confidence interval. A cross-stratum summary may be displayed only as a descriptive contrast, clearly labelled non-estimable as a common population effect.

---

## 4. Hypothesis hierarchy and primary test

### 4.1 Primary hypothesis

```text
Primary contrast: A3_SUFFIX vs CONTINUUM_ADAPTED (A0)
Direction: A3 < A0 on E−C is improvement
```

Primary is evaluated **within each stratum separately**:

```text
H0_s: Δ_s(A3, A0) >= 0
H1_s: Δ_s(A3, A0) < 0
```

The test is two-sided; a directional claim is made only if the estimate is negative and the adjusted test supports it.

### 4.2 Primary family

```text
Primary family = {
  SWE: A3 vs A0,
  BFCL: A3 vs A0
}
Holm across the two stratum-specific primary tests at alpha = 0.05.
```

A stratum is **primary-supported** only when:

```text
Holm-adjusted two-sided p < 0.05
AND
Δ_s(A3, A0) < 0
AND
95% CI excludes 0 on the negative side
AND
all 8 Groups complete
```

There is no requirement that both strata be significant. A claim is made only for the supported stratum. No pooled claim follows from one or both.

### 4.3 Primary test statistic

For each stratum:

```text
paired two-sided t-test on 8 Group-level differences D_{s,g}
df = 8 − 1 = 7
```

Primary procedure:

1. paired t-test on the 8 Group-level differences;
2. exact paired sign-flip permutation p-value (2^8 = 256 assignments), pre-registered sensitivity;
3. 10,000-resample Group bootstrap 95% CI;
4. if all differences are zero, report `DEGENERATE_ZERO_VARIANCE` and do not claim an effect.

The t-test is primary and consistent with the historical power framework. The permutation test is not substituted after seeing the result. Bootstrap is not used to select a more favorable p-value.

### 4.4 Primary decision

```text
PRIMARY_SUPPORTED_s =
  complete 8 Groups
  AND Holm-adjusted p < 0.05
  AND Δ_s < 0
  AND 95% CI upper bound < 0
```

If not:

```text
PRIMARY_NOT_CONFIRMED_s
```

This is not an equivalence result and not proof of no effect; it is a failure to confirm the pre-specified directional superiority.

---

## 5. Formal-First variance model

### 5.1 SWE: historical calibration variance

For SWE, the existing historical calibration provides the historical variance context:

```text
d_{S,g,r} = μ_S + b_{S,g} + ε_{S,g,r}
4 Groups, 3 Repeats

SS_between = Σ_g (mean_r d_{S,g,r} − overall_mean)²
SS_within  = Σ_g Σ_r (d_{S,g,r} − mean_r d_{S,g,·})²

σ²_r,S = SS_within / 8
σ²_b,S = max(0, SS_between / 3 − σ²_r,S / 3)
historical formal-group-mean variance = σ²_b,S + σ²_r,S / 2
df_between = 3
df_within  = 8
```

This is **historical context only**. It is not relabeled as a v1.1 Calibration, not a Formal Group source, and not a gate on Formal data collection.

### 5.2 BFCL: no calibration variance

BFCL has no independent calibration. It has no `σ²_b`, `σ²_r`, MDE or power estimate from calibration. SWE variance is **not** substituted for BFCL variance.

BFCL variance for inference is estimated from the BFCL **Formal group-level differences** (8 Groups, 2 Repeats):

```text
sample variance of the 8 Group-level D_B,g values
df = 7
```

This is a post-data variance estimate for interval/test calculation, not a prior power guarantee.

### 5.3 Formal test variance

Both strata use the 8 Group-level differences for the primary t-test:

```text
df = 7
```

SWE historical calibration variance is not used as a substitute for the Formal group-level variance in the p-value/CI. BFCL uses its own Formal group-level variance only.

### 5.4 Covariance and PSD

#### SWE

The historical SWE calibration has four Groups. The eight-contrast covariance has:

```text
rank(Σ_SWE) <= 4 − 1 = 3
```

Use PSD projection, a pseudoinverse or simulation; no direct inverse. Report rank and eigenvalues.

#### BFCL

BFCL has no calibration covariance. Its formal contrast covariance is estimated from the 8 Formal Groups:

```text
rank(Σ_BFCL) <= 8 − 1 = 7
```

Use a PSD-screened covariance and pseudoinverse/simulation where needed. Do not apply the SWE `rank<=3` claim to BFCL.

No cross-stratum covariance is estimated because the Groups are independent.

### 5.5 Low degrees of freedom and small samples

- No z-approximation.
- SWE historical calibration has `df=3`; Formal primary has `df=7`.
- BFCL has no calibration df; Formal primary has `df=7`.
- Use t, exact sign-flip permutation and Group bootstrap.
- Do not pool or borrow variance across strata.
- A variance component truncated at zero is reported as truncated; do not treat zero as known.

---

## 6. Stratum interaction

```text
I(k, A0) = Δ_BFCL(k, A0) − Δ_SWE(k, A0)
Var(I) = Var(Δ_BFCL) + Var(Δ_SWE)
```

The BFCL and SWE variances used here are the respective **Formal group-level variances**, not SWE historical calibration variance applied to BFCL.

Report:

- `I` estimate;
- 95% CI;
- Welch–Satterthwaite df;
- two-sided Welch p-value;
- per-stratum estimates and CIs;
- `INTERACTION_IS_DESCRIPTIVE`.

Interaction is not part of the primary confirmatory family and cannot rescue a failed primary result. With 8 Groups per stratum it is not powered for a confirmatory interaction claim. A non-significant interaction does not establish equal effects. BFCL remains controlled-timing only.

---

## 7. Secondary, exploratory and system-reference families

### 7.1 Hierarchical gate

Secondary hypotheses are tested only within a stratum whose primary `A3 vs A0` result is supported. If primary is not supported in a stratum, secondary results in that stratum are descriptive only.

### 7.2 Secondary family

```text
A1 vs A0
DVA-ER vs A3
each in both strata = 4 tests
Holm at alpha = 0.05
```

A secondary claim requires:

```text
primary supported in that stratum
AND Holm-adjusted p < 0.05
AND direction consistent
```

### 7.3 Exploratory family

```text
DVA-ER vs A0
A1 vs A3
each in both strata = 4 tests
Benjamini–Hochberg FDR 0.05
```

Exploratory only; no confirmatory claim, no winner selection.

### 7.4 System-reference family

```text
Native vs A0
Official vs A0
each in both strata = 4 tests
Holm at alpha = 0.05
```

System context only; Official is not a clean cost-aware algorithm effect.

### 7.5 Multiplicity summary

| Family | Tests | Control | Claim |
|---|---:|---|---|
| Primary A3/A0 | 2 (one per stratum) | Holm, α=.05 | Confirmatory, stratum-specific |
| Secondary | 4 | Holm, α=.05, hierarchical | Confirmatory only after primary in that stratum |
| Exploratory | 4 | BH FDR .05 | Exploratory |
| System reference | 4 | Holm, α=.05 | System context only |
| Interaction | per contrast | None | Descriptive |
| M0–M5 | — | None | Descriptive mechanism |

No adaptive alpha, no optional stopping and no post-hoc family redefinition. Missing tests remain in the frozen family with `p=1.0`; a missing stratum never shrinks the family.

---

## 8. Formal-First power and reporting policy

### 8.1 No calibration power gate for data collection

```text
CALIBRATION_POWER_GATE_FOR_FORMAL_DATA_COLLECTION = false
```

Formal data collection is not blocked by SWE historical calibration power or by the absence of BFCL Calibration. The 192-run Formal campaign proceeds if the frozen manifest, archive, authorization and completeness conditions hold.

### 8.2 SWE historical power context

SWE historical Calibration may provide descriptive context:

```text
historical MDE_SWE = max(512, 0.05 × historical Native Group mean)
historical power curve, per contrast
```

This is historical context, not a v1.1 Calibration and not a data-collection gate. If historical power is below 0.80, final SWE conclusions are explicitly limited; this does not stop collection.

### 8.3 BFCL power boundary

```text
BFCL_CALIBRATION = NONE
BFCL_PRIOR_80_PERCENT_POWER = NOT_ESTABLISHED
BFCL_POST_HOC_POWER_CLAIM = FORBIDDEN
```

BFCL has no independent GPU Calibration and no prior 80% power guarantee. Do not:

- use SWE variance as a BFCL variance substitute;
- compute a BFCL MDE from SWE calibration;
- report observed power or "achieved 80%" after seeing Formal results;
- label a non-significant BFCL result as "no effect" or "equivalent".

BFCL inference uses the Formal group-level t/CI and is reported with its actual uncertainty. The absence of a prior power guarantee limits the strength of the claim, not the validity of the measurement.

### 8.4 Underpowered conclusions

If the pre-specified power context is inadequate or the Formal CI is wide:

```text
POWER_CONTEXT_LIMITED
```

The result may be reported as supported/not supported in this campaign, but not as "adequately powered", "robust" or "definitive". Power insufficiency limits conclusions; it does not retroactively block the 192-run dataset.

---

## 9. Right-censoring and missing data

### 9.1 SWE

Current frozen data contain 2 Natural Terminal and 46 Right-Censored Programs.

Primary:

- include every qualified Session with valid observed Turns;
- never impute future Turns;
- never treat right-censored as natural completion.

Sensitivity:

```text
SWE_RIGHT_CENSORING_SENSITIVITY = NOT_ESTIMABLE
reason = ONLY_2_NATURAL_TERMINAL_PROGRAMS_CANNOT_FORM_A_FOUR_PROGRAM_GROUP
```

### 9.2 BFCL Derived

```text
SOURCE_TERMINAL_UNKNOWN
REPLAY_TRACE_EXHAUSTED
CONTROLLED_SYNTHETIC_1S_ONLY
```

All observed synthetic Sessions are included up to the frozen replay boundary. No future request is synthesized. No natural completion, natural tool delay or natural task termination claim is made.

```text
BFCL_NATURAL_CENSORING_SENSITIVITY = NOT_APPLICABLE
```

### 9.3 Missing runs

A Group is complete only if all six systems have both Formal repeats with PASS values.

- Missing or non-finite metric: Group excluded with reason recorded.
- No imputation, best/worst fill or carry-forward.
- Fewer than 8 complete Groups in a stratum: no confirmatory claim.
- Failed runs remain in the archive and are reported.

---

## 10. Metrics and mechanism analysis

### 10.1 Primary and secondary metrics

```text
Primary:   E − C
Secondary: N − C
           C / E
           C / N
Serving:   TTFT, request latency P50/P95, throughput, completion time
Resources: GPU memory peak, policy overhead per decision,
           wall time, archive bytes
```

`E`, `C`, `N` must be independently preserved. `E−C` is not replaced by a hit rate.

### 10.2 M0–M5

Collected in full:

```text
M0 candidate exposure
M1 selection divergence
M2 predicted victim divergence
M3 actual physical eviction
M4 downstream recompute
M5 system effect
```

M0–M5 are observational/mechanistic, not execution gates. A null at M1–M4 does not stop the experiment and does not invalidate M5; a positive M1–M4 does not establish causality.

```text
eviction_causal_attribution = NOT_ESTABLISHED
downstream_recompute_attribution = NOT_ESTABLISHED
algorithmic_benefit_claim = NOT_ESTABLISHED
```

unless a separately frozen causal design is added.

---

## 11. Claim boundaries and decision rules

### 11.1 Confirmatory

Only:

```text
Primary A3 vs A0 within each stratum,
after Holm across the two strata,
complete 8 Groups,
and the pre-specified direction/CI conditions.
```

No calibration power gate blocks data collection; power context may limit the wording of the claim.

Secondary can be confirmatory only after the primary gate in that stratum and after Holm.

### 11.2 Descriptive

```text
Stratum interaction
M0–M5 mechanism levels
N−C, C/E, C/N
Serving and resource metrics
System-reference contrasts
SWE historical calibration context
```

### 11.3 Exploratory

```text
DVA-ER vs A0
A1 vs A3
```

### 11.4 Non-claims

```text
No pooled SWE+BFCL effect.
No natural-timing claim for BFCL.
No natural-termination claim for BFCL.
No BFCL prior 80% power claim.
No post-hoc power claim.
No SWE-variance substitution for BFCL.
No equivalence claim when the test is underpowered.
No causal physical/downstream claim from system-level association.
No Official-vs-A0 algorithm claim without environment attribution.
```

---

## 12. M6 engineering binding for SAP v1.1

### 12.1 Protocol `statistical_binding`

```json
{
  "sap_version": "phase5.dual-stratum-sap.v1.1",
  "sap_sha256": "<sha256 of this Markdown file>",
  "sap_status": "FINAL_M4_BINDING",
  "primary_test": "TWO_SIDED_PAIRED_T_GROUP_LEVEL",
  "primary_family": ["SWE_BENCH:A3_vs_A0", "BFCL_DERIVED_CONTROLLED_TIMING:A3_vs_A0"],
  "primary_multiplicity": "HOLM_ACROSS_TWO_STRATA",
  "secondary_family": ["A1_vs_A0", "DVA_vs_A3"],
  "secondary_multiplicity": "HOLM_WITHIN_FOUR_TESTS_HIERARCHICAL",
  "exploratory_multiplicity": "BH_FDR_0_05",
  "system_reference_multiplicity": "HOLM_FOUR_TESTS",
  "stratum_model": "SEPARATE_RANDOM_GROUP_MODELS_NO_POOLING",
  "interaction": "BFCL_MINUS_SWE_WELCH_DESCRIPTIVE",
  "small_sample": "PAIRED_T_PERMUTATION_BOOTSTRAP_NO_Z",
  "covariance": "SWE_HISTORICAL_RANK_LE_3_BFCL_FORMAL_RANK_LE_7",
  "right_censoring": "OBSERVED_TURNS_NO_IMPUTATION",
  "confirmatory_set": ["SWE_BENCH:A3_vs_A0", "BFCL_DERIVED_CONTROLLED_TIMING:A3_vs_A0"],
  "formal_n_per_stratum": 8,
  "calibration_power_gate_for_data_collection": false,
  "swe_historical_calibration_identity": "EXISTING_SWE_72_RUN_CALIBRATION_ARCHIVES_AND_MANIFESTS",
  "bfcl_calibration_status": "CANCELLED_NOT_EXECUTED",
  "bfcl_prior_power_guarantee": false,
  "post_hoc_power_claim_allowed": false,
  "pool_strata_as_iid": false,
  "swe_variance_substitutes_for_bfcl": false,
  "engineering_output_shape_frozen": true
}
```

`statistical_binding.status` must be `FINAL_M4_BINDING`; the protocol must bind `sap_sha256` exactly.

### 12.2 Backend

The calibration backend must:

- retain SWE historical calibration identity;
- not require a BFCL calibration;
- not expose a BFCL calibration power gate;
- report SWE historical context separately;
- report BFCL `NO_PRIOR_CALIBRATION` and `NO_PRIOR_80_PCT_POWER`;
- not use SWE variance for BFCL;
- not compute a post-hoc BFCL power claim;
- expose per-stratum covariance sources:
  - SWE: historical calibration, rank<=3;
  - BFCL: Formal group differences, rank<=7, PSD-screened.

### 12.3 Formal evaluator

Remove the calibration-power gate from `primary_supported`. Add:

```text
primary_supported
primary_power_context
swe_historical_power_context
bfcl_prior_power = NOT_ESTABLISHED
post_hoc_power_computed = false
bfcl_variance_source = FORMAL_GROUP_DIFFERENCES
swe_variance_source = HISTORICAL_CALIBRATION_CONTEXT
confirmatory_decisions_emitted
claim_status
power_context_limited
```

Completeness still required for confirmatory decisions; low power does not stop evaluation.

### 12.4 Archive / Manifest

Add/retain:

```text
sap_version
sap_sha256
stratum
analysis_role = FORMAL | EVALUATION
right_censoring_status
```

Archive requirements:

- 96 SWE Formal runs + 96 BFCL Formal runs = 192;
- no BFCL Calibration archive is required;
- SWE historical 72-run calibration remains a separate immutable legacy source, not part of v1.1 Formal archive;
- exact `SAP_SHA256` equality, not merely a 64-hex format.

### 12.5 Current v1.1 PR gaps

| Area | Required |
|---|---|
| Protocol | bind SAP v1.1 hash and formal-first fields |
| Backend | no BFCL calibration; SWE historical context separate; no power gate |
| Evaluator | remove calibration power gate; expose power context; no post-hoc power |
| Covariance | SWE rank<=3 historical; BFCL rank<=7 formal; no substitution |
| Archive | 96+96 formal; no BFCL calibration; exact SAP hash |
| Manifest | SAP v1.1, analysis_role, right-censoring |
| Schema | require v1.1 binding fields |

---

## 13. Reproducibility and hash

### 13.1 SAP identity

The SAP identity is the SHA-256 of the UTF-8 bytes of this Markdown file:

```text
phase5-dual-stratum-sap-v1.1.md
```

A sidecar file `phase5-dual-stratum-sap-v1.1.md.sha256` contains the exact hash. M6 must bind it as `statistical_binding.sap_sha256`.

### 13.2 Reproducibility

```text
bootstrap resamples = 10,000
bootstrap seed      = 20261201
permutation         = exact 2^8 Group sign-flip
test                = paired two-sided t, df=7
SWE historical context = retained, not relabeled
BFCL calibration = none
```

### 13.3 Canonical SAP binding payload

```json
{
  "sap_version": "phase5.dual-stratum-sap.v1.1",
  "primary_contrast": "A3_vs_A0",
  "primary_test": "TWO_SIDED_PAIRED_T_GROUP_LEVEL",
  "primary_df": 7,
  "primary_family": "HOLM_ACROSS_TWO_STRATA",
  "secondary_family": "HOLM_WITHIN_FOUR_TESTS_HIERARCHICAL",
  "exploratory_family": "BH_FDR_0_05",
  "system_reference_family": "HOLM_FOUR_TESTS",
  "stratum_model": "SEPARATE_RANDOM_GROUP_MODELS_NO_POOLING",
  "formal_n_per_stratum": 8,
  "formal_runs": 192,
  "calibration_power_gate_for_data_collection": false,
  "swe_historical_calibration_identity": "EXISTING_SWE_72_RUN_CALIBRATION_ARCHIVES_AND_MANIFESTS",
  "bfcl_calibration_status": "CANCELLED_NOT_EXECUTED",
  "bfcl_prior_power_guarantee": false,
  "post_hoc_power_claim_allowed": false,
  "swe_variance_substitutes_for_bfcl": false,
  "interaction": "BFCL_MINUS_SWE_WELCH_DESCRIPTIVE",
  "right_censoring": "OBSERVED_TURNS_NO_IMPUTATION",
  "pooling": "FORBIDDEN"
}
```

---

## 14. Final statement

```text
SAP_STATUS = FINAL_M4_BINDING
SWE_HISTORICAL_CALIBRATION = RETAINED_IMMUTABLE
BFCL_CALIBRATION = CANCELLED_NOT_EXECUTED
FORMAL_RUNS = 192
GPU_CAMPAIGN = NOT_AUTHORIZED
FORMAL_EXECUTION = NOT_AUTHORIZED
```

This SAP defines the Formal-First inferential contract. Formal data collection is not blocked by calibration power; power limitations constrain the final wording, not the collection of the 192-run dataset. All claims remain conditional on complete Groups, exact artifacts and M1 execution authorization.
