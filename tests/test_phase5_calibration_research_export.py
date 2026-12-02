from __future__ import annotations

from pathlib import Path

from kvopt.workload.phase5_calibration_research_export import (
    _group_tables,
    extract_research_run,
)


def _events() -> list[dict[str, object]]:
    return [
        {
            "event_index": 0,
            "event_type": "VLLM_NATIVE_REQUEST_OBSERVATION",
            "request_id": "p1:r1",
            "program_id": "p1",
            "payload": {},
        },
        {
            "event_index": 1,
            "event_type": "VLLM_PREFIX_SNAPSHOT",
            "request_id": "p1:r1",
            "program_id": "p1",
            "payload": {
                "block_ids": [10],
                "native_cache_keys": ["stable-content-10"],
            },
        },
        {
            "event_index": 2,
            "event_type": "FORCED_RELEASE_DECISION",
            "payload": {
                "frozen_decision_boundary_id": "boundary-1",
                "candidates": [
                    {
                        "program_id": "p1",
                        "prefix_id": "prefix-1",
                        "block_ids": [10],
                        "initially_reclaimable_block_ids": [10],
                        "native_hash_process_id": "123",
                        "score": 1.0,
                    }
                ],
                "selected_releases": [{"program_id": "p1"}],
            },
        },
        {
            "event_index": 3,
            "event_type": "FORCED_RELEASE_DECISION_BINDING",
            "payload": {
                "decision_id": "decision-1",
                "frozen_decision_boundary_id": "boundary-1",
                "forced_release_event_index": 2,
            },
        },
        {
            "event_index": 4,
            "event_type": "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
            "payload": {
                "decision_id": "decision-1",
                "frozen_decision_boundary_id": "boundary-1",
                "selected_native_block_ids": [10],
                "selection_trace": [
                    {
                        "snapshot_sha256": "a" * 64,
                        "branch": "DVA",
                        "selected_candidate_id": "entry-1",
                        "scores": {"entry-1": 0.5},
                    }
                ],
            },
        },
        {
            "event_index": 5,
            "event_type": "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
            "payload": {
                "decision_id": "decision-1",
                "frozen_decision_boundary_id": "boundary-1",
                "matched_physical_block_ids": [10],
                "unmatched_physical_block_ids": [],
                "hashless_physical_block_ids": [],
            },
        },
    ]


def test_extract_research_run_joins_decision_and_stable_content(tmp_path: Path) -> None:
    archive = tmp_path / "run.tar.gz"
    archive.write_bytes(b"archive")
    materialized = {
        "archive_sha256": "f" * 64,
        "record": {
            "run_id": "run-1",
            "system_id": "DVA_ER_V1",
            "group_id": "SWE_G01",
            "repeat_index": 1,
            "status": "PASS",
            "formal_group": False,
            "recomputed_tokens_E_minus_C": 16,
            "request_count": 1,
            "total_N": 100,
            "total_E": 80,
            "total_C": 64,
            "run_nec_sha256": "e" * 64,
        },
        "detail": {
            "totals": {"N": 100, "E": 80, "C": 64, "E_minus_C": 16},
            "requests": [
                {
                    "request_id": "p1:r1",
                    "program_id": "p1",
                    "N": 100,
                    "E": 80,
                    "C": 64,
                    "recomputed_tokens_E_minus_C": 16,
                }
            ],
        },
    }
    result = extract_research_run(
        archive_path=archive,
        materialized=materialized,
        run_contract={},
        controller_result={"native_completion_order": ["p1:r1"]},
        native_evidence=_events(),
    )
    assert result["run_metric"]["actual_prefill_tokens_N_minus_C"] == 36
    assert result["decision_chains"][0]["chain_status"] == ("COMPLETE_WITH_FORCED_DECISION")
    assert result["candidate_scores"][1]["source"] == "SELECTION_TRACE"
    physical = result["physical_content"][0]
    assert physical["content_identity"] == "stable-content-10"
    assert physical["cross_run_identity_status"] == "STABLE_NATIVE_CACHE_KEY"
    assert result["candidate_exposure"]["multi_candidate_decision_count"] == 0


def test_group_tables_emit_all_pairwise_differences() -> None:
    rows = []
    for system_index, system_id in enumerate(
        (
            "NATIVE",
            "CONTINUUM_OFFICIAL",
            "CONTINUUM_ADAPTED",
            "A1_ORIGINAL",
            "A3_SUFFIX",
            "DVA_ER_V1",
        )
    ):
        for repeat in (1, 2, 3):
            value = float(system_index * 10 + repeat)
            rows.append(
                {
                    "group_id": "SWE_G01",
                    "system_id": system_id,
                    "repeat_index": repeat,
                    "recomputed_tokens_E_minus_C": value,
                    "actual_prefill_tokens_N_minus_C": value,
                    "total_N": value,
                    "total_E": value,
                    "total_C": value,
                    "apc_cached_fraction_of_prompt_C_over_N": value,
                    "apc_cached_fraction_of_eligible_C_over_E": value,
                }
            )
    means, differences = _group_tables(rows)
    assert len(means) == 6
    assert len(differences) == 15
    first = next(
        row
        for row in differences
        if row["left_system_id"] == "NATIVE" and row["right_system_id"] == "CONTINUUM_OFFICIAL"
    )
    assert first["paired_differences"]["recomputed_tokens_E_minus_C"] == -10.0
