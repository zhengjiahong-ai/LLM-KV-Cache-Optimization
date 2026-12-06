from __future__ import annotations

from kvopt.workload.phase5_formal_mechanism_analysis import (
    _cross_system_comparisons,
    _stable_block_identities,
)


def test_stable_identity_resolution_never_exports_process_local_block_ids() -> None:
    events = [
        {
            "event_index": 1,
            "event_type": "VLLM_PREFIX_SNAPSHOT",
            "payload": {
                "block_ids": [10, 11],
                "native_cache_keys": ["stable-a", "stable-b"],
            },
        },
        {
            "event_index": 2,
            "event_type": "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
            "payload": {
                "decision_id": "decision-1",
                "selected_native_block_ids": [10, 99],
            },
        },
        {
            "event_index": 3,
            "event_type": "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
            "payload": {
                "decision_id": "decision-1",
                "matched_physical_block_ids": [11, 99],
            },
        },
    ]
    planned, actual = _stable_block_identities(events)
    assert planned == {"decision-1": ("stable-a",)}
    assert actual == {"decision-1": ("stable-b",)}


def test_cross_system_comparison_aligns_stable_boundary_and_reports_m0_m4() -> None:
    runs = []
    for system, selected, planned, actual, recomputed in (
        ("CONTINUUM_ADAPTED", "program-a", "content-a", "content-a", 100),
        ("A3_SUFFIX", "program-b", "content-b", "content-b", 60),
    ):
        runs.append(
            {
                "stratum": "SWE_BENCH",
                "group_id": "SWE_G05",
                "repeat_index": 1,
                "system_id": system,
                "recomputed_tokens_E_minus_C": recomputed,
                "decisions": [
                    {
                        "decision_identity": "boundary-1",
                        "selected_program_ids": [selected],
                        "planned_stable_content_identities": [planned],
                        "actual_stable_content_identities": [actual],
                        "planned_stable_identity_observed": True,
                        "actual_stable_identity_observed": True,
                    }
                ],
            }
        )
    result = _cross_system_comparisons(runs)
    assert result == [
        {
            "stratum": "SWE_BENCH",
            "group_id": "SWE_G05",
            "repeat_index": 1,
            "system_id": "A3_SUFFIX",
            "reference_system_id": "CONTINUUM_ADAPTED",
            "shared_decision_count": 1,
            "target_only_decision_count": 0,
            "reference_only_decision_count": 0,
            "logical_selection_divergence_count": 1,
            "planned_stable_identity_comparable_count": 1,
            "planned_stable_identity_divergence_count": 1,
            "actual_stable_identity_comparable_count": 1,
            "actual_stable_identity_divergence_count": 1,
            "target_E_minus_C": 60,
            "reference_E_minus_C": 100,
            "E_minus_C_difference": -40,
        }
    ]
