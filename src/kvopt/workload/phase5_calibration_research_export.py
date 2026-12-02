"""Read-only M6 export of Phase 5 Calibration research evidence.

The export keeps the 72 immutable run archives as the source of truth and
materializes compact, analysis-ready tables.  It never upgrades Calibration
rows to Formal evidence and never fabricates cross-clock timing values.
"""

from __future__ import annotations

import hashlib
import json
import math
import tarfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from pathlib import Path

from kvopt.profiling.phase5_candidate_exposure import evaluate_run_candidate_exposure

from .phase5_calibration import SYSTEM_IDS
from .phase5_calibration_analysis import (
    _catalog_archives,
    materialize_calibration_archive,
)
from .phase5_replay import canonical_sha256

MECHANISM_EVENT_TYPES = frozenset(
    {
        "CONTROLLER_ARMED_TIMER",
        "FORCED_RELEASE_DECISION",
        "FORCED_RELEASE_DECISION_BINDING",
        "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
        "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
        "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY",
    }
)


class CalibrationResearchExportError(RuntimeError):
    """The accepted Calibration corpus cannot be exported losslessly."""


def _object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, Mapping):
        raise CalibrationResearchExportError(f"{label} must be an object")
    return dict(value)


def _member(archive: tarfile.TarFile, name: str) -> object:
    matches = [row for row in archive.getmembers() if Path(row.name).name == name]
    if len(matches) != 1:
        raise CalibrationResearchExportError(f"archive does not contain exactly one {name}")
    handle = archive.extractfile(matches[0])
    if handle is None:
        raise CalibrationResearchExportError(f"archive member {name} is unreadable")
    return json.loads(handle.read())


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _payload(row: Mapping[str, object]) -> dict[str, object]:
    return _object(row.get("payload"), "Native event payload")


def _content_identity_by_block(
    events: Sequence[Mapping[str, object]], *, before_event_index: int
) -> dict[int, dict[str, object]]:
    """Resolve the latest observed stable Native cache key for each block.

    Block IDs are process-local and are never exposed as cross-run identity.
    ``native_cache_keys`` are preferred; a Native hash is retained only as a
    process-scoped fallback and is labelled accordingly.
    """

    result: dict[int, dict[str, object]] = {}
    snapshots = sorted(
        (
            row
            for row in events
            if row.get("event_type") == "VLLM_PREFIX_SNAPSHOT"
            and isinstance(row.get("event_index"), int)
            and int(row["event_index"]) < before_event_index
        ),
        key=lambda row: int(row["event_index"]),
    )
    for row in snapshots:
        payload = _payload(row)
        block_ids = payload.get("block_ids")
        cache_keys = payload.get("native_cache_keys")
        hashes = payload.get("ordered_native_hashes")
        if not isinstance(block_ids, list):
            continue
        identities: list[tuple[str, str]] = []
        if isinstance(cache_keys, list) and all(isinstance(value, str) for value in cache_keys):
            identities = [("NATIVE_CACHE_KEY", value) for value in cache_keys]
        elif isinstance(hashes, list) and all(isinstance(value, str) for value in hashes):
            identities = [("PROCESS_SCOPED_NATIVE_HASH", value) for value in hashes]
        for block_id, (kind, value) in zip(block_ids, identities, strict=False):
            if isinstance(block_id, bool) or not isinstance(block_id, int):
                continue
            result[block_id] = {
                "identity_kind": kind,
                "content_identity": value,
                "source_snapshot_event_index": row["event_index"],
                "source_request_id": row.get("request_id"),
                "source_program_id": row.get("program_id"),
            }
    return result


