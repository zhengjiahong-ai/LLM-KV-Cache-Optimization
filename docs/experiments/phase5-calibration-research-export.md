# Phase 5 Calibration Research Export (M6)

## Scope

This export is the read-only M6 handoff requested after M1 accepted the
72-run SWE Calibration corpus and declined to authorize the Formal Campaign.
It does not modify an algorithm, rerun a GPU cell, change the frozen
statistics, or relabel Calibration observations as Formal evidence.

The immutable per-run archives remain the source of truth.  The exporter
validates all 72 archives, binds each full `native-evidence.json` stream by
SHA-256, and creates compact JSONL tables for M4 analysis.

## Command

```bash
python scripts/spikes/export_phase5_calibration_research.py \
  --catalog artifacts/phase5-swe-calibration-72-run-catalog-nec-ready-12c02d6e.json \
  --analysis artifacts/phase5-swe-calibration-analysis-3b389846.json \
  --output-root artifacts/phase5-swe-calibration-research-export-<git-short-sha>
```

The command prints one progress line per validated run.  It is CPU-only.

## Tables

| File | Purpose |
|---|---|
| `run-metrics.jsonl` | 72 raw run totals: N, E, C, E-C, N-C, two explicitly named APC ratios, mechanism counts, archive bytes and missing service-metric status |
| `request-nec.jsonl` | Request-level independently materialized N/E/C and E provenance |
| `group-system-means.jsonl` | Three-repeat mean for each of 4 Groups × 6 systems |
| `group-paired-differences.jsonl` | All 15 system pairs per Group; direction is always left minus right |
| `native-evidence-inventory.jsonl` | Full-archive path/hash, complete event-stream hash, event counts and same-clock-domain spans |
| `native-mechanism-events.jsonl` | Read-only mechanism subset: timers, decisions, bindings, pressure boundaries, plans and outcomes. Large APC/snapshot payloads stay in the bound source archives; their N/E/C and content-identity projections are provided separately |
| `decision-chains.jsonl` | Decision → Binding → SelectionPlan → PhysicalOutcome join |
| `candidate-scoring.jsonl` | Forced-release candidate rows plus selection-trace scores, ordering branch and snapshot identity when observed |
| `physical-content-identities.jsonl` | Physical block dispositions with stable Native cache keys when observable |
| `candidate-exposure.jsonl` | Legal candidate space, multi-candidate exposure, downstream reuse opportunity and explicit non-causal attribution boundary |
| `manifest.json` | Input identities, table counts/hashes and research boundaries |

## Evidence boundaries

- Native block IDs are process-local.  Cross-run victim comparisons use an
  observed `native_cache_key` when available.  Missing stable content identity
  is reported as `NOT_ESTABLISHED`; block IDs are never treated as cross-run
  identity.
- Timestamp spans are calculated only within one declared clock domain.
  Cross-domain subtraction is prohibited.
- The archived controller report does not contain every frozen serving metric.
  Unavailable latency, throughput or GPU-hour values are marked not observable
  and are not imputed.
- The DVA selection trace preserves H=60 scores and victim predictions.  The
  current archive does not preserve the complete feature snapshot needed to
  recompute H=30/120 at every decision.  The exporter records that limitation
  instead of reconstructing future or missing Timer state.
- Candidate exposure can establish observed ordering, selection, physical
  outcome and downstream reuse opportunity.  It does not establish that one
  eviction caused a later recomputation.

## Status

Successful export status is `PASS_READ_ONLY_RESEARCH_EXPORT` with both
`formal_execution_authorized=false` and `gpu_execution_performed=false`.
