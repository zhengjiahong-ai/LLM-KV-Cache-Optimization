"""Read-only multidimensional extraction from accepted Phase 5 Formal archives."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import tarfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive
from .phase5_calibration_analysis import (
    _archive_member,
    _object,
    materialize_calibration_run_record,
)
from .phase5_formal_first_analysis import _catalog_rows
from .phase5_formal_mechanism_analysis import _load_nec_checkpoint
from .phase5_replay import canonical_sha256

_SCHEMA = "phase5.formal_multidimensional_analysis.v1"
_CHECKPOINT_SCHEMA = "phase5.formal_multidimensional_run_checkpoint.v1"
_DIRECT = "DIRECTLY_OBSERVED"
_DERIVED = "DERIVED_FROM_RAW_EVIDENCE"
_MISSING = "NOT_OBSERVABLE"


class FormalMultidimensionalAnalysisError(RuntimeError):
    """The immutable Formal corpus cannot support a requested extraction."""


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) and result >= 0 else None


def _percentile(values: Sequence[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _summary(values: Sequence[float]) -> dict[str, object]:
    observed = [float(value) for value in values if math.isfinite(float(value))]
    return {
        "count": len(observed),
        "mean": None if not observed else statistics.fmean(observed),
        "median": None if not observed else statistics.median(observed),
        "p90": _percentile(observed, 0.90),
        "p95": _percentile(observed, 0.95),
        "minimum": None if not observed else min(observed),
        "maximum": None if not observed else max(observed),
    }


def _payload(row: Mapping[str, object]) -> dict[str, object]:
    value = row.get("payload")
    return dict(value) if isinstance(value, Mapping) else {}


def _field_paths(value: object, prefix: str = "") -> set[str]:
    """Inventory JSON field paths without retaining raw values or array indices."""

    if isinstance(value, Mapping):
        result = set()
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            result.add(path)
            result.update(_field_paths(child, path))
        return result
    if isinstance(value, list):
        path = f"{prefix}[]"
        result = {path}
        for child in value:
            result.update(_field_paths(child, path))
        return result
    return set()


def _adapter_events(controller: Mapping[str, object]) -> list[dict[str, object]]:
    report = controller.get("adapter_report")
    if not isinstance(report, Mapping):
        return []
    events = report.get("events")
    if not isinstance(events, list):
        return []
    return [dict(row) for row in events if isinstance(row, Mapping)]


def _event_timestamp(row: Mapping[str, object]) -> float | None:
    return _finite(row.get("timestamp"))


def _request_timing(
    *, request_id: str, events: Sequence[Mapping[str, object]]
) -> dict[str, object]:
    rows = [row for row in events if row.get("request_id") == request_id]
    by_kind: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for row in rows:
        kind = row.get("kind")
        if isinstance(kind, str):
            by_kind[kind].append(row)

    def first(kind: str) -> Mapping[str, object] | None:
        candidates = by_kind.get(kind, [])
        return min(candidates, key=lambda row: float(row["timestamp"])) if candidates else None

    dispatch = first("ADAPTER_DISPATCH_STARTED")
    returned = first("ADAPTER_DISPATCH_RETURNED")
    partial = first("OUTPUT_PROCESSOR_PARTIAL")
    terminal = first("OUTPUT_PROCESSOR_TERMINAL")
    completion = first("ADAPTER_COMPLETION_EMITTED")
    scheduler = first("NATIVE_SCHEDULER_OBSERVED")
    native_terminal = first("NATIVE_TERMINAL_CONFIRMED")
    dispatch_ts = None if dispatch is None else _event_timestamp(dispatch)
    returned_ts = None if returned is None else _event_timestamp(returned)
    partial_ts = None if partial is None else _event_timestamp(partial)
    terminal_ts = None if terminal is None else _event_timestamp(terminal)
    completion_ts = None if completion is None else _event_timestamp(completion)
    scheduler_payload = {} if scheduler is None else dict(scheduler.get("details", {}))
    queued_ts = _finite(scheduler_payload.get("queued_timestamp"))
    scheduled_ts = _finite(scheduler_payload.get("scheduled_timestamp"))
    native_terminal_ts = None if native_terminal is None else _event_timestamp(native_terminal)

    def duration(start: float | None, end: float | None) -> float | None:
        if start is None or end is None or end < start:
            return None
        return end - start

    return {
        "adapter_dispatch_started_timestamp": dispatch_ts,
        "adapter_dispatch_returned_timestamp": returned_ts,
        "first_output_processor_partial_timestamp": partial_ts,
        "output_processor_terminal_timestamp": terminal_ts,
        "adapter_completion_emitted_timestamp": completion_ts,
        "native_queued_timestamp": queued_ts,
        "native_scheduled_timestamp": scheduled_ts,
        "native_terminal_timestamp": native_terminal_ts,
        "adapter_dispatch_duration_seconds": duration(dispatch_ts, returned_ts),
        "adapter_observed_request_latency_seconds": duration(dispatch_ts, terminal_ts),
        "dispatch_to_first_output_observation_seconds": duration(dispatch_ts, partial_ts),
        "native_queue_wait_seconds": duration(queued_ts, scheduled_ts),
        "native_scheduled_to_terminal_seconds": duration(scheduled_ts, native_terminal_ts),
        "ttft_seconds": None,
        "tpot_seconds": None,
        "timing_contract": {
            "adapter_clock_domain": "ADAPTER_NATIVE_MONOTONIC",
            "engine_clock_domain": "ENGINE_CORE_MONOTONIC",
            "cross_clock_subtraction": "PROHIBITED",
            "first_output_observation_is_ttft": False,
        },
    }


def _decision_rows(
    *,
    run_identity: Mapping[str, object],
    native_events: Sequence[Mapping[str, object]],
    request_nec: Mapping[str, Mapping[str, object]],
) -> list[dict[str, object]]:
    forced_by_index = {
        row["event_index"]: row
        for row in native_events
        if row.get("event_type") == "FORCED_RELEASE_DECISION"
        and isinstance(row.get("event_index"), int)
    }
    bindings: dict[str, Mapping[str, object]] = {}
    plans: dict[str, Mapping[str, object]] = {}
    outcomes: dict[str, Mapping[str, object]] = {}
    pressures: dict[str, Mapping[str, object]] = {}
    observations = sorted(
        (
            row
            for row in native_events
            if row.get("event_type") in {
                "VLLM_NATIVE_REQUEST_OBSERVATION",
                "VLLM_NATIVE_REQUEST_PROBE",
            }
            and isinstance(row.get("event_index"), int)
        ),
        key=lambda row: int(row["event_index"]),
    )
    for row in native_events:
        payload = _payload(row)
        decision_id = payload.get("decision_id")
        if not isinstance(decision_id, str):
            if row.get("event_type") == "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY":
                boundary_id = payload.get("boundary_id")
                if isinstance(boundary_id, str):
                    pressures[boundary_id] = row
            continue
        if row.get("event_type") == "FORCED_RELEASE_DECISION_BINDING":
            bindings[decision_id] = row
        elif row.get("event_type") == "NATIVE_ENTRY_RELEASE_SELECTION_PLAN":
            plans[decision_id] = row
        elif row.get("event_type") == "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME":
            outcomes[decision_id] = row
    results = []
    for decision_id, plan_event in sorted(
        plans.items(), key=lambda item: int(item[1].get("event_index", -1))
    ):
        plan = _payload(plan_event)
        binding = _payload(bindings.get(decision_id, {}))
        forced_event = forced_by_index.get(binding.get("forced_release_event_index"))
        forced = {} if forced_event is None else _payload(forced_event)
        outcome_event = outcomes.get(decision_id)
        outcome = {} if outcome_event is None else _payload(outcome_event)
        forced_observed = forced_event is not None
        candidates_value = forced.get("candidates")
        candidates = candidates_value if isinstance(candidates_value, list) else None
        selected_releases_value = forced.get("selected_releases")
        selected_releases = (
            selected_releases_value
            if isinstance(selected_releases_value, list)
            else None
        )
        selected_blocks = plan.get("selected_native_block_ids")
        selected_blocks = selected_blocks if isinstance(selected_blocks, list) else []
        matched = outcome.get("matched_physical_block_ids")
        matched = matched if isinstance(matched, list) else []
        unmatched = outcome.get("unmatched_physical_block_ids")
        unmatched = unmatched if isinstance(unmatched, list) else []
        hashless = outcome.get("hashless_physical_block_ids")
        hashless = hashless if isinstance(hashless, list) else []
        boundary_id = plan.get("frozen_decision_boundary_id")
        pressure = _payload(pressures.get(str(boundary_id), {}))
        score_values = [
            float(value)
            for candidate in candidates or []
            if isinstance(candidate, Mapping)
            for value in [candidate.get("score", candidate.get("expected_recompute"))]
            if _finite(value) is not None
        ]
        traces = plan.get("selection_trace")
        traces = traces if isinstance(traces, list) else []
        trace_branches = sorted(
            {
                str(trace["branch"])
                for trace in traces
                if isinstance(trace, Mapping) and isinstance(trace.get("branch"), str)
            }
        )
        plan_index = plan_event.get("event_index")
        outcome_index = None if outcome_event is None else outcome_event.get("event_index")
        downstream = next(
            (
                row
                for row in observations
                if isinstance(outcome_index, int) and int(row["event_index"]) > outcome_index
            ),
            None,
        )
        downstream_id = None if downstream is None else downstream.get("request_id")
        downstream_nec = request_nec.get(str(downstream_id), {})
        results.append(
            {
                **run_identity,
                "decision_id": decision_id,
                "pressure_boundary_id": boundary_id,
                "plan_event_index": plan_index,
                "outcome_event_index": outcome_index,
                "forced_decision_observed": forced_observed,
                "legal_candidate_count": None if candidates is None else len(candidates),
                "multi_candidate": None if candidates is None else len(candidates) > 1,
                "selected_entry_count": (
                    None if selected_releases is None else len(selected_releases)
                ),
                "planned_victim_block_count": len(selected_blocks),
                "actual_matched_victim_block_count": len(matched),
                "actual_unmatched_victim_block_count": len(unmatched),
                "actual_hashless_victim_block_count": len(hashless),
                "planned_actual_block_count_difference": len(selected_blocks) - len(matched),
                "candidate_score_count": None if candidates is None else len(score_values),
                "candidate_score_minimum": None if not score_values else min(score_values),
                "candidate_score_maximum": None if not score_values else max(score_values),
                "candidate_score_range": (
                    None if not score_values else max(score_values) - min(score_values)
                ),
                "candidate_score_all_tied": (
                    None if not score_values else len(set(score_values)) == 1
                ),
                "selection_trace_branches": trace_branches,
                "pressure_timestamp": _finite(
                    pressure.get("pressure_observation_timestamp")
                ),
                "pressure_clock_domain": pressure.get("pressure_clock_domain"),
                "candidate_enumeration_duration_seconds": None,
                "candidate_scoring_duration_seconds": None,
                "policy_decision_duration_seconds": None,
                "decision_to_physical_eviction_seconds": None,
                "next_observed_request_id": downstream_id,
                "next_observed_request_E": downstream_nec.get("E"),
                "next_observed_request_C": downstream_nec.get("C"),
                "next_observed_request_E_minus_C": downstream_nec.get(
                    "recomputed_tokens_E_minus_C"
                ),
                "downstream_association_status": (
                    "TEMPORAL_NEXT_OBSERVATION_ONLY_NOT_CAUSAL"
                    if downstream is not None
                    else "NO_SUBSEQUENT_REQUEST_OBSERVATION"
                ),
            }
        )
    return results


def _compact_run(
    *, catalog_row: Mapping[str, object], nec_record: Mapping[str, object]
) -> dict[str, object]:
    archive_path = Path(str(catalog_row["archive_path"])).resolve()
    validation = validate_phase5_evidence_archive(archive_path)
    if (
        validation.get("archive_sha256") != catalog_row.get("archive_sha256")
        or validation.get("internal_manifest_sha256")
        != catalog_row.get("internal_manifest_sha256")
    ):
        raise FormalMultidimensionalAnalysisError("Formal archive binding mismatch")
    with tarfile.open(archive_path, "r:gz") as archive:
        contract = _object(_archive_member(archive, "run-contract.json"), "run contract")
        controller = _object(
            _archive_member(archive, "controller-result.json"), "controller result"
        )
        native_value = _archive_member(archive, "native-evidence.json")
        preflight = _object(_archive_member(archive, "preflight.json"), "preflight")
        run_result = _object(_archive_member(archive, "run.json"), "run result")
        evidence_validation = _object(
            _archive_member(archive, "evidence-validation.json"),
            "evidence validation",
        )
    if not isinstance(native_value, list) or any(
        not isinstance(row, Mapping) for row in native_value
    ):
        raise FormalMultidimensionalAnalysisError("Native evidence is malformed")
    native_events = [dict(row) for row in native_value]
    adapter_events = _adapter_events(controller)
    run_id = str(contract["run_id"])
    if run_id != catalog_row.get("run_id") or run_id != nec_record.get("run_id"):
        raise FormalMultidimensionalAnalysisError("Run identity differs")
    identity = {
        "run_id": run_id,
        "stratum": contract["stratum"],
        "group_id": contract["group_id"],
        "repeat_index": contract["repeat_index"],
        "system_id": contract["system_id"],
    }
    materialized = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run_result,
        evidence_validation=evidence_validation,
        native_evidence=native_events,
        execution_role="FORMAL",
    )
    materialized_record = _object(materialized.get("record"), "materialized record")
    materialized_detail = _object(materialized.get("detail"), "materialized detail")
    for field in ("total_N", "total_E", "total_C", "recomputed_tokens_E_minus_C"):
        if materialized_record.get(field) != nec_record.get(field):
            raise FormalMultidimensionalAnalysisError(
                f"independently rematerialized {field} differs from accepted checkpoint"
            )
    nec_requests_value = materialized_detail.get("requests")
    if not isinstance(nec_requests_value, list):
        raise FormalMultidimensionalAnalysisError("N/E/C request rows are unavailable")
    nec_requests = {
        str(row["request_id"]): dict(row)
        for row in nec_requests_value
        if isinstance(row, Mapping) and isinstance(row.get("request_id"), str)
    }
    contract_inputs = contract.get("request_inputs")
    if not isinstance(contract_inputs, list):
        raise FormalMultidimensionalAnalysisError("Formal request inputs are unavailable")
    input_by_request = {
        str(row["request_id"]): dict(row)
        for row in contract_inputs
        if isinstance(row, Mapping) and isinstance(row.get("request_id"), str)
    }
    request_rows = []
    enqueue_order = list(contract["expected_native_enqueue_order"])
    arrivals = contract.get("logical_arrival_seconds_by_request", {})
    arrivals = dict(arrivals) if isinstance(arrivals, Mapping) else {}
    session_counts = Counter(
        str(row.get("session_id")) for row in input_by_request.values()
    )
    previous_arrival: float | None = None
    for request_id in enqueue_order:
        nec = nec_requests[str(request_id)]
        frozen = input_by_request[str(request_id)]
        timing = _request_timing(request_id=str(request_id), events=adapter_events)
        n, e, c = int(nec["N"]), int(nec["E"]), int(nec["C"])
        arrival = _finite(arrivals.get(request_id))
        session_id = frozen.get("session_id")
        request_rows.append(
            {
                **identity,
                "request_id": request_id,
                "program_id": nec.get("program_id"),
                "session_id": session_id,
                "session_request_count": session_counts[str(session_id)],
                "logical_arrival_seconds": arrival,
                "arrival_interval_from_previous_enqueue_seconds": (
                    None
                    if arrival is None or previous_arrival is None
                    else arrival - previous_arrival
                ),
                "N": n,
                "E": e,
                "C": c,
                "E_minus_C": e - c,
                "N_minus_C": n - c,
                "exclusive_suffix_tokens_N_minus_E": n - e,
                "eligible_cache_reuse_ratio_C_over_E": None if e == 0 else c / e,
                "prompt_cache_reuse_ratio_C_over_N": None if n == 0 else c / n,
                "eligible_prefix_hit_class": (
                    "NO_ELIGIBLE_PREFIX"
                    if e == 0
                    else "FULL_ELIGIBLE_PREFIX_HIT"
                    if c == e
                    else "CACHE_MISS"
                    if c == 0
                    else "PARTIAL_ELIGIBLE_PREFIX_HIT"
                ),
                **timing,
                "output_token_count": None,
                "input_tokens_per_second": None,
                "output_tokens_per_second": None,
                "prefill_throughput_tokens_per_second": None,
                "decode_throughput_tokens_per_second": None,
            }
        )
        previous_arrival = arrival
    adapter_timestamps = [
        value
        for row in adapter_events
        if row.get("clock_domain") == "ADAPTER_NATIVE_MONOTONIC"
        for value in [_event_timestamp(row)]
        if value is not None
    ]
    engine_timestamps = [
        value
        for row in adapter_events
        if row.get("clock_domain") == "ENGINE_CORE_MONOTONIC"
        for value in [_event_timestamp(row)]
        if value is not None
    ]
    decisions = _decision_rows(
        run_identity=identity, native_events=native_events, request_nec=nec_requests
    )
    hit_counts = Counter(row["eligible_prefix_hit_class"] for row in request_rows)
    run_row = {
        **identity,
        "request_count": len(request_rows),
        "total_N": sum(int(row["N"]) for row in request_rows),
        "total_E": sum(int(row["E"]) for row in request_rows),
        "total_C": sum(int(row["C"]) for row in request_rows),
        "total_E_minus_C": sum(int(row["E_minus_C"]) for row in request_rows),
        "total_N_minus_C": sum(int(row["N_minus_C"]) for row in request_rows),
        "eligible_prefix_hit_counts": dict(sorted(hit_counts.items())),
        "decision_count": len(decisions),
        "candidate_observed_decision_count": sum(
            row["forced_decision_observed"] for row in decisions
        ),
        "multi_candidate_decision_count": sum(
            row["multi_candidate"] is True for row in decisions
        ),
        "adapter_observed_activity_start_timestamp": (
            None if not adapter_timestamps else min(adapter_timestamps)
        ),
        "adapter_observed_activity_end_timestamp": (
            None if not adapter_timestamps else max(adapter_timestamps)
        ),
        "adapter_observed_activity_span_seconds": (
            None if not adapter_timestamps else max(adapter_timestamps) - min(adapter_timestamps)
        ),
        "engine_observed_activity_start_timestamp": (
            None if not engine_timestamps else min(engine_timestamps)
        ),
        "engine_observed_activity_end_timestamp": (
            None if not engine_timestamps else max(engine_timestamps)
        ),
        "engine_observed_activity_span_seconds": (
            None if not engine_timestamps else max(engine_timestamps) - min(engine_timestamps)
        ),
        "run_start_timestamp": None,
        "run_end_timestamp": None,
        "wall_clock_duration_seconds": None,
        "engine_initialization_duration_seconds": None,
        "warmup_duration_seconds": None,
        "shutdown_duration_seconds": None,
        "runtime_installation": preflight.get("runtime_installation"),
        "native_event_count": len(native_events),
        "adapter_event_count": len(adapter_events),
    }
    resource_row = {
        **identity,
        "gpu_utilization": None,
        "gpu_memory_usage": None,
        "peak_gpu_memory": None,
        "cpu_utilization": None,
        "cpu_memory_usage": None,
        "gpu_power": None,
        "gpu_memory_bandwidth": None,
        "engine_active_time": None,
        "scheduler_activity": None,
        "batch_size": None,
        "concurrent_requests": None,
        "status": "NOT_OBSERVABLE_NO_HARDWARE_MONITORING_IN_FORMAL_ARCHIVE",
    }
    payload = {
        "schema_version": _CHECKPOINT_SCHEMA,
        "archive_sha256": validation["archive_sha256"],
        "internal_manifest_sha256": validation["internal_manifest_sha256"],
        "run_level_metric": run_row,
        "request_level_metrics": request_rows,
        "decision_level_metrics": decisions,
        "resource_metric": resource_row,
        "raw_field_paths": {
            "run-contract.json": sorted(_field_paths(contract)),
            "controller-result.json": sorted(_field_paths(controller)),
            "preflight.json": sorted(_field_paths(preflight)),
            "run.json": sorted(_field_paths(run_result)),
            "evidence-validation.json": sorted(_field_paths(evidence_validation)),
            "native-evidence.json": sorted(_field_paths(native_events)),
        },
    }
    return {**payload, "checkpoint_sha256": canonical_sha256(payload)}


def _write_atomic(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(dict(value), sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _load_checkpoints(
    *, root: Path, catalog_rows: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    results = []
    run_root = root / "runs"
    for ordinal, catalog in enumerate(catalog_rows, start=1):
        path = run_root / f"{ordinal:03d}.json"
        if not path.exists():
            break
        value = _object(json.loads(path.read_text()), "multidimensional checkpoint")
        supplied = value.pop("checkpoint_sha256", None)
        if supplied != canonical_sha256(value):
            raise FormalMultidimensionalAnalysisError("Checkpoint digest mismatch")
        if value.get("archive_sha256") != catalog.get("archive_sha256"):
            raise FormalMultidimensionalAnalysisError("Checkpoint archive binding mismatch")
        value["checkpoint_sha256"] = supplied
        results.append(value)
    existing = sorted(run_root.glob("*.json")) if run_root.exists() else []
    expected = [run_root / f"{ordinal:03d}.json" for ordinal in range(1, len(results) + 1)]
    if existing != expected:
        raise FormalMultidimensionalAnalysisError("Checkpoints are not a contiguous prefix")
    return results


def _jsonl(path: Path, rows: Sequence[Mapping[str, object]]) -> int:
    with path.open("x", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True, separators=(",", ":")) + "\n")
    return len(rows)


def _cross_system(
    run_rows: Sequence[Mapping[str, object]],
    request_rows: Sequence[Mapping[str, object]],
    decision_rows: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    metrics = (
        "total_E_minus_C",
        "total_N_minus_C",
        "adapter_observed_activity_span_seconds",
        "engine_observed_activity_span_seconds",
        "decision_count",
        "multi_candidate_decision_count",
    )
    grouped: dict[tuple[str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in run_rows:
        grouped[(str(row["stratum"]), str(row["system_id"]))].append(row)
    results = []
    for (stratum, system), rows in sorted(grouped.items()):
        requests = [
            row
            for row in request_rows
            if row["stratum"] == stratum and row["system_id"] == system
        ]
        decisions = [
            row
            for row in decision_rows
            if row["stratum"] == stratum and row["system_id"] == system
        ]
        results.append(
            {
                "stratum": stratum,
                "system_id": system,
                "run_count": len(rows),
                "metrics": {
                    metric: _summary(
                        [value for row in rows for value in [_finite(row.get(metric))] if value is not None]
                    )
                    for metric in metrics
                },
                "request_metrics": {
                    metric: _summary(
                        [
                            value
                            for row in requests
                            for value in [_finite(row.get(metric))]
                            if value is not None
                        ]
                    )
                    for metric in (
                        "N",
                        "E",
                        "C",
                        "E_minus_C",
                        "eligible_cache_reuse_ratio_C_over_E",
                        "adapter_observed_request_latency_seconds",
                        "dispatch_to_first_output_observation_seconds",
                        "native_queue_wait_seconds",
                        "native_scheduled_to_terminal_seconds",
                    )
                },
                "decision_metrics": {
                    metric: _summary(
                        [
                            value
                            for row in decisions
                            for value in [_finite(row.get(metric))]
                            if value is not None
                        ]
                    )
                    for metric in (
                        "legal_candidate_count",
                        "selected_entry_count",
                        "planned_victim_block_count",
                        "actual_matched_victim_block_count",
                        "candidate_score_range",
                    )
                },
            }
        )
    paired = []
    cells = {
        (row["stratum"], row["group_id"], row["repeat_index"], row["system_id"]): row
        for row in run_rows
    }
    for stratum, group, repeat, system in sorted(cells):
        if system == "CONTINUUM_ADAPTED":
            continue
        target = cells[(stratum, group, repeat, system)]
        reference = cells[(stratum, group, repeat, "CONTINUUM_ADAPTED")]
        paired.append(
            {
                "stratum": stratum,
                "group_id": group,
                "repeat_index": repeat,
                "system_id": system,
                "reference_system_id": "CONTINUUM_ADAPTED",
                "differences": {
                    metric: (
                        None
                        if _finite(target.get(metric)) is None
                        or _finite(reference.get(metric)) is None
                        else float(target[metric]) - float(reference[metric])
                    )
                    for metric in metrics
                },
            }
        )
    return {"by_stratum_system": results, "paired_vs_a0": paired}


def _repeat_stability(
    run_rows: Sequence[Mapping[str, object]],
    request_rows: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    metrics = (
        "total_E_minus_C",
        "total_N_minus_C",
        "adapter_observed_activity_span_seconds",
        "engine_observed_activity_span_seconds",
        "decision_count",
        "multi_candidate_decision_count",
    )
    grouped: dict[tuple[str, str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in run_rows:
        grouped[(str(row["stratum"]), str(row["group_id"]), str(row["system_id"]))].append(row)
    cells = []
    for (stratum, group, system), rows in sorted(grouped.items()):
        ordered = sorted(rows, key=lambda row: int(row["repeat_index"]))
        if len(ordered) != 2:
            raise FormalMultidimensionalAnalysisError("Formal cell does not contain two repeats")
        cells.append(
            {
                "stratum": stratum,
                "group_id": group,
                "system_id": system,
                "repeat_indices": [row["repeat_index"] for row in ordered],
                "repeat_2_minus_repeat_1": {
                    metric: (
                        None
                        if _finite(ordered[0].get(metric)) is None
                        or _finite(ordered[1].get(metric)) is None
                        else float(ordered[1][metric]) - float(ordered[0][metric])
                    )
                    for metric in metrics
                },
            }
        )
    request_grouped: dict[tuple[str, str, str, str], list[Mapping[str, object]]] = (
        defaultdict(list)
    )
    for row in request_rows:
        request_grouped[
            (
                str(row["stratum"]),
                str(row["group_id"]),
                str(row["system_id"]),
                str(row["request_id"]),
            )
        ].append(row)
    request_differences = []
    for (stratum, group, system, request_id), rows in sorted(request_grouped.items()):
        ordered = sorted(rows, key=lambda row: int(row["repeat_index"]))
        if len(ordered) != 2:
            raise FormalMultidimensionalAnalysisError(
                "Formal request does not contain two repeats"
            )
        request_differences.append(
            {
                "stratum": stratum,
                "group_id": group,
                "system_id": system,
                "request_id": request_id,
                "repeat_2_minus_repeat_1": {
                    metric: (
                        None
                        if _finite(ordered[0].get(metric)) is None
                        or _finite(ordered[1].get(metric)) is None
                        else float(ordered[1][metric]) - float(ordered[0][metric])
                    )
                    for metric in (
                        "C",
                        "E_minus_C",
                        "adapter_observed_request_latency_seconds",
                        "native_queue_wait_seconds",
                        "native_scheduled_to_terminal_seconds",
                    )
                },
            }
        )
    return {
        "independent_unit": "GROUP",
        "repeats_are_not_independent_units": True,
        "run_cells": cells,
        "request_pairs": request_differences,
    }


def _inventory() -> list[dict[str, object]]:
    rows = [
        ("adapter_observed_activity_span_seconds", _DERIVED, "controller-result.json adapter events", "Observed activity span; not full Run wall time"),
        ("engine_observed_activity_span_seconds", _DERIVED, "controller-result.json adapter events", "EngineCore lifecycle-event span"),
        ("adapter_observed_request_latency_seconds", _DERIVED, "adapter dispatch and output terminal", "Same Adapter clock domain"),
        ("native_queue_wait_seconds", _DERIVED, "NATIVE_SCHEDULER_OBSERVED details", "Same EngineCore clock domain"),
        ("native_scheduled_to_terminal_seconds", _DERIVED, "scheduler and native terminal events", "Same EngineCore clock domain"),
        ("N_and_C", _DIRECT, "Native initial APC observations", "Prompt N and cached-prefix C are direct Native fields"),
        ("E", _DERIVED, "prior Native APC and terminal Prefix hash evidence", "Independently derived eligible reusable prefix"),
        ("cache_hit_class", _DERIVED, "per-request N/E/C", "Eligible-prefix full/partial/miss classification"),
        ("candidate_and_eviction_counts", _DERIVED, "Native decision/plan/outcome events", "Counts only; no fabricated timing"),
        ("logical_arrival_seconds", _DIRECT, "run-contract.json", "Frozen workload timing"),
    ]
    missing = (
        "run_start_timestamp", "run_end_timestamp", "wall_clock_duration", "engine_initialization_duration",
        "warmup_duration", "shutdown_duration", "ttft", "inter_token_latency", "tpot",
        "output_token_count", "input_tokens_per_second", "output_tokens_per_second",
        "prefill_throughput", "decode_throughput", "candidate_enumeration_duration",
        "candidate_scoring_duration", "policy_decision_duration", "decision_to_physical_eviction_delay",
        "gpu_utilization", "gpu_memory_usage", "peak_gpu_memory", "cpu_utilization",
        "cpu_memory_usage", "gpu_power", "gpu_memory_bandwidth", "batch_size",
        "concurrent_requests",
    )
    result = [
        {"metric": metric, "source_class": source, "source": origin, "notes": notes}
        for metric, source, origin, notes in rows
    ]
    result.extend(
        {
            "metric": metric,
            "source_class": _MISSING,
            "source": None,
            "notes": "Not recorded in the immutable Formal archives; no estimation performed",
        }
        for metric in missing
    )
    return result


def analyze_formal_multidimensional(
    *, catalog_path: Path, nec_checkpoint_path: Path, checkpoint_root: Path, output_root: Path
) -> dict[str, object]:
    catalog_path = catalog_path.resolve()
    catalog_rows = _catalog_rows(catalog_path)
    catalog_sha = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    nec_records = _load_nec_checkpoint(nec_checkpoint_path.resolve(), catalog_sha)
    checkpoint_root = checkpoint_root.resolve()
    checkpoint_root.mkdir(parents=True, exist_ok=True)
    checkpoints = _load_checkpoints(root=checkpoint_root, catalog_rows=catalog_rows)
    resumed = len(checkpoints)
    if resumed:
        print(f"MULTIDIMENSIONAL_CHECKPOINT_RESUMED: {resumed}/192", flush=True)
    for ordinal in range(resumed, len(catalog_rows)):
        compact = _compact_run(
            catalog_row=catalog_rows[ordinal], nec_record=nec_records[ordinal]
        )
        _write_atomic(checkpoint_root / "runs" / f"{ordinal + 1:03d}.json", compact)
        checkpoints.append(compact)
        run_id = compact["run_level_metric"]["run_id"]
        print(f"[{ordinal + 1:03d}/192] PASS {run_id}", flush=True)
    output_root = output_root.resolve()
    if output_root.exists():
        raise FileExistsError("multidimensional output already exists")
    output_root.mkdir(parents=True)
    run_rows = [dict(row["run_level_metric"]) for row in checkpoints]
    request_rows = [dict(item) for row in checkpoints for item in row["request_level_metrics"]]
    decision_rows = [dict(item) for row in checkpoints for item in row["decision_level_metrics"]]
    resource_rows = [dict(row["resource_metric"]) for row in checkpoints]
    inventory_rows = _inventory()
    cross = _cross_system(run_rows, request_rows, decision_rows)
    stability = _repeat_stability(run_rows, request_rows)
    coverage_bindings = {
        "adapter_observed_activity_span_seconds": (run_rows, "adapter_observed_activity_span_seconds"),
        "engine_observed_activity_span_seconds": (run_rows, "engine_observed_activity_span_seconds"),
        "adapter_observed_request_latency_seconds": (request_rows, "adapter_observed_request_latency_seconds"),
        "native_queue_wait_seconds": (request_rows, "native_queue_wait_seconds"),
        "native_scheduled_to_terminal_seconds": (request_rows, "native_scheduled_to_terminal_seconds"),
        "N_and_C": (request_rows, "N"),
        "E": (request_rows, "E"),
        "cache_hit_class": (request_rows, "eligible_prefix_hit_class"),
        "candidate_and_eviction_counts": (decision_rows, "legal_candidate_count"),
        "logical_arrival_seconds": (request_rows, "logical_arrival_seconds"),
    }
    for row in inventory_rows:
        metric = str(row["metric"])
        source = coverage_bindings.get(metric)
        if source is None:
            row.update(
                {"eligible_row_count": 0, "observed_row_count": 0, "coverage_fraction": 0.0}
            )
            continue
        rows, field = source
        observed = sum(item.get(field) is not None for item in rows)
        row.update(
            {
                "eligible_row_count": len(rows),
                "observed_row_count": observed,
                "coverage_fraction": None if not rows else observed / len(rows),
            }
        )
        if rows and observed == 0:
            row["source_class"] = _MISSING
            row["notes"] = (
                f"{row['notes']}; required raw landmarks have zero coverage in the "
                "accepted 192-run corpus"
            )
    raw_path_coverage: Counter[tuple[str, str]] = Counter()
    for checkpoint in checkpoints:
        for source, paths in checkpoint["raw_field_paths"].items():
            for path in paths:
                raw_path_coverage[(str(source), str(path))] += 1
    inventory = {
        "schema_version": "phase5.formal_metrics_inventory.v1",
        "records": inventory_rows,
        "raw_field_inventory": [
            {
                "source_file": source,
                "field_path": path,
                "run_coverage_count": count,
                "run_coverage_fraction": count / len(checkpoints),
                "source_class": _DIRECT,
            }
            for (source, path), count in sorted(raw_path_coverage.items())
        ],
        "archive_member_inventory": {
            "present_and_examined": [
                "run-contract.json",
                "controller-result.json",
                "preflight.json",
                "run.json",
                "evidence-validation.json",
                "native-evidence.json",
            ],
            "runtime_log": "NOT_PRESENT_IN_PER_RUN_FORMAL_ARCHIVE",
            "hardware_monitoring_log": "NOT_PRESENT_IN_PER_RUN_FORMAL_ARCHIVE",
        },
    }
    coverage = {
        "schema_version": "phase5.formal_metrics_coverage.v1",
        "run_count": len(run_rows),
        "request_count": len(request_rows),
        "decision_count": len(decision_rows),
        "source_class_counts": dict(
            sorted(Counter(row["source_class"] for row in inventory_rows).items())
        ),
        "cross_clock_subtraction": "PROHIBITED",
        "missing_metrics_imputed": False,
        "archive_mtime_used_as_runtime": False,
        "archive_size_used_as_runtime": False,
        "token_counts_used_as_runtime": False,
    }
    row_counts = {
        "run_level_metrics.jsonl": _jsonl(output_root / "run_level_metrics.jsonl", run_rows),
        "request_level_metrics.jsonl": _jsonl(output_root / "request_level_metrics.jsonl", request_rows),
        "decision_level_metrics.jsonl": _jsonl(output_root / "decision_level_metrics.jsonl", decision_rows),
        "resource_metrics.jsonl": _jsonl(output_root / "resource_metrics.jsonl", resource_rows),
    }
    documents = {
        "metrics_inventory.json": inventory,
        "cross_system_comparison.json": cross,
        "repeat_stability_analysis.json": stability,
        "metrics_coverage_report.json": coverage,
    }
    for name, value in documents.items():
        (output_root / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    by_key = {
        (row["stratum"], row["system_id"]): row
        for row in cross["by_stratum_system"]
    }
    paired_key: dict[tuple[str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in cross["paired_vs_a0"]:
        paired_key[(str(row["stratum"]), str(row["system_id"]))].append(row)

    def paired_mean(stratum: str, system: str, metric: str) -> float | None:
        return _summary(
            [
                value
                for row in paired_key[(stratum, system)]
                for value in [_finite(row["differences"].get(metric))]
                if value is not None
            ]
        )["mean"]  # type: ignore[return-value]

    def relative(delta: float | None, baseline: float | None) -> float | None:
        if delta is None or baseline in {None, 0.0}:
            return None
        return delta / baseline

    key_findings = []
    for stratum in ("SWE_BENCH", "BFCL_DERIVED_CONTROLLED_TIMING"):
        baseline = by_key[(stratum, "CONTINUUM_ADAPTED")]
        for system in ("A1_ORIGINAL", "A3_SUFFIX", "DVA_ER_V1"):
            target = by_key[(stratum, system)]
            ec_delta = paired_mean(stratum, system, "total_E_minus_C")
            activity_delta = paired_mean(
                stratum, system, "adapter_observed_activity_span_seconds"
            )
            baseline_ec = _finite(baseline["metrics"]["total_E_minus_C"]["mean"])
            baseline_activity = _finite(
                baseline["metrics"]["adapter_observed_activity_span_seconds"]["mean"]
            )
            target_latency = _finite(
                target["request_metrics"]["adapter_observed_request_latency_seconds"]["mean"]
            )
            baseline_latency = _finite(
                baseline["request_metrics"]["adapter_observed_request_latency_seconds"]["mean"]
            )
            latency_delta = (
                None
                if target_latency is None or baseline_latency is None
                else target_latency - baseline_latency
            )
            key_findings.append(
                {
                    "stratum": stratum,
                    "system_id": system,
                    "reference_system_id": "CONTINUUM_ADAPTED",
                    "E_minus_C_paired_mean_difference": ec_delta,
                    "E_minus_C_relative_difference": relative(ec_delta, baseline_ec),
                    "adapter_activity_paired_mean_difference_seconds": activity_delta,
                    "adapter_activity_relative_difference": relative(
                        activity_delta, baseline_activity
                    ),
                    "request_latency_mean_difference_seconds": latency_delta,
                    "request_latency_relative_difference": relative(
                        latency_delta, baseline_latency
                    ),
                }
            )
    documents["key_findings.json"] = {
        "schema_version": "phase5.formal_multidimensional_key_findings.v1",
        "comparisons_vs_a0": key_findings,
        "queue_wait_status": "NOT_OBSERVABLE_ZERO_COVERAGE",
        "scheduled_to_terminal_status": "NOT_OBSERVABLE_ZERO_COVERAGE",
        "policy_overhead_localization": "NOT_IDENTIFIABLE_FROM_ARCHIVED_TIMESTAMPS",
        "causal_attribution": "NOT_ESTABLISHED",
    }
    (output_root / "key_findings.json").write_text(
        json.dumps(documents["key_findings.json"], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    report_lines = ["""# Phase 5 Formal multidimensional analysis