def _physical_content_rows(
    *, run_id: str, events: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    rows = []
    for event in events:
        if event.get("event_type") != "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME":
            continue
        event_index = event.get("event_index")
        if isinstance(event_index, bool) or not isinstance(event_index, int):
            raise CalibrationResearchExportError("physical outcome lacks event_index")
        payload = _payload(event)
        content = _content_identity_by_block(events, before_event_index=event_index)
        for disposition, field in (
            ("MATCHED", "matched_physical_block_ids"),
            ("UNMATCHED", "unmatched_physical_block_ids"),
            ("HASHLESS", "hashless_physical_block_ids"),
        ):
            block_ids = payload.get(field, [])
            if not isinstance(block_ids, list):
                raise CalibrationResearchExportError("physical block inventory is malformed")
            for block_id in block_ids:
                identity = content.get(block_id, {}) if isinstance(block_id, int) else {}
                rows.append(
                    {
                        "run_id": run_id,
                        "decision_id": payload.get("decision_id"),
                        "frozen_decision_boundary_id": payload.get("frozen_decision_boundary_id"),
                        "outcome_event_index": event_index,
                        "disposition": disposition,
                        "native_block_id_within_run": block_id,
                        **identity,
                        "cross_run_identity_status": (
                            "STABLE_NATIVE_CACHE_KEY"
                            if identity.get("identity_kind") == "NATIVE_CACHE_KEY"
                            else "NOT_ESTABLISHED"
                        ),
                    }
                )
    return rows


def _decision_chains(
    *, run_id: str, system_id: str, events: Sequence[Mapping[str, object]]
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    event_by_index = {
        row["event_index"]: row for row in events if isinstance(row.get("event_index"), int)
    }
    bindings: dict[str, tuple[Mapping[str, object], Mapping[str, object] | None]] = {}
    for event in events:
        if event.get("event_type") != "FORCED_RELEASE_DECISION_BINDING":
            continue
        payload = _payload(event)
        decision_id = payload.get("decision_id")
        if not isinstance(decision_id, str) or decision_id in bindings:
            raise CalibrationResearchExportError("decision binding identity is invalid")
        source_index = payload.get("forced_release_event_index")
        decision_event = event_by_index.get(source_index) if isinstance(source_index, int) else None
        bindings[decision_id] = (event, decision_event)

    outcomes = {}
    for event in events:
        if event.get("event_type") == "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME":
            decision_id = _payload(event).get("decision_id")
            if not isinstance(decision_id, str) or decision_id in outcomes:
                raise CalibrationResearchExportError("physical outcome identity is invalid")
            outcomes[decision_id] = event

    chains = []
    scores = []
    for plan_event in events:
        if plan_event.get("event_type") != "NATIVE_ENTRY_RELEASE_SELECTION_PLAN":
            continue
        plan = _payload(plan_event)
        decision_id = plan.get("decision_id")
        if not isinstance(decision_id, str):
            raise CalibrationResearchExportError("selection plan lacks decision_id")
        outcome_event = outcomes.get(decision_id)
        binding_event, decision_event = bindings.get(decision_id, (None, None))
        outcome = _payload(outcome_event) if outcome_event is not None else {}
        decision = _payload(decision_event) if decision_event is not None else {}
        candidates = decision.get("candidates", [])
        if candidates is not None and not isinstance(candidates, list):
            raise CalibrationResearchExportError("decision candidates are malformed")
        traces = plan.get("selection_trace", [])
        if traces is not None and not isinstance(traces, list):
            raise CalibrationResearchExportError("selection trace is malformed")
        chains.append(
            {
                "run_id": run_id,
                "system_id": system_id,
                "decision_id": decision_id,
                "frozen_decision_boundary_id": plan.get("frozen_decision_boundary_id"),
                "decision_event_index": None
                if decision_event is None
                else decision_event.get("event_index"),
                "binding_event_index": None
                if binding_event is None
                else binding_event.get("event_index"),
                "plan_event_index": plan_event.get("event_index"),
                "outcome_event_index": None
                if outcome_event is None
                else outcome_event.get("event_index"),
                "legal_candidate_count": len(candidates or []),
                "selected_release_count": len(decision.get("selected_releases", []))
                if isinstance(decision.get("selected_releases", []), list)
                else None,
                "selected_native_block_count": len(plan.get("selected_native_block_ids", []))
                if isinstance(plan.get("selected_native_block_ids", []), list)
                else None,
                "matched_physical_block_count": len(outcome.get("matched_physical_block_ids", []))
                if isinstance(outcome.get("matched_physical_block_ids", []), list)
                else None,
                "unmatched_physical_block_count": len(
                    outcome.get("unmatched_physical_block_ids", [])
                )
                if isinstance(outcome.get("unmatched_physical_block_ids", []), list)
                else None,
                "hashless_physical_block_count": len(outcome.get("hashless_physical_block_ids", []))
                if isinstance(outcome.get("hashless_physical_block_ids", []), list)
                else None,
                "chain_status": (
                    "COMPLETE_WITH_FORCED_DECISION"
                    if decision_event is not None and outcome_event is not None
                    else "COMPLETE_NO_FORCED_DECISION"
                    if decision_event is None and outcome_event is not None
                    else "INCOMPLETE"
                ),
            }
        )
        for candidate in candidates or []:
            if not isinstance(candidate, Mapping):
                continue
            candidate_row = dict(candidate)
            program_id = candidate_row.get("program_id")
            prefix_id = candidate_row.get("prefix_id")
            scores.append(
                {
                    "run_id": run_id,
                    "system_id": system_id,
                    "decision_id": decision_id,
                    "source": "FORCED_RELEASE_DECISION",
                    "candidate_program_id": program_id,
                    "candidate_prefix_id": prefix_id,
                    "stable_logical_candidate_identity": canonical_sha256([program_id, prefix_id])
                    if isinstance(program_id, str) and isinstance(prefix_id, str)
                    else None,
                    "score": candidate_row.get("score", candidate_row.get("expected_recompute")),
                    "candidate": candidate_row,
                }
            )
        for trace_ordinal, trace in enumerate(traces or [], start=1):
            if not isinstance(trace, Mapping):
                continue
            trace_row = dict(trace)
            score_map = trace_row.get("scores")
            if isinstance(score_map, Mapping):
                for candidate_id, score in score_map.items():
                    scores.append(
                        {
                            "run_id": run_id,
                            "system_id": system_id,
                            "decision_id": decision_id,
                            "source": "SELECTION_TRACE",
                            "trace_ordinal": trace_ordinal,
                            "snapshot_sha256": trace_row.get("snapshot_sha256"),
                            "branch": trace_row.get("branch"),
                            "selected_candidate_id": trace_row.get("selected_candidate_id"),
                            "candidate_id": candidate_id,
                            "score": score,
                            "trace": trace_row,
                        }
                    )
    return chains, scores


def extract_research_run(
    *,
    archive_path: Path,
    materialized: Mapping[str, object],
    run_contract: Mapping[str, object],
    controller_result: Mapping[str, object],
    native_evidence: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Create all compact M6 tables for one immutable Calibration run."""

    record = _object(materialized.get("record"), "materialized record")
    detail = _object(materialized.get("detail"), "materialized detail")
    run_id = record.get("run_id")
    system_id = record.get("system_id")
    if not isinstance(run_id, str) or system_id not in SYSTEM_IDS:
        raise CalibrationResearchExportError("run identity is invalid")
    events = [dict(row) for row in native_evidence]
    indices = [row.get("event_index") for row in events]
    if any(isinstance(value, bool) or not isinstance(value, int) for value in indices):
        raise CalibrationResearchExportError("Native event index is invalid")
    if len(indices) != len(set(indices)) or indices != sorted(indices):
        raise CalibrationResearchExportError("Native event indices are not unique and ordered")
    event_counts = dict(sorted(Counter(str(row.get("event_type")) for row in events).items()))
    requests = detail.get("requests")
    if not isinstance(requests, list):
        raise CalibrationResearchExportError("N/E/C request table is unavailable")
    request_rows = [{"run_id": run_id, "system_id": system_id, **dict(row)} for row in requests]
    totals = _object(detail.get("totals"), "N/E/C totals")
    total_n = int(totals.get("N", 0))
    total_e = int(totals.get("E", 0))
    total_c = int(totals.get("C", 0))
    chains, scores = _decision_chains(run_id=run_id, system_id=system_id, events=events)
    physical = _physical_content_rows(run_id=run_id, events=events)
    exposure = evaluate_run_candidate_exposure(run_id=run_id, arm=system_id, events=events)
    clock_values: dict[str, list[float]] = defaultdict(list)
    for event in events:
        timestamp = _finite(event.get("timestamp"))
        domain = event.get("clock_domain")
        if timestamp is not None and isinstance(domain, str) and domain:
            clock_values[domain].append(timestamp)
    clock_spans = {
        domain: {
            "minimum": min(values),
            "maximum": max(values),
            "span_seconds": max(values) - min(values),
            "event_count": len(values),
        }
        for domain, values in sorted(clock_values.items())
    }
    completed = controller_result.get("native_completion_order")
    run_metric = {
        **record,
        "actual_prefill_tokens_N_minus_C": total_n - total_c,
        "apc_cached_fraction_of_prompt_C_over_N": None if total_n == 0 else total_c / total_n,
        "apc_cached_fraction_of_eligible_C_over_E": None if total_e == 0 else total_c / total_e,
        "native_event_count": len(events),
        "forced_release_decision_count": event_counts.get("FORCED_RELEASE_DECISION", 0),
        "selection_plan_count": event_counts.get("NATIVE_ENTRY_RELEASE_SELECTION_PLAN", 0),
        "physical_outcome_count": event_counts.get("NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME", 0),
        "controller_timer_count": event_counts.get("CONTROLLER_ARMED_TIMER", 0),
        "completed_request_count": len(completed) if isinstance(completed, list) else None,
        "archive_size_bytes": archive_path.stat().st_size,
        "service_metric_status": "NOT_OBSERVABLE_FROM_ARCHIVED_CONTROLLER_REPORT",
        "cross_clock_subtraction": "PROHIBITED",
    }
    inventory = {
        "run_id": run_id,
        "system_id": system_id,
        "group_id": record.get("group_id"),
        "repeat_index": record.get("repeat_index"),
        "archive_path": str(archive_path.resolve()),
        "archive_sha256": materialized.get("archive_sha256"),
        "archive_size_bytes": archive_path.stat().st_size,
        "native_event_count": len(events),
        "event_type_counts": event_counts,
        "native_evidence_sha256": canonical_sha256(events),
        "first_event_index": indices[0] if indices else None,
        "last_event_index": indices[-1] if indices else None,
        "clock_domain_spans": clock_spans,
        "full_native_evidence_location": ("native-evidence.json inside immutable archive_path"),
    }
    mechanism_events = [
        {"run_id": run_id, "system_id": system_id, **row}
        for row in events
        if row.get("event_type") in MECHANISM_EVENT_TYPES
    ]
    return {
        "run_metric": run_metric,
        "request_rows": request_rows,
        "inventory": inventory,
        "mechanism_events": mechanism_events,
        "decision_chains": chains,
        "candidate_scores": scores,
        "physical_content": physical,
        "candidate_exposure": exposure,
    }


def _jsonl(path: Path, rows: Iterable[Mapping[str, object]]) -> int:
    count = 0
    with path.open("x", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True, separators=(",", ":")) + "\n")
            count += 1
    return count


def _group_tables(
    run_metrics: Sequence[Mapping[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    metrics = (
        "recomputed_tokens_E_minus_C",
        "actual_prefill_tokens_N_minus_C",
        "total_N",
        "total_E",
        "total_C",
        "apc_cached_fraction_of_prompt_C_over_N",
        "apc_cached_fraction_of_eligible_C_over_E",
    )
    grouped: dict[tuple[str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in run_metrics:
        grouped[(str(row["group_id"]), str(row["system_id"]))].append(row)
    means = []
    by_key = {}
    for (group_id, system_id), rows in sorted(grouped.items()):
        if len(rows) != 3:
            raise CalibrationResearchExportError("Group/System does not contain three repeats")
        values = {}
        for metric in metrics:
            observed = [_finite(row.get(metric)) for row in rows]
            values[metric] = (
                None
                if any(value is None for value in observed)
                else sum(value for value in observed if value is not None) / len(observed)
            )
        result = {
            "group_id": group_id,
            "system_id": system_id,
            "repeat_count": len(rows),
            "repeat_indices": sorted(int(row["repeat_index"]) for row in rows),
            "mean_metrics": values,
        }
        means.append(result)
        by_key[(group_id, system_id)] = result
    differences = []
    for group_id in sorted({key[0] for key in by_key}):
        for left, right in combinations(SYSTEM_IDS, 2):
            left_row = by_key[(group_id, left)]
            right_row = by_key[(group_id, right)]
            differences.append(
                {
                    "group_id": group_id,
                    "left_system_id": left,
                    "right_system_id": right,
                    "difference_direction": "LEFT_MINUS_RIGHT",
                    "paired_differences": {
                        metric: (
                            None
                            if left_row["mean_metrics"][metric] is None
                            or right_row["mean_metrics"][metric] is None
                            else left_row["mean_metrics"][metric]
                            - right_row["mean_metrics"][metric]
                        )
                        for metric in metrics
                    },
                }
            )
    return means, differences


def export_calibration_research_dataset(
    *, catalog_path: Path, analysis_path: Path, output_root: Path
) -> dict[str, object]:
    """Export the accepted 72-run corpus without changing its research role."""

    catalog_path = catalog_path.resolve()
    analysis_path = analysis_path.resolve()
    output_root = output_root.resolve()
    if output_root.exists():
        raise FileExistsError(output_root)
    catalog = _object(json.loads(catalog_path.read_text()), "Calibration catalog")
    analysis = _object(json.loads(analysis_path.read_text()), "Calibration analysis")
    if (
        analysis.get("status") != "CALIBRATION_ANALYZED_EXECUTION_NOT_AUTHORIZED"
        or analysis.get("formal_execution_authorized") is not False
        or analysis.get("catalog_file_sha256")
        != hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    ):
        raise CalibrationResearchExportError("analysis is not bound to the accepted catalog")
    archive_paths = _catalog_archives(catalog, catalog_path)
    output_root.mkdir(parents=True)
    tables: dict[str, list[dict[str, object]]] = defaultdict(list)
    for ordinal, archive_path in enumerate(archive_paths, start=1):
        materialized = materialize_calibration_archive(archive_path)
        with tarfile.open(archive_path, "r:gz") as archive:
            contract = _object(_member(archive, "run-contract.json"), "run contract")
            controller = _object(_member(archive, "controller-result.json"), "controller result")
            evidence = _member(archive, "native-evidence.json")
        if not isinstance(evidence, list) or not all(isinstance(row, Mapping) for row in evidence):
            raise CalibrationResearchExportError("native evidence is malformed")
        extracted = extract_research_run(
            archive_path=archive_path,
            materialized=materialized,
            run_contract=contract,
            controller_result=controller,
            native_evidence=evidence,
        )
        for key, value in extracted.items():
            if isinstance(value, list):
                tables[key].extend(value)
            else:
                tables[key].append(dict(value))
        print(
            f"[{ordinal:02d}/72] {materialized['record']['run_id']} events={len(evidence)}",
            flush=True,
        )
    means, differences = _group_tables(tables["run_metric"])
    tables["group_system_means"] = means
    tables["group_paired_differences"] = differences
    filenames = {
        "run_metric": "run-metrics.jsonl",
        "request_rows": "request-nec.jsonl",
        "inventory": "native-evidence-inventory.jsonl",
        "mechanism_events": "native-mechanism-events.jsonl",
        "decision_chains": "decision-chains.jsonl",
        "candidate_scores": "candidate-scoring.jsonl",
        "physical_content": "physical-content-identities.jsonl",
        "candidate_exposure": "candidate-exposure.jsonl",
        "group_system_means": "group-system-means.jsonl",
        "group_paired_differences": "group-paired-differences.jsonl",
    }
    row_counts = {
        filenames[key]: _jsonl(output_root / filenames[key], rows) for key, rows in tables.items()
    }
    provenance = {
        "schema_version": "phase5.calibration_research_export.v1",
        "status": "PASS_READ_ONLY_RESEARCH_EXPORT",
        "catalog_path": str(catalog_path),
        "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
        "analysis_path": str(analysis_path),
        "analysis_file_sha256": hashlib.sha256(analysis_path.read_bytes()).hexdigest(),
        "analysis_sha256": _object(analysis.get("analysis"), "analysis payload").get(
            "analysis_sha256"
        ),
        "archive_analysis_sha256": analysis.get("archive_analysis_sha256"),
        "run_count": len(archive_paths),
        "system_counts": dict(
            sorted(Counter(row["system_id"] for row in tables["run_metric"]).items())
        ),
        "group_counts": dict(
            sorted(Counter(row["group_id"] for row in tables["run_metric"]).items())
        ),
        "row_counts": dict(sorted(row_counts.items())),
        "native_evidence_delivery": (
            "FULL_NATIVE_EVIDENCE_REMAINS_IN_EACH_HASH_BOUND_ARCHIVE; "
            "INVENTORY_BINDS_ARCHIVE_AND_EVENT_STREAM; MECHANISM TABLE IS A READ_ONLY SUBSET"
        ),
        "physical_cross_run_identity_rule": (
            "USE_NATIVE_CACHE_KEY_WHEN_OBSERVED; NEVER_COMPARE_PROCESS_LOCAL_BLOCK_ID"
        ),
        "service_metrics_boundary": (
            "NO CROSS_CLOCK SUBTRACTION; UNARCHIVED TIMING IS NOT IMPUTED"
        ),
        "dva_h_sensitivity_boundary": (
            "H30/H120 CANNOT BE RECOMPUTED WHEN THE COMPLETE DECISION SNAPSHOT "
            "FEATURE PAYLOAD IS NOT ARCHIVED"
        ),
        "calibration_reused_as_formal_evidence": False,
        "formal_execution_authorized": False,
        "gpu_execution_performed": False,
    }
    files = {}
    for path in sorted(output_root.iterdir()):
        if path.is_file():
            files[path.name] = {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "row_count": row_counts.get(path.name),
            }
    manifest_payload = {**provenance, "files": files}
    manifest = {
        **manifest_payload,
        "export_sha256": canonical_sha256(manifest_payload),
    }
    (output_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest
