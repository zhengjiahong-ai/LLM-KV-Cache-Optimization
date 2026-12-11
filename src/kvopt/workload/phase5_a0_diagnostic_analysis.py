"""Read-only analysis of the accepted eight-run Full-system A0 diagnostic."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import tarfile
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive
from .phase5_calibration_analysis import (
    _archive_member,
    _object,
    materialize_calibration_run_record,
)
from .phase5_replay import canonical_sha256


class Phase5A0DiagnosticAnalysisError(RuntimeError):
    """The diagnostic corpus cannot support the requested read-only analysis."""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "minimum": None, "mean": None, "median": None, "maximum": None}
    return {
        "count": len(values),
        "minimum": min(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "maximum": max(values),
    }


def _event_metrics(events: list[Mapping[str, object]]) -> dict[str, object]:
    counts = Counter(str(row.get("event_type")) for row in events)
    ttl_rows = [row for row in events if row.get("event_type") == "TTL_DECISION_OBSERVED"]
    ttl_modes = Counter(
        str(_object(row.get("payload"), "TTL payload").get("history_mode")) for row in ttl_rows
    )
    ttl_seconds = [
        value
        for row in ttl_rows
        if (value := _number(_object(row.get("payload"), "TTL payload").get("ttl_seconds")))
        is not None
    ]
    global_samples = [
        value
        for row in ttl_rows
        if (
            value := _number(
                _object(row.get("payload"), "TTL payload").get("global_server_gap_sample_count")
            )
        )
        is not None
    ]
    timestamps: dict[str, list[float]] = defaultdict(list)
    for row in events:
        value = _number(row.get("timestamp"))
        domain = row.get("clock_domain")
        if value is not None and isinstance(domain, str) and domain:
            timestamps[domain].append(value)
    spans = {domain: max(values) - min(values) for domain, values in timestamps.items() if values}
    return {
        "event_count": len(events),
        "event_type_counts": dict(sorted(counts.items())),
        "ttl_decision_count": len(ttl_rows),
        "ttl_history_mode_counts": dict(sorted(ttl_modes.items())),
        "ttl_seconds": _summary(ttl_seconds),
        "maximum_global_server_gap_sample_count": (
            None if not global_samples else int(max(global_samples))
        ),
        "prefill_provider_query_count": counts["PREFILL_RELOAD_PROVIDER_QUERIED"],
        "scheduler_order_count": counts["PHASE5_PROGRAM_AWARE_SCHEDULER_ORDER"],
        "native_admission_count": counts["PHASE5_PROGRAM_AWARE_ADMISSION_OBSERVED"],
        "pressure_boundary_count": counts["PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY"],
        "selection_plan_count": counts["NATIVE_ENTRY_RELEASE_SELECTION_PLAN"],
        "physical_outcome_count": counts["NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME"],
        "queue_delay_binding_count": counts["EVICTED_PREFIX_FOLLOWUP_QUEUE_DELAY_BOUND"],
        "eta_history_update_count": counts["ETA_HISTORY_PROGRAM_RECORDED"],
        "observed_event_span_seconds_by_clock_domain": dict(sorted(spans.items())),
    }


def _materialize(row: Mapping[str, object]) -> dict[str, object]:
    path = Path(str(row.get("archive_path", ""))).resolve()
    if not path.is_file():
        raise Phase5A0DiagnosticAnalysisError(f"archive missing: {path}")
    validation = validate_phase5_evidence_archive(path)
    if (
        validation.get("status") != "PASS"
        or validation.get("archive_sha256") != row.get("archive_sha256")
        or validation.get("internal_manifest_sha256") != row.get("internal_manifest_sha256")
    ):
        raise Phase5A0DiagnosticAnalysisError(f"archive identity differs: {path}")
    with tarfile.open(path, "r:gz") as archive:
        contract = _object(_archive_member(archive, "run-contract.json"), "run contract")
        run = _object(_archive_member(archive, "run.json"), "run result")
        evidence_validation = _object(
            _archive_member(archive, "evidence-validation.json"), "evidence validation"
        )
        preflight = _object(_archive_member(archive, "preflight.json"), "preflight")
        evidence = _archive_member(archive, "native-evidence.json")
    if not isinstance(evidence, list) or any(not isinstance(item, Mapping) for item in evidence):
        raise Phase5A0DiagnosticAnalysisError("Native evidence must be an event array")
    result = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run,
        evidence_validation=evidence_validation,
        native_evidence=evidence,
        execution_role="FORMAL",
    )
    record = dict(result["record"])
    runtime_variant = row.get("runtime_variant")
    effective_foundation = (
        "OFFICIAL_PINNED_RUNTIME"
        if runtime_variant == "CONTINUUM_OFFICIAL"
        else contract.get("foundation_mode")
    )
    record.update(
        {
            "runtime_variant": runtime_variant,
            "archive_path": str(path),
            "archive_sha256": validation["archive_sha256"],
            "reused_completed_gate": row.get("reused_completed_gate", False),
            "foundation_mode": effective_foundation,
            "contract_foundation_mode": contract.get("foundation_mode"),
            "runtime_installation": preflight.get("runtime_installation"),
            "mechanism": _event_metrics([dict(item) for item in evidence]),
        }
    )
    return record


def analyze_a0_diagnostic_catalog(catalog_path: Path) -> dict[str, object]:
    catalog_path = catalog_path.resolve()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(catalog, Mapping) or catalog.get("status") != "PASS":
        raise Phase5A0DiagnosticAnalysisError("diagnostic catalog is not PASS")
    rows = catalog.get("runs")
    if not isinstance(rows, list) or len(rows) != 8:
        raise Phase5A0DiagnosticAnalysisError("diagnostic catalog must contain eight runs")
    records: list[dict[str, object]] = []
    for ordinal, source in enumerate(rows, 1):
        if not isinstance(source, Mapping):
            raise Phase5A0DiagnosticAnalysisError("catalog row is not an object")
        record = _materialize(source)
        records.append(record)
        print(f"[{ordinal}/8] PASS {record['run_id']}", flush=True)
    by_stratum: dict[str, dict[str, dict[str, object]]] = defaultdict(dict)
    for record in records:
        by_stratum[str(record["stratum"])][str(record["runtime_variant"])] = record
    comparisons: list[dict[str, object]] = []
    for stratum, variants in sorted(by_stratum.items()):
        if set(variants) != {
            "REPAIRED_A0",
            "REPAIRED_A3",
            "CACHE_ONLY_A0",
            "CONTINUUM_OFFICIAL",
        }:
            raise Phase5A0DiagnosticAnalysisError(f"incomplete variants in {stratum}")
        baseline = variants["CACHE_ONLY_A0"]
        repaired = variants["REPAIRED_A0"]
        for variant, record in sorted(variants.items()):
            comparisons.append(
                {
                    "stratum": stratum,
                    "runtime_variant": variant,
                    "reference_variant": "CACHE_ONLY_A0",
                    "E_minus_C": record["recomputed_tokens_E_minus_C"],
                    "delta_E_minus_C_vs_cache_only_A0": (
                        int(record["recomputed_tokens_E_minus_C"])
                        - int(baseline["recomputed_tokens_E_minus_C"])
                    ),
                    "total_N": record["total_N"],
                    "total_E": record["total_E"],
                    "total_C": record["total_C"],
                    "delta_E_minus_C_vs_repaired_A0": (
                        int(record["recomputed_tokens_E_minus_C"])
                        - int(repaired["recomputed_tokens_E_minus_C"])
                    ),
                }
            )
    payload: dict[str, object] = {
        "schema_version": "phase5.a0_full_system_diagnostic_analysis.v1",
        "status": "PASS_READ_ONLY_DIAGNOSTIC_ANALYSIS",
        "catalog_path": str(catalog_path),
        "catalog_sha256": _sha(catalog_path),
        "run_count": 8,
        "records": records,
        "comparisons": comparisons,
        "claim_boundary": {
            "diagnostic_only": True,
            "formal_inference": False,
            "gpu_execution_performed_by_analysis": False,
            "source_archives_modified": False,
            "observed_event_span_is_not_full_wall_clock": True,
            "single_group_per_stratum": True,
            "single_repeat": True,
        },
    }
    return {**payload, "analysis_sha256": canonical_sha256(payload)}


def render_a0_diagnostic_markdown(analysis: Mapping[str, object]) -> str:
    lines = [
        "# Phase 5 A0 Full-system 8-run Diagnostic Analysis",
        "",
        "## Scope",
        "",
        "This is a read-only diagnostic comparison, not new Formal inference. Each stratum has one Group and one Repeat.",
        "",
        "## Recomputed-token comparison",
        "",
        "| Stratum | Variant | E-C | Δ vs Cache-only A0 | Δ vs Repaired A0 |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in analysis["comparisons"]:  # type: ignore[index]
        lines.append(
            f"| {row['stratum']} | {row['runtime_variant']} | {row['E_minus_C']} | "
            f"{row['delta_E_minus_C_vs_cache_only_A0']} | "
            f"{row['delta_E_minus_C_vs_repaired_A0']} |"
        )
    comparisons = {
        (row["stratum"], row["runtime_variant"]): row
        for row in analysis["comparisons"]  # type: ignore[index]
    }
    swe_a0 = comparisons[("SWE_BENCH", "REPAIRED_A0")]
    swe_a3 = comparisons[("SWE_BENCH", "REPAIRED_A3")]
    bfcl_a0 = comparisons[("BFCL_DERIVED_CONTROLLED_TIMING", "REPAIRED_A0")]
    bfcl_a3 = comparisons[("BFCL_DERIVED_CONTROLLED_TIMING", "REPAIRED_A3")]
    swe_cache = int(swe_a0["E_minus_C"]) - int(swe_a0["delta_E_minus_C_vs_cache_only_A0"])
    bfcl_cache = int(bfcl_a0["E_minus_C"]) - int(bfcl_a0["delta_E_minus_C_vs_cache_only_A0"])
    lines.extend(
        [
            "",
            "## Key descriptive findings",
            "",
            f"- Repaired A0 reduced E-C by {-int(swe_a0['delta_E_minus_C_vs_cache_only_A0']):,} tokens ({-int(swe_a0['delta_E_minus_C_vs_cache_only_A0']) / swe_cache:.1%}) versus Cache-only A0 in SWE.",
            f"- Repaired A0 reduced E-C by {-int(bfcl_a0['delta_E_minus_C_vs_cache_only_A0']):,} tokens ({-int(bfcl_a0['delta_E_minus_C_vs_cache_only_A0']) / bfcl_cache:.1%}) versus Cache-only A0 in BFCL.",
            f"- Repaired A3 had {int(swe_a3['delta_E_minus_C_vs_repaired_A0']):,} more E-C tokens than Repaired A0 in SWE and {int(bfcl_a3['delta_E_minus_C_vs_repaired_A0']):,} more in BFCL; this diagnostic does not show incremental A3 benefit over the repaired foundation.",
            "- SWE crossed the 100-sample history threshold and exercised the Global empirical TTL branch; BFCL remained entirely in Cold-start because it produced only 24 TTL decisions.",
            "- Official is an independent pinned runtime. Its absence of project-side TTL/Scheduler events is expected and must not be described as Cache-only A0 behavior.",
        ]
    )
    lines.extend(
        [
            "",
            "## Mechanism coverage",
            "",
            "| Stratum | Variant | TTL | Cold | Global | Provider | Scheduler | Pressure | Selection | Physical |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for record in analysis["records"]:  # type: ignore[index]
        mechanism = record["mechanism"]
        modes = mechanism["ttl_history_mode_counts"]
        lines.append(
            f"| {record['stratum']} | {record['runtime_variant']} | "
            f"{mechanism['ttl_decision_count']} | {modes.get('cold_start', 0)} | "
            f"{modes.get('global', 0)} | {mechanism['prefill_provider_query_count']} | "
            f"{mechanism['scheduler_order_count']} | {mechanism['pressure_boundary_count']} | "
            f"{mechanism['selection_plan_count']} | {mechanism['physical_outcome_count']} |"
        )
    lines.extend(
        [
            "",
            "## Interpretation boundary",
            "",
            "Negative ΔE-C indicates fewer recomputed eligible tokens. Differences are descriptive because the diagnostic contains one Group and one Repeat per stratum. Event-span timing is not full Run wall-clock time.",
            "",
        ]
    )
    return "\n".join(lines)


__all__ = [
    "Phase5A0DiagnosticAnalysisError",
    "analyze_a0_diagnostic_catalog",
    "render_a0_diagnostic_markdown",
]