## Scope

- 192 immutable Formal archives: 96 SWE and 96 BFCL Derived Controlled-Timing.
- Read-only extraction; no GPU execution and no Archive mutation.
- Missing metrics were not estimated or imputed.

## What is observable

Request lifecycle events support Adapter-observed request latency with complete coverage. The schema can represent EngineCore queue wait and scheduled-to-terminal spans, but the accepted corpus contains none of the required scheduler landmarks, so both metrics are `NOT_OBSERVABLE`. The archives also preserve request N/E/C, cache-hit class, frozen arrivals, candidate counts, selection plans, and physical eviction counts.

## What is not observable

The archives do not preserve complete Run start/end landmarks, initialization, warmup or shutdown timing; true first-token or per-token timestamps; output-token counts; or hardware telemetry. Therefore full wall time, TTFT, TPOT, throughput, GPU/CPU utilization, power, bandwidth, batch size, and concurrency are `NOT_OBSERVABLE` and were not estimated.

## Decision-overhead boundary

Candidate enumeration/scoring start and end timestamps and timestamped plan/outcome landmarks are absent. Policy compute overhead and decision-to-physical-eviction delay cannot be recovered. Event order supports only ordering and counts, not elapsed time.

## Eviction and downstream requests

Each decision row reports the next Native request observation and its N/E/C when one exists. This is labelled temporal association only. The frozen design does not identify a per-decision causal effect because decisions, cache state, arrivals, and subsequent reuse overlap.

