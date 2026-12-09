from __future__ import annotations

import pytest

from kvopt.workload.phase5_formal_multidimensional_analysis import (
    _decision_rows,
    _field_paths,
    _inventory,
    _request_timing,
    _summary,
)


def test_request_timing_obeys_clock_boundaries() -> None:
    events = [
        {"request_id": "r1", "kind": "ADAPTER_DISPATCH_STARTED", "timestamp": 10.0, "clock_domain": "ADAPTER_NATIVE_MONOTONIC"},
        {"request_id": "r1", "kind": "ADAPTER_DISPATCH_RETURNED", "timestamp": 10.2, "clock_domain": "ADAPTER_NATIVE_MONOTONIC"},
        {"request_id": "r1", "kind": "OUTPUT_PROCESSOR_PARTIAL", "timestamp": 11.0, "clock_domain": "ADAPTER_NATIVE_MONOTONIC"},
        {"request_id": "r1", "kind": "OUTPUT_PROCESSOR_TERMINAL", "timestamp": 12.0, "clock_domain": "ADAPTER_NATIVE_MONOTONIC"},
        {"request_id": "r1", "kind": "NATIVE_SCHEDULER_OBSERVED", "timestamp": 101.0, "clock_domain": "ENGINE_CORE_MONOTONIC", "details": {"queued_timestamp": 100.5, "scheduled_timestamp": 101.0}},
        {"request_id": "r1", "kind": "NATIVE_TERMINAL_CONFIRMED", "timestamp": 103.0, "clock_domain": "ENGINE_CORE_MONOTONIC"},
    ]
    result = _request_timing(request_id="r1", events=events)
    assert result["adapter_dispatch_duration_seconds"] == pytest.approx(0.2)
    assert result["adapter_observed_request_latency_seconds"] == 2.0
    assert result["native_queue_wait_seconds"] == 0.5
    assert result["native_scheduled_to_terminal_seconds"] == 2.0
    assert result["ttft_seconds"] is None
    assert result["timing_contract"]["cross_clock_subtraction"] == "PROHIBITED"


def test_decision_rows_label_downstream_join_noncausal() -> None:
    identity = {"run_id": "run", "stratum": "SWE_BENCH", "group_id": "g", "repeat_index": 1, "system_id": "A3_SUFFIX"}
    events = [
        {"event_index": 1, "event_type": "FORCED_RELEASE_DECISION", "payload": {"candidates": [{}, {}], "selected_releases": [{}]}},
        {"event_index": 2, "event_type": "FORCED_RELEASE_DECISION_BINDING", "payload": {"decision_id": "d", "forced_release_event_index": 1}},
        {"event_index": 3, "event_type": "NATIVE_ENTRY_RELEASE_SELECTION_PLAN", "payload": {"decision_id": "d", "selected_native_block_ids": [1, 2]}},
        {"event_index": 4, "event_type": "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME", "payload": {"decision_id": "d", "matched_physical_block_ids": [1], "unmatched_physical_block_ids": [2], "hashless_physical_block_ids": []}},
        {"event_index": 5, "event_type": "VLLM_NATIVE_REQUEST_OBSERVATION", "request_id": "r2", "payload": {}},
    ]
    rows = _decision_rows(
        run_identity=identity,
        native_events=events,
        request_nec={"r2": {"E": 32, "C": 16, "recomputed_tokens_E_minus_C": 16}},
    )
    assert rows[0]["legal_candidate_count"] == 2
    assert rows[0]["planned_actual_block_count_difference"] == 1
    assert rows[0]["next_observed_request_E_minus_C"] == 16
    assert rows[0]["downstream_association_status"] == "TEMPORAL_NEXT_OBSERVATION_ONLY_NOT_CAUSAL"
    assert rows[0]["policy_decision_duration_seconds"] is None


def test_missing_forced_decision_is_missing_candidate_inventory_not_zero() -> None:
    identity = {"run_id": "run", "stratum": "SWE_BENCH", "group_id": "g", "repeat_index": 1, "system_id": "A3_SUFFIX"}
    events = [
        {"event_index": 1, "event_type": "NATIVE_ENTRY_RELEASE_SELECTION_PLAN", "payload": {"decision_id": "d", "selected_native_block_ids": [1]}},
        {"event_index": 2, "event_type": "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME", "payload": {"decision_id": "d", "matched_physical_block_ids": [1]}},
    ]
    row = _decision_rows(
        run_identity=identity,
        native_events=events,
        request_nec={},
    )[0]
    assert row["forced_decision_observed"] is False
    assert row["legal_candidate_count"] is None
    assert row["multi_candidate"] is None
    assert row["selected_entry_count"] is None


def test_inventory_marks_hardware_and_true_ttft_unobservable() -> None:
    rows = {row["metric"]: row for row in _inventory()}
    assert rows["ttft"]["source_class"] == "NOT_OBSERVABLE"
    assert rows["gpu_utilization"]["source_class"] == "NOT_OBSERVABLE"
    assert rows["native_queue_wait_seconds"]["source_class"] == "DERIVED_FROM_RAW_EVIDENCE"


def test_summary_uses_interpolated_percentiles() -> None:
    result = _summary([1.0, 2.0, 3.0, 4.0])
    assert result["median"] == 2.5
    assert result["minimum"] == 1.0
    assert result["maximum"] == 4.0


def test_field_inventory_collapses_array_indices() -> None:
    assert _field_paths({"events": [{"kind": "A"}, {"kind": "B", "details": {"x": 1}}]}) == {
        "events",
        "events[]",
        "events[].kind",
        "events[].details",
        "events[].details.x",
    }
