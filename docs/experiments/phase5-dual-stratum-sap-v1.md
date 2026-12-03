# Phase 5 Dual-Stratum Statistical Analysis Plan (SAP)

**SAP ID:** `phase5.dual-stratum-sap.v1`  
**Version:** `1.0-final-m4-binding`  
**Status:** FINAL M4 SAP BINDING — engineering pending; not execution authorization  
**Date:** 2026-12-03  
**Owner:** M4 (research design, estimands, statistical analysis)  
**Engineering counterpart:** M6  
**Protocol:** `phase5-dual-stratum-six-system-v2` (PR #142)  
**Primary metric:** `recomputed_tokens_E_minus_C` (`E−C`)  
**Independent unit:** Workload Group  
**Execution:** not authorized; no GPU campaign is started by this SAP.

This document is the M4-owned Statistical Analysis Plan for the dual-stratum Phase 5 Formal Campaign. It binds the inferential method; M6 binds the exact file SHA-256 into the protocol, backend, evaluator and archive. It does not modify any frozen Program, Group membership, qualification record, workload or arrival realization.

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
    4 Calibration Groups + 8 Formal Groups
    4 Programs per Group

B = BFCL_DERIVED_CONTROLLED_TIMING
    BFCL Derived Controlled-Timing
    88 qualified independent Programs
    4 Calibration Groups + 8 Evaluation Groups
    4 Programs per Group
```

The two strata are **not pooled as identically distributed samples**. There is no common mean, no common variance, no common degrees of freedom, no fixed-weight combined estimate, and no cross-stratum p-value used as a primary result. BFCL conclusions are limited to the fixed synthetic 1-second controlled-timing schedule and cannot be interpreted as natural tool latency, natural task termination, or natural agent behavior.

---

## 2. Independent unit and analysis population

### 2.1 Unit

The independent unit is the **Workload Group**. Program, Session, Turn, Request, Decision and Repeat are not independent samples and are never used as the primary inferential unit.

Within a Group, the six systems are paired on the same frozen workload, arrival realization and pressure conditions. Repeat 1 and Repeat 2 are repeated measurements of the same Group/System, not new Groups.

### 2.2 Formal population

Per stratum:

```text
SWE: SWE_G05 ... SWE_G12  (8 Groups)
BFCL: BFCL_DERIVED_G04, G05, G12, G13, G16, G17, G21, G22 (8 Groups)
```

A Group enters the primary analysis only if all six systems have both frozen Formal repeats with finite PASS values. No outcome-dependent exclusion, no replacement Group, no imputation and no reuse of Calibration Groups are allowed.

If fewer than 8 complete Groups remain in a stratum:

```text
FORMAL_STRATUM_STATUS = INCOMPLETE_OR_UNDERPOWERED
CONFIRMATORY_CLAIM = NOT_PERMITTED
```

and the stratum is reported descriptively.

### 2.3 Calibration

Per stratum:

```text
4 Calibration Groups × 6 Systems × 3 Repeats = 72 runs
both strata = 144 Calibration runs
```

Calibration estimates variance, MDE and power. It is never Formal evidence, never relabeled as Formal, and never reused as a Formal Group.

Formal:

```text
8 Groups × 6 Systems × 2 Repeats = 96 runs per stratum
192 Formal runs for both strata
```

Project total: 144 + 192 = 336 runs.

---

## 3. Estimands

### 3.1 Group-level paired difference

For each stratum `s`, Group `g`, repeat `r`, and contrast `(k vs A0)`:

```text
D_{s,g,r}(k, A0) = Y_{s,g,r,k} − Y_{s,g,r,A0}
```

where `Y` is the Group-level `E−C` metric for that run.

When two Formal repeats exist:

```text
D_{s,g}(k, A0) = (D_{s,g,1} + D_{s,g,2}) / 2
```

### 3.2 Stratum-specific estimand

```text
Δ_s(k, A0) = (1 / G_s) Σ_{g=1..G_s} D_{s,g}(k, A0)
```

with `G_s = 8` Formal Groups per stratum. Groups receive equal weight; Programs, Sessions and Requests do not.

Positive `Δ` means the candidate has more recomputation than A0; negative means less. Lower `E−C` is better.

### 3.3 No pooled estimand

There is no `Δ_SWE+BFCL`, no fixed-weight average, no "overall treatment effect" and no pooled confidence interval. A cross-stratum summary may be displayed descriptively only, clearly labelled as non-estimable as a common population effect.

---

## 4. Hypothesis hierarchy and primary test

### 4.1 Primary hypothesis

```text
Primary contrast: A3_SUFFIX vs CONTINUUM_ADAPTED (A0)
Direction: A3 < A0 on E−C is improvement
```

The primary hypothesis is evaluated **within each stratum separately**:

```text
H0_s: Δ_s(A3, A0) >= 0
H1_s: Δ_s(A3, A0) < 0
```

with a two-sided test reported for the estimate and a directional claim only when the estimate is negative and the adjusted test supports it.

### 4.2 Primary family

```text
Primary family = {
  SWE: A3 vs A0,
  BFCL: A3 vs A0
}
```

Holm correction is applied across the two stratum-specific primary tests at family-wise `α = 0.05`.

A stratum is **primary-supported** only when:

```text
Holm-adjusted two-sided p < 0.05
AND
Δ_s(A3, A0) < 0
AND
the 95% CI excludes 0 on the negative side
```

There is no requirement that both strata be significant. A claim is made only for the stratum that is supported. No pooled claim follows from one or both.

### 4.3 Primary test statistic

For each stratum:

```text
paired two-sided t-test on the 8 Group-level differences D_{s,g}
df = 8 − 1 = 7
```

Primary test procedure:

1. paired t-test on the 8 group-level differences;
2. exact paired sign-flip permutation p-value (2^8 = 256 assignments) as a pre-registered sensitivity check;
3. 10,000-resample Group bootstrap 95% CI as the interval report;
4. if the t-test is degenerate because all differences are zero, report `DEGENERATE_ZERO_VARIANCE` and do not claim an effect.

The t-test is primary because it is the test used by the frozen power calculation. The permutation test is not substituted after seeing the result; it is a pre-registered sensitivity analysis. Bootstrap is not used to select a more favorable p-value.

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

## 5. Dual-stratum variance model

### 5.1 Separate models

For each stratum `s`, the calibration paired differences are modelled as:

```text
d_{s,g,r} = μ_s + b_{s,g} + ε_{s,g,r}
b_{s,g} ~ (0, σ²_b,s)
ε_{s,g,r} ~ (0, σ²_r,s)
```

No stratum fixed effect is estimated in a pooled model. The two strata are fit separately.

### 5.2 Calibration variance components

With `G_s = 4`, `R = 3`:

```text
SS_between,s = Σ_g (mean_r d_{s,g,r} − mean_g mean_r d_{s,g,r})²
SS_within,s  = Σ_g Σ_r (d_{s,g,r} − mean_r d_{s,g,·})²

σ²_r,s = SS_within,s / 8
σ²_b,s = max(0, SS_between,s / 3 − σ²_r,s / 3)
formal group-mean variance = σ²_b,s + σ²_r,s / 2
```

Degrees of freedom per stratum:

```text
df_between = 3
df_within  = 8
df_total   = 11
```

The two strata have separate `σ²_b`, `σ²_r`, MDE, power and covariance. There is no pooled `df=6/16` and no common-variance model.

### 5.3 Formal analysis variance

The Formal primary test uses the 8 Group-level differences; its intervals and p-values use `df=7`. Calibration variance is used for power/MDE and for the pre-registered variance upper bound, not as a substitute for the Formal group-level variance.

### 5.4 Covariance and PSD

For each stratum, the eight pre-registered contrasts have an 8×8 covariance. With four Calibration Groups, the centered group-difference space has dimension at most 3:

```text
rank(Σ_s) <= G_s − 1 = 3
```

Therefore:

- no direct inversion;
- no assumption of full rank;
- no use of a singular covariance to produce an inflated precision;
- project to the PSD cone;
- use a pseudoinverse or simulation, not `inv(Σ)`;
- report the rank and the condition/PSD status;
- use the maximum candidate-contrast variance for sizing.

The interaction covariance is the sum of the two independent stratum variances:

```text
Var(Δ_B − Δ_S) = Var(Δ_B) + Var(Δ_S)
```

No cross-stratum covariance is estimated because the Groups are independent.

### 5.5 Low degrees of freedom and small samples

- No z-approximation.
- No asymptotic normal p-value with `df<7`.
- Use t, exact sign-flip permutation and Group bootstrap.
- Report the small-sample interval and the low-df warning.
- Do not shrink, pool or borrow variance across strata to manufacture precision.
- A variance component truncated at zero is reported as truncated; uncertainty is taken from the bootstrap upper bound, not treated as known zero.

---

## 6. Stratum interaction

### 6.1 Definition

For each contrast:

```text
I(k, A0) = Δ_BFCL(k, A0) − Δ_SWE(k, A0)
```

### 6.2 Estimation

The two stratum estimates use independent Groups. The variance is:

```text
Var(I) = Var(Δ_BFCL) + Var(Δ_SWE)
```

Report:

- `I` estimate;
- 95% CI;
- Welch–Satterthwaite degrees of freedom;
- two-sided Welch p-value;
- per-stratum estimates and CIs;
- explicit `INTERACTION_IS_DESCRIPTIVE` marker.

### 6.3 Claim status

The interaction is **not** part of the primary confirmatory family and is not used to rescue or qualify a failed primary result. It is a pre-specified descriptive/secondary analysis. With 8 Groups per stratum, it is not powered for a confirmatory interaction claim.

A non-significant interaction does not establish that the strata have the same effect. A significant interaction does not establish a natural-timing difference; BFCL remains controlled-timing only.

---

## 7. Secondary, exploratory and system-reference families

### 7.1 Hierarchical gate

Secondary hypotheses are tested only within a stratum whose primary `A3 vs A0` result is supported. If the primary is not supported in a stratum, the secondary results in that stratum are reported as descriptive only, not confirmatory.

This prevents a secondary contrast from becoming the de facto primary after a failed primary.

### 7.2 Secondary family

```text
Secondary:
  A1 vs A0      (both strata)
  DVA-ER vs A3  (both strata)
```

Four tests total. Holm correction within the secondary family at `α = 0.05`. A secondary claim is made only if:

```text
primary supported in that stratum
AND Holm-adjusted p < 0.05
AND direction is pre-specified and consistent
```

The secondary family is not pooled with the primary family.

### 7.3 Exploratory family

```text
Exploratory:
  DVA-ER vs A0  (both strata)
  A1 vs A3      (both strata)
```

Four tests. Benjamini–Hochberg FDR at `0.05`, reported as exploratory. No confirmatory claim, no "winner" selection.

### 7.4 System-reference family

```text
System reference:
  Native vs A0       (both strata)
  Official vs A0     (both strata)
```

Four tests. Holm at `α = 0.05`, separate from the algorithm families. These are system-context comparisons, not cost-aware algorithm superiority claims. Official is a separate system/environment and cannot be interpreted as a clean algorithm effect.

### 7.5 Multiplicity summary

| Family | Tests | Control | Claim |
|---|---:|---|---|
| Primary A3/A0 | 2 (one per stratum) | Holm, α=.05 | Confirmatory, stratum-specific |
| Secondary | 4 | Holm, α=.05, hierarchical | Confirmatory only after primary in that stratum |
| Exploratory | 4 | BH FDR .05 | Exploratory |
| System reference | 4 | Holm, α=.05 | System context only |
| Interaction | 1 per contrast | None | Descriptive |
| M0–M5 | — | None | Descriptive mechanism |

No adaptive alpha, no optional stopping and no post-hoc family redefinition.

---

## 8. Right-censoring and missing data

### 8.1 SWE

Current frozen SWE data contain 2 Natural Terminal and 46 Right-Censored Programs.

Primary analysis:

- include every qualified Session with valid observed Turns;
- never impute future Turns;
- never treat a right-censored Session as naturally complete;
- use the Group-level observed metric.

Sensitivity:

```text
SWE_RIGHT_CENSORING_SENSITIVITY = NOT_ESTIMABLE
reason = ONLY_2_NATURAL_TERMINAL_PROGRAMS_CANNOT_FORM_A_FOUR_PROGRAM_GROUP
```

The sensitivity is not replaced by a Program-level significance test and not made estimable by lowering the four-Program Group rule.

### 8.2 BFCL Derived

BFCL Derived is controlled timing:

```text
SOURCE_TERMINAL_UNKNOWN
REPLAY_TRACE_EXHAUSTED
SYNTHETIC_CONTROLLED_NOT_SOURCE_OBSERVED
```

All observed synthetic Sessions are included up to the frozen replay boundary. No future request is synthesized. No natural completion, natural tool delay or natural task termination claim is made. A right-censoring sensitivity that would require natural terminal status is

```text
BFCL_NATURAL_CENSORING_SENSITIVITY = NOT_APPLICABLE
```

and the controlled-timing status is reported for every BFCL estimate.

### 8.3 Missing runs

A Group is complete only if all six systems have both Formal repeats with PASS values.

- Missing or non-finite metric: Group excluded from the complete-case primary analysis with the reason recorded.
- No imputation, no best-case/worst-case fill, no carrying forward a Calibration value.
- If fewer than 8 complete Groups remain in a stratum: no confirmatory claim for that stratum.
- Failed runs are retained in the archive and reported; they are not silently deleted.

---

## 9. Metrics and mechanism analysis

### 9.1 Primary and secondary metrics

```text
Primary:       E − C
Secondary:     N − C
               C / E
               C / N
Serving:       TTFT, request latency P50/P95, throughput, completion time
Resources:     GPU memory peak, policy overhead per decision,
               wall time, archive bytes
```

`E`, `C` and `N` must be independently measured/preserved; `E−C` is not replaced by a hit rate.

### 9.2 M0–M5

M0–M5 are collected in full:

```text
M0 candidate exposure
M1 selection divergence
M2 predicted victim divergence
M3 actual physical eviction
M4 downstream recompute
M5 system effect
```

They are **observational/mechanistic**, not execution gates. A null at M1–M4 does not stop the experiment and does not invalidate M5; a positive M1–M4 does not establish causality.

Claim boundary:

```text
eviction_causal_attribution = NOT_ESTABLISHED
downstream_recompute_attribution = NOT_ESTABLISHED
algorithmic_benefit_claim = NOT_ESTABLISHED
```

unless a separately frozen causal design is added.

---

## 10. Power, MDE and decision rules

### 10.1 MDE

Per stratum:

```text
MDE_s = max(512 tokens,
            0.05 × calibration Native Group mean E−C in stratum s)
```

MDE is computed from Calibration, frozen before Formal, and never changed after seeing Formal outcomes.

### 10.2 Power calculation

Per stratum, per contrast:

```text
noncentral t
α = 0.05 / family size for the relevant family
power target = 0.80
df = N − 1 for the Formal group-level test
σ²_d = calibration formal-group-mean variance upper bound
ncp = MDE_s / sqrt(σ²_d / N)
```

The power calculation is stratum-specific. There is no pooled power and no cross-stratum average.

### 10.3 Fixed N

```text
Formal N = 8 Groups per stratum
```

This is the materialized capacity. No adaptive sample-size increase is part of this SAP. If Calibration indicates that N>8 is required:

```text
FORMAL_STRATUM_UNDERPOWERED
→ no confirmatory claim
→ return to M1 for a data-size decision
```

The remaining eight Formal Groups are not repurposed as extra Calibration Groups.

### 10.4 Power status

Report per stratum and per contrast:

- point-variance power;
- bootstrap-upper-bound power;
- MDE;
- required N at 0.80;
- whether the required N exceeds 8;
- whether the contrast is confirmatory, secondary, exploratory or descriptive.

If the primary `A3 vs A0` required N exceeds 8, the primary Formal analysis is **underpowered** and no confirmatory claim is permitted, regardless of the observed p-value.

---

## 11. Decision rules and claim boundaries

### 11.1 Confirmatory

Only the following can be confirmatory:

```text
Primary A3 vs A0 within each stratum,
after Holm across the two strata,
and only if all completeness and power conditions hold.
```

Secondary can be confirmatory only after the primary gate in that stratum and after Holm in the secondary family.

### 11.2 Descriptive

```text
Stratum interaction
M0–M5 mechanism levels
N−C, C/E, C/N
Serving metrics
Resource metrics
System-reference contrasts
```

Descriptive results are reported with estimates and uncertainty but are not used to claim a winner.

### 11.3 Exploratory

```text
DVA-ER vs A0
A1 vs A3
```

Exploratory results are hypothesis-generating only.

### 11.4 Non-claims

```text
No pooled SWE+BFCL effect.
No natural-timing claim for BFCL.
No natural-termination claim for BFCL.
No equivalence claim when the test is underpowered.
No causal physical/downstream claim from system-level association.
No Official-vs-A0 algorithm claim without environment attribution.
```

---

## 12. M6 engineering binding

The following fields must be present in the protocol, backend, evaluator, manifests and archive. Names are normative for M6.

### 12.1 Protocol `statistical_binding`

```json
{
  "sap_version": "phase5.dual-stratum-sap.v1",
  "sap_sha256": "<sha256 of the SAP Markdown file>",
  "sap_status": "FINAL_M4_BINDING",
  "primary_test": "TWO_SIDED_PAIRED_T_GROUP_LEVEL",
  "primary_family": ["SWE_BENCH:A3_vs_A0", "BFCL_DERIVED_CONTROLLED_TIMING:A3_vs_A0"],
  "primary_multiplicity": "HOLM_ACROSS_TWO_STRATA",
  "secondary_family": ["A1_vs_A0", "DVA_vs_A3"],
  "secondary_multiplicity": "HOLM_WITHIN_FOUR_TESTS_HIERARCHICAL",
  "exploratory_multiplicity": "BH_FDR_0_05",
  "stratum_model": "SEPARATE_RANDOM_GROUP_MODELS_NO_POOLING",
  "interaction": "BFCL_MINUS_SWE_WELCH_DESCRIPTIVE",
  "small_sample": "PAIRED_T_PERMUTATION_BOOTSTRAP_NO_Z",
  "covariance": "PER_STRATUM_PSD_RANK_LE_3",
  "right_censoring": "OBSERVED_TURNS_NO_IMPUTATION",
  "confirmatory_set": ["SWE_BENCH:A3_vs_A0", "BFCL_DERIVED_CONTROLLED_TIMING:A3_vs_A0"],
  "formal_n_per_stratum": 8
}
```

`statistical_binding.status` must change from `PENDING_M4_FINAL_SAP_HASH` to `FINAL_M4_BINDING` only after the hash is verified.

### 12.2 Calibration backend output

`estimate_dual_stratum_calibration` must add, per contrast and per stratum:

```text
sap_sha256
mean_difference
sigma_between_squared
sigma_repeat_squared
formal_group_mean_variance
df_between = 3
df_within = 8
contrast_covariance_8x8
covariance_rank
covariance_psd_status
mde
power_by_n
required_n
inferential_status = FINAL_SAP_BOUND
```

No `PENDING_M4_FINAL_SAP_BINDING` in the final output.

### 12.3 Formal evaluator output

`analyze_dual_stratum_formal_groups` must produce, per stratum:

```text
stratum
primary_contrast = A3_vs_A0
primary_estimate_delta
primary_ci95
primary_t
primary_df = 7
primary_p_two_sided
primary_p_holm
primary_supported
secondary_results
exploratory_results
system_reference_results
interaction_estimate
interaction_ci95
interaction_df
interaction_p
interaction_status = DESCRIPTIVE
claim_status
```

The evaluator must not rename a BFCL stratum to `SWE_BENCH`, must not reuse the SWE label for BFCL, and must not emit confirmatory decisions before `sap_sha256` is bound.

### 12.4 Archive and manifest

Run input/result manifest and archive envelope must add:

```text
sap_sha256
sap_version
stratum
analysis_role = CALIBRATION | FORMAL | EVALUATION
right_censoring_status
```

The archive must validate 144 Calibration runs and 192 Formal runs for the dual-stratum campaign. The legacy 72-run SWE-only calibration archive may remain accepted only as a separate legacy path, never as a dual-stratum primary archive.

### 12.5 Current PR #142 gaps to close

| Area | Current state | Required |
|---|---|---|
| Protocol `statistical_binding` | pending / no hash | add SAP version/hash and final status |
| Calibration backend | per-stratum means and variance, no covariance/PSD/power/MDE | add 8×8 covariance, rank/PSD, MDE, power, required N, SAP hash |
| Formal evaluator | per-stratum descriptive; no primary/multiplicity | add primary test, Holm, secondary/exploratory, claim status |
| Evaluator labels | normalizes each stratum to `SWE_BENCH` before analysis | preserve `stratum` labels; separate evaluator or relabel after analysis |
| Interaction | descriptive estimate only | add CI, Welch df, p, explicit descriptive status |
| Archive | run counts 72/144, 96..192 | dual 144/192; add SAP hash/version/stratum/analysis role |
| Manifest | strata accepted; no SAP fields | add SAP hash/version, analysis role, right-censoring status |
| Schema | `statistical_binding` generic | require SAP hash and the binding fields above |

---

## 13. Reproducibility and hash

### 13.1 SAP identity

The SAP identity is the SHA-256 of the UTF-8 bytes of this Markdown file:

```text
phase5-dual-stratum-sap-v1.md
```

A sidecar file `phase5-dual-stratum-sap-v1.md.sha256` contains the exact hash.

M6 must bind the hash into the protocol as `statistical_binding.sap_sha256`. Any content change requires a new version and a new hash; no silent edit of a bound SAP is permitted.

### 13.2 Reproducibility

```text
bootstrap resamples = 10,000
bootstrap seed      = 20261201
permutation         = exact 2^8 group sign-flip
test                = paired two-sided t, df=7
MDE                 = max(512, 0.05 × stratum Native Group mean)
power               = noncentral t, target 0.80
```

### 13.3 Canonical SAP binding payload

The following JSON is the machine-readable summary M6 should copy into the protocol/analysis outputs. It is not itself the file hash; `sap_sha256` is the sidecar hash of this Markdown document.

```json
{
  "sap_version": "phase5.dual-stratum-sap.v1",
  "primary_contrast": "A3_vs_A0",
  "primary_test": "TWO_SIDED_PAIRED_T_GROUP_LEVEL",
  "primary_df": 7,
  "primary_family": "HOLM_ACROSS_TWO_STRATA",
  "secondary_family": "HOLM_WITHIN_FOUR_TESTS_HIERARCHICAL",
  "exploratory_family": "BH_FDR_0_05",
  "system_reference_family": "HOLM_FOUR_TESTS",
  "stratum_model": "SEPARATE_RANDOM_GROUP_MODELS_NO_POOLING",
  "calibration_df": {"between": 3, "within": 8},
  "formal_n_per_stratum": 8,
  "interaction": "BFCL_MINUS_SWE_WELCH_DESCRIPTIVE",
  "covariance": "PER_STRATUM_PSD_RANK_LE_3",
  "right_censoring": "OBSERVED_TURNS_NO_IMPUTATION",
  "swe_censoring_sensitivity": "NOT_ESTIMABLE",
  "bfcl_timing": "CONTROLLED_SYNTHETIC_1S_ONLY",
  "pooling": "FORBIDDEN",
  "confirmatory_claims": "PRIMARY_ONLY_AFTER_COMPLETENESS_AND_POWER"
}
```

---

## 14. Final statement

```text
SAP_STATUS = FINAL_M4_BINDING
FORMAL_EXECUTION = NOT_AUTHORIZED
GPU_CAMPAIGN = NOT_AUTHORIZED
```

This SAP defines the inferential contract for the dual-stratum campaign. It does not assert that the campaign has been executed or that the systems differ. All claims remain conditional on complete Groups, the pre-registered power criteria, the frozen artifacts and the M1 execution authorization.
