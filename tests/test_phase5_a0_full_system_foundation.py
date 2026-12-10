from __future__ import annotations

import pytest

from kvopt.continuum.clock import FakeClock
from kvopt.continuum.snapshots import TTLHistoryMode
from kvopt.continuum.types import (
    BlockIdentity,
    PrefixIdentity,
    ProgramIdentity,
    RequestIdentity,
    ServerInterRequestGapRecord,
)
from kvopt.profiling.experiment_events import InMemoryExperimentEventSink
from kvopt.workload.phase5_a0_full_system_foundation import (
    Phase5A0FoundationError,
    Phase5A0FullSystemFoundation,
    load_diagnostic_contract,
)


def _foundation() -> tuple[
    Phase5A0FullSystemFoundation, FakeClock, InMemoryExperimentEventSink
]:
    clock = FakeClock(10.0)
    sink = InMemoryExperimentEventSink()
    foundation = Phase5A0FullSystemFoundation(clock=clock, event_sink=sink)
    foundation.configure(
        ordered_request_ids=("p1:r1", "p1:r2"),
        program_by_request={
            "p1:r1": ProgramIdentity("p1"),
            "p1:r2": ProgramIdentity("p1"),
        },
    )
    return foundation, clock, sink


def test_contract_freezes_m1_approved_diagnostic_values() -> None:
    value = load_diagnostic_contract()
    assert value["contract_id"] == "Phase5-A0-Full-System-Diagnostic-v1"
    assert value["cold_start"]["default_ttl_seconds"] == 30.0
    assert value["prefill_reload"]["estimate_seconds"] == 0.01
    assert value["history"] == {
        "duration_history_threshold": 100,
        "queue_delay_window_size": 100,
        "eligible_queue_delay_requires_observed_kv_eviction": True,
        "missing_tool_type": "UNAVAILABLE",
        "missing_tool_type_allows_tool_specific_history": False,
    }


def test_cold_start_calls_provider_and_enters_retention() -> None:
    foundation, _clock, sink = _foundation()
    foundation.request_arrived("p1:r1")
    foundation.request_admitted("p1:r1")
    result = foundation.terminal(
        logical_request_id="p1:r1",
        prefix_id=PrefixIdentity("prefix-1"),
        block_ids=(BlockIdentity(1), BlockIdentity(2)),
        context_token_count=32,
        observed_at=10.0,
    )
    assert result.terminal_program is False
    assert result.entry is not None
    assert result.entry.ttl_decision.history_mode is TTLHistoryMode.COLD_START
    assert result.entry.ttl_decision.ttl_seconds == 30.0
    assert result.entry.deadline_timestamp == 40.0
    events = sink.snapshot()
    queries = [event for event in events if event.event_type == "PREFILL_RELOAD_PROVIDER_QUERIED"]
    assert len(queries) == 1
    assert queries[0].payload.to_dict()["context_token_count"] == 32
    assert queries[0].payload.to_dict()["provenance"] == "APPROXIMATED"
    assert any(event.event_type == "TTL_DECISION_OBSERVED" for event in events)


@pytest.mark.parametrize(
    ("sample_count", "expected_mode"),
    [(100, TTLHistoryMode.COLD_START), (101, TTLHistoryMode.GLOBAL)],
)
def test_history_threshold_boundary(sample_count: int, expected_mode: TTLHistoryMode) -> None:
    foundation, _clock, _sink = _foundation()
    foundation.runtime.seed_server_gap_history(
        tuple(
            ServerInterRequestGapRecord(
                program_id=ProgramIdentity(f"seed-{index}"),
                previous_request_id=RequestIdentity(f"seed-{index}:r1"),
                next_request_id=RequestIdentity(f"seed-{index}:r2"),
                previous_finish_timestamp=float(index),
                next_arrival_timestamp=float(index) + 1.0,
                tool_type=None,
            )
            for index in range(sample_count)
        )
    )
    foundation.request_arrived("p1:r1")
    result = foundation.terminal(
        logical_request_id="p1:r1",
        prefix_id=PrefixIdentity("prefix-1"),
        block_ids=(BlockIdentity(1),),
        context_token_count=16,
        observed_at=10.0,
    )
    assert result.entry is not None
    assert result.entry.ttl_decision.history_mode is expected_mode


def test_terminal_program_does_not_leave_retention_entry() -> None:
    foundation, clock, _sink = _foundation()
    foundation.request_arrived("p1:r1")
    foundation.terminal(
        logical_request_id="p1:r1",
        prefix_id=PrefixIdentity("prefix-1"),
        block_ids=(BlockIdentity(1),),
        context_token_count=16,
        observed_at=10.0,
    )
    clock.advance(1.0)
    foundation.request_arrived("p1:r2")
    result = foundation.terminal(
        logical_request_id="p1:r2",
        prefix_id=PrefixIdentity("prefix-2"),
        block_ids=(BlockIdentity(2),),
        context_token_count=16,
        observed_at=11.0,
    )
    assert result.terminal_program is True
    assert result.entry is None
    assert foundation.retention.planning_snapshots() == ()
    assert len(foundation.runtime.server_gap_history.global_samples()) == 1
    assert len(foundation.runtime.eta_history.completed_programs()) == 1


def test_queue_delay_requires_observed_predecessor_prefix_eviction() -> None:
    foundation, clock, sink = _foundation()
    foundation.request_arrived("p1:r1")
    foundation.terminal(
        logical_request_id="p1:r1",
        prefix_id=PrefixIdentity("prefix-1"),
        block_ids=(BlockIdentity(1),),
        context_token_count=16,
        observed_at=10.0,
    )
    foundation.block_evicted(BlockIdentity(1))
    clock.advance(2.0)
    foundation.request_arrived("p1:r2")
    clock.advance(3.0)
    foundation.request_admitted("p1:r2")
    samples = foundation.runtime.queue_delay_history.samples()
    assert len(samples) == 1
    assert samples[0] == 3.0
    binding = next(
        event
        for event in sink.snapshot()
        if event.event_type == "EVICTED_PREFIX_FOLLOWUP_QUEUE_DELAY_BOUND"
    )
    payload = binding.payload.to_dict()
    assert payload["followup_request_id"] == "p1:r2"
    assert payload["eligible_prefixes"] == [
        {
            "prefix_id": "prefix-1",
            "predecessor_request_id": "p1:r1",
            "evicted_block_ids": [1],
        }
    ]


def test_native_queue_without_eviction_is_not_ttl_queue_history() -> None:
    foundation, clock, _sink = _foundation()
    foundation.request_arrived("p1:r1")
    clock.advance(3.0)
    foundation.request_admitted("p1:r1")
    assert foundation.runtime.queue_delay_history.samples() == ()


def test_missing_workload_program_identity_fails_closed() -> None:
    foundation, _clock, _sink = _foundation()
    with pytest.raises(Phase5A0FoundationError, match="Program identity"):
        foundation.request_arrived("unknown:r1")