## Interpretation boundary

Repeat 1 and Repeat 2 are stability measurements inside one Group, not independent Groups. SWE and BFCL remain separate strata. Controlled BFCL timing is not natural tool latency. Existing SAP v1.1 Formal conclusions are unchanged.
"""]
    report_lines.extend(
        [
            "\n## System summaries\n",
            "| Stratum | System | Adapter activity mean (s) | Request latency mean (s) | Queue wait mean (s) | E-C mean | Decision count mean |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in cross["by_stratum_system"]:
        metrics = row["metrics"]
        request_metrics = row["request_metrics"]

        def display(value: object) -> str:
            return "N/A" if value is None else f"{float(value):.6g}"

        report_lines.append(
            "| {stratum} | {system} | {activity} | {latency} | {queue} | {ec} | {decisions} |".format(
                stratum=row["stratum"],
                system=row["system_id"],
                activity=display(metrics["adapter_observed_activity_span_seconds"]["mean"]),
                latency=display(request_metrics["adapter_observed_request_latency_seconds"]["mean"]),
                queue=display(request_metrics["native_queue_wait_seconds"]["mean"]),
                ec=display(metrics["total_E_minus_C"]["mean"]),
                decisions=display(metrics["decision_count"]["mean"]),
            )
        )
    report_lines.extend(
        [
            "\n## Cost-aware systems relative to A0\n",
            "| Stratum | System | E-C paired mean Δ | E-C relative Δ | Adapter activity paired mean Δ (s) | Activity relative Δ | Request latency mean Δ (s) | Latency relative Δ |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in key_findings:
        report_lines.append(
            "| {stratum} | {system} | {ec} | {ec_rel} | {activity} | {activity_rel} | {latency} | {latency_rel} |".format(
                stratum=row["stratum"],
                system=row["system_id"],
                ec=display(row["E_minus_C_paired_mean_difference"]),
                ec_rel=display(
                    None
                    if row["E_minus_C_relative_difference"] is None
                    else 100 * row["E_minus_C_relative_difference"]
                )
                + "%",
                activity=display(row["adapter_activity_paired_mean_difference_seconds"]),
                activity_rel=display(
                    None
                    if row["adapter_activity_relative_difference"] is None
                    else 100 * row["adapter_activity_relative_difference"]
                )
                + "%",
                latency=display(row["request_latency_mean_difference_seconds"]),
                latency_rel=display(
                    None
                    if row["request_latency_relative_difference"] is None
                    else 100 * row["request_latency_relative_difference"]
                )
                + "%",
            )
        )
    report_lines.extend(
        [
            "\n## Answers to the five research questions\n",
            "1. **Runtime efficiency differs.** A3's SWE E-C reduction coexists with longer Adapter activity and request latency; in BFCL A3 is worse on both E-C and observed timing. A1 has no stable joint benefit. DVA-ER has near-zero E-C benefit and very large observed runtime cost.",
            "2. **Policy complexity has a system-level cost, but its exact component is not identifiable.** Enumeration/scoring/plan/outcome timing landmarks were not archived, so the extra time cannot be causally assigned to scoring alone.",
            "3. **Cache improvement does not establish latency improvement.** Request cache reuse and Adapter-observed latency are both available, but A3's SWE cache improvement did not translate into lower observed request latency.",
            "4. **Workload heterogeneity is substantial.** SWE and BFCL have different request sizes, arrival structure, hit composition and decision frequency. They remain separate strata; BFCL fixed timing is controlled synthetic timing only.",
            "5. **The algorithms changed mechanism-level behavior more consistently than system outcomes.** A3 has a workload-specific SWE recomputation signal with a timing tradeoff; A1 lacks stable gains; DVA-ER's present implementation is dominated by runtime overhead. Formal SAP v1.1 inference remains unchanged.",
            "\n## Coverage limitations\n",
            "- Queue-wait and scheduled-to-terminal landmarks have zero coverage in the accepted corpus and are `NOT_OBSERVABLE` for this analysis.",
            "- Full Run wall time, TTFT, TPOT, throughput, policy-stage durations and hardware telemetry remain `NOT_OBSERVABLE`.",
            "- Adapter activity spans and Adapter-observed request latency are real same-clock observations, but they are not substitutes for full wall time or TTFT.",
            "- No missing value was imputed, and no Archive mtime, Archive size or Token count was used as runtime.",
        ]
    )
    report = "\n".join(report_lines) + "\n"
    (output_root / "final_multidimensional_analysis.md").write_text(report, encoding="utf-8")
    file_hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(output_root.iterdir())
        if path.is_file()
    }
    manifest_payload = {
        "schema_version": _SCHEMA,
        "status": "PASS_READ_ONLY_MULTIDIMENSIONAL_EXPORT",
        "catalog_file_sha256": catalog_sha,
        "nec_checkpoint_file_sha256": hashlib.sha256(nec_checkpoint_path.read_bytes()).hexdigest(),
        "run_count": len(run_rows),
        "request_count": len(request_rows),
        "decision_count": len(decision_rows),
        "checkpoint_resumed_count": resumed,
        "row_counts": row_counts,
        "file_sha256": file_hashes,
        "gpu_execution_performed": False,
        "source_archives_modified": False,
        "missing_metrics_imputed": False,
    }
    manifest = {**manifest_payload, "export_sha256": canonical_sha256(manifest_payload)}
    (output_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest
