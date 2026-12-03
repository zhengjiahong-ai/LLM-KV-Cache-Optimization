# Phase 5 Dual-Stratum M4/M6 Joint Acceptance

**Date:** 2026-12-03
**Status:** PASS — ready for M1 read-only confirmation
**Execution authorization:** none

## Bound identities

```text
Protocol ID:
phase5-dual-stratum-six-system-v2

SAP version:
phase5.dual-stratum-sap.v1

SAP SHA-256:
74bb4eded77686866a56e3afb0d28bb98d19b142f319efbef1ef30ef20d4fb89

M4 final review basis HEAD:
45e2924bcb2fc350b2299929d9eb1f9d26499a9d
```

The SAP Markdown and sidecar are byte-exact. The Protocol, Calibration
Backend, Formal Evaluator, v2 Manifest and Archive paths bind the same digest.

## Accepted engineering mapping

- two independent workload strata with no pooled common effect;
- 144 Calibration runs and 192 Formal/Evaluation runs;
- Group-level paired two-sided t-test with `df=7`;
- exact sign-flip sensitivity and 10,000-resample Group bootstrap interval;
- Primary and Secondary Holm families, hierarchical Secondary gate,
  Exploratory BH-FDR and separate System Reference Holm family;
- frozen family membership under missing or incomplete strata;
- separate variance, 8x8 covariance, rank, eigenvalue PSD and power outputs;
- descriptive BFCL-minus-SWE Welch interaction;
- observed-turn right-censoring with no future-request imputation;
- byte-exact SAP identity in Run Input, Run Result, Archive Envelope and
  whole-campaign Archive validation;
- legacy SWE-only v1 archive compatibility isolated from the new v2 path.

## M4 conditional-review closure

```text
SAP_HASH_BINDING = PASS
PRIMARY_FAMILY_FAIL_CLOSED = PASS
SECONDARY_EXPLORATORY_SYSTEM_REFERENCE_FAMILY = PASS
ARCHIVE_MANIFEST_SAP_EXACTNESS = PASS
COVARIANCE_PSD_CHECK = PASS
M4_M6_JOINT_ACCEPTANCE = PASS
```

An incomplete Primary Stratum disables confirmatory decisions in both strata.
Unavailable tests retain their frozen family positions with `p=1.0`. A
well-formed but incorrect SAP digest fails closed at every v2 evidence layer.

## Claim and authorization boundaries

```text
PROTOCOL_STATUS = M4_M6_REVIEWED
M1_SUBMISSION_READY = YES
GPU_CAMPAIGN = NOT_AUTHORIZED
FORMAL_EXECUTION = NOT_AUTHORIZED
```

Calibration is not Formal evidence. BFCL Derived remains controlled synthetic
timing only. M0--M5 are observational mechanism evidence and do not establish
causal eviction, downstream recomputation or algorithmic benefit.

M1 must complete read-only confirmation and freeze the protocol before any
execution authorization can be considered.
