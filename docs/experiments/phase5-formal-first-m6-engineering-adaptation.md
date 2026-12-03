# Phase 5 Formal-First M6 Engineering Adaptation

**Status:** engineering candidate complete; awaiting byte-exact M4 SAP v1.1 binding and joint review

**GPU execution:** not authorized

## Execution shape

The new dispatcher contains Formal work only:

- SWE: 8 Groups × 6 Systems × 2 Repeats = 96 Runs.
- BFCL Derived Controlled-Timing: 8 Groups × 6 Systems × 2 Repeats = 96 Runs.
- Total new GPU work: 192 Runs.

The existing SWE 72-run Calibration remains an immutable historical data source
under its original Archive and Manifest identities. It is not relabelled as SAP
v1.1 data and is not an execution prerequisite. No BFCL Calibration run can be
materialized by the Formal-First entry point.

## Statistical and claim boundaries

The engineering contract preserves the two Strata as distinct statistical
populations and keeps `A3_vs_A0` as Primary. It records that BFCL has no
independent GPU Calibration, no prospective 80% power guarantee, and no right
to a post-hoc power claim. SWE Calibration variance cannot substitute for BFCL
variance. Insufficient power may limit the final claim but does not stop the
collection of the frozen 192 Formal runs.

The exact tests and claim decisions remain owned by M4 SAP v1.1. Until the SAP
Markdown and its SHA-256 are available, the protocol status is
`ENGINEERING_CANDIDATE_AWAITING_M4_SAP_V1_1`; plan materialization fails closed.

## Resource envelope

The budget function counts 16 Runs per System per Stratum and adds one explicit
reserve. With the provisional 1,200-second planning duration per Run, the base
is 64.0 GPU-hours and the 10% planning request is 70.4 GPU-hours. This is a
planning envelope, not an execution authorization. Before M1 Freeze, empirical
per-System/Stratum durations may replace the provisional duration without
changing the 192-run matrix.

## Reused infrastructure

Native Integration, six-System routing, M0–M5 evidence, N/E/C derivation,
physical evidence, per-Run isolation, run-result validation and the existing
Formal evaluator remain reused. The legacy 336-run dual-Stratum protocol and
its SAP v1 binding remain unchanged for provenance and reproducibility.

## Remaining freeze conditions

1. Add the byte-exact M4 SAP v1.1 document and SHA-256.
2. Replace the pending binding in the v3 protocol and advance it through joint
   M4/M6 review.
3. Bind Manifest, Evaluator and Archive validation to that exact digest.
4. Produce one unified Freeze and obtain M1 authorization bound to its Execution
   Manifest before any GPU process starts.
