from __future__ import annotations

from copy import deepcopy

import pytest

from kvopt.workload.phase5_dva_native_provider import (
    DVAERNativeDecisionProvider,
    DVAERNativeProviderError,
    production_provider_status,
)


def _state():
    candidates = {
        "engine_core_identity": "core-1",
        "source": "LIVE_RETENTION_MANAGER",
        "observed_at_timestamp": 9.0,
        "legal_candidate_ids": ["a", "b"],
        "candidate_key_by_id": {"a": ["p-a", "prefix-a"], "b": ["p-b", "prefix-b"]},
        "candidate_program_session_by_id": {
            "a": {"program_id": "p-a", "session_id": "s-a"},
            "b": {"program_id": "p-b", "session_id": "s-b"},
        },
        "decision_program_id": "p",
        "decision_session_id": "s",
        "a0_order": ["a", "b"],
        "a0_baseline_selection": "a",
        "a1_features": {"scores": {"a": 1, "b": 2}},
        "a3_features": {"scores": {"a": 2, "b": 1}},
    }
    pool = {
        "engine_core_identity": "core-1",
        "source": "LIVE_VLLM_BLOCK_POOL",
        "observed_at_timestamp": 9.0,
        "free_queue_order": [10, 11],
        "blocks": [
            {
                "block_id": 10,
                "has_hash": True,
                "refcount": 0,
                "native_lru_rank": 0,
                "owner_candidate_ids": ["a"],
                "protected_candidate_ids": ["a"],
            },
            {
                "block_id": 11,
                "has_hash": True,
                "refcount": 0,
                "native_lru_rank": 1,
                "owner_candidate_ids": ["b"],
                "protected_candidate_ids": ["b"],
            },
        ],
    }
    timers = {
        "engine_core_identity": "core-1",
        "source": "CONTROLLER_ARMED_TIMER",
        "observed_at_timestamp": 9.0,
        "followups": {
            candidate_id: {
                "chain_id": f"chain-{candidate_id}",
                "program_id": f"p-{candidate_id}",
                "session_id": f"s-{candidate_id}",
                "active": True,
                "pending_tool_gap_seconds": 2.0,
                "armed_at_timestamp": 8.0,
                "observed_at_timestamp": 9.0,
                "expires_at_timestamp": 12.0,
                "pending_tool_gap_source": "CONTROLLER_ARMED_TIMER",
            }
            for candidate_id in ("a", "b")
        },
    }
    return pool, candidates, timers


def _provider(pool, candidates, timers):
    return DVAERNativeDecisionProvider(
        engine_core_identity="core-1",
        block_pool_reader=lambda: pool,
        candidate_reader=lambda: candidates,
        timer_reader=lambda: timers,
    )


def _build(provider):
    return provider.build_snapshot(
        decision_id="d1",
        group_id="g1",
        stratum="SWE_BENCH",
        program_id="p",
        session_id="s",
        turn_id="t",
        trace_sha256="1" * 64,
        decision_timestamp=10.0,
        required_blocks=1,
        h_seconds=60.0,
    )


def test_live_provider_binds_pool_owner_protection_and_timer() -> None:
    pool, candidates, timers = _state()
    snapshot = _build(_provider(pool, candidates, timers))
    assert snapshot.evidence_coverage["same_engine_core"] is True
    assert snapshot.candidate_features_by_algorithm["DVA_ER_V1"]["blocks"][0]["refcount"] == 0


def test_live_provider_supplies_decision_time_to_runtime_timer_reader() -> None:
    pool, candidates, timers = _state()
    observed = []

    def timer_reader(decision_timestamp: float):
        observed.append(decision_timestamp)
        value = deepcopy(timers)
        for timer in value["followups"].values():
            timer["pending_tool_gap_seconds"] = (
                timer["expires_at_timestamp"] - decision_timestamp
            )
        return value

    provider = DVAERNativeDecisionProvider(
        engine_core_identity="core-1",
        block_pool_reader=lambda: pool,
        candidate_reader=lambda: candidates,
        timer_reader=timer_reader,
    )
    _build(provider)
    assert observed == [10.0]


def test_live_provider_accepts_explicit_inactive_registry_observation() -> None:
    pool, candidates, timers = _state()
    timers["source"] = "LIVE_CONTROLLER_TIMER_REGISTRY"
    timers["followups"]["a"] = {
        "chain_id": "entry-lineage:a",
        "program_id": "p-a",
        "session_id": "s-a",
        "active": False,
        "pending_tool_gap_seconds": None,
        "pending_tool_gap_source": None,
        "observed_at_timestamp": 10.0,
        "chain_established_at_timestamp": 8.0,
        "registry_observation": "NO_CONTROLLER_TIMER_ARMED",
    }

    snapshot = _build(_provider(pool, candidates, timers))
    followup = snapshot.candidate_features_by_algorithm["DVA_ER_V1"]["followups"]["a"]
    assert followup["active"] is False
    assert followup["pending_tool_gap_seconds"] is None


def test_live_provider_rejects_inactive_observation_with_timer_gap() -> None:
    pool, candidates, timers = _state()
    timers["source"] = "LIVE_CONTROLLER_TIMER_REGISTRY"
    timers["followups"]["a"] = {
        "chain_id": "entry-lineage:a",
        "program_id": "p-a",
        "session_id": "s-a",
        "active": False,
        "pending_tool_gap_seconds": 1.0,
        "pending_tool_gap_source": None,
        "observed_at_timestamp": 10.0,
        "chain_established_at_timestamp": 8.0,
    }

    with pytest.raises(DVAERNativeProviderError, match="inactive follow-up"):
        _build(_provider(pool, candidates, timers))


@pytest.mark.parametrize(
    "mutation",
    [
        "future_timer",
        "expired_timer",
        "missing_owner",
        "wrong_core",
        "missing_chain",
        "wrong_session",
        "wrong_current_session",
    ],
)
def test_live_provider_fails_closed_on_invalid_runtime_evidence(mutation: str) -> None:
    pool, candidates, timers = deepcopy(_state())
    if mutation == "future_timer":
        timers["followups"]["a"]["observed_at_timestamp"] = 11.0
    elif mutation == "expired_timer":
        timers["followups"]["a"]["expires_at_timestamp"] = 9.0
    elif mutation == "missing_owner":
        del pool["blocks"][0]["owner_candidate_ids"]
    elif mutation == "missing_chain":
        timers["followups"]["a"]["chain_id"] = ""
    elif mutation == "wrong_session":
        timers["followups"]["a"]["session_id"] = "other"
    elif mutation == "wrong_current_session":
        candidates["decision_session_id"] = "other"
    else:
        pool["engine_core_identity"] = "other"
    with pytest.raises(DVAERNativeProviderError):
        _build(_provider(pool, candidates, timers))


def test_provider_status_does_not_turn_cpu_fixture_into_native_pass() -> None:
    assert production_provider_status(object()) == {
        "schema_version": "phase5.dva_er_native_provider_status.v1",
        "status": "NOT_INSTALLED",
        "cpu_fixture_status": "PASS",
        "native_runtime_conformance": "NOT_RUN",
        "missing_interface": "dva_er_native_decision_provider",
    }
