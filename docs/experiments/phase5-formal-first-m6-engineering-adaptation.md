# Phase 5 Formal-First M6 Engineering Adaptation

**Status:** byte-exact M4 SAP v1.1 bound; awaiting joint M4/M6 review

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

The exact tests and claim decisions remain owned by M4 SAP v1.1. The byte-exact
SAP is bound as SHA-256
`6ee55e300d20b66a661e6db4eb0e97131b8ca20050aa729c6b56f8a0049df4d3`.
The protocol remains non-executable pending joint review, M1 Freeze and a
separate authorization bound to the final Execution Manifest.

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

1. Complete joint M4/M6 review of the exact v1.1 binding.
2. Produce one unified Freeze and obtain M1 authorization bound to its Execution
   Manifest before any GPU process starts.
