from __future__ import annotations

import pytest

from kvopt.workload.phase5_calibration_analysis import (
    CalibrationAnalysisError,
    _archive_member,
    materialize_calibration_run_record,
)


def _event(
    event_index: int,
    event_type: str,
    request_id: str,
    payload: dict[str, object],
):
    return {
        "event_index": event_index,
        "event_type": event_type,
        "request_id": request_id,
        "payload": payload,
    }


def _inputs():
    contract = {
        "status": "READY_FOR_SINGLE_EXECUTION",
        "formal_execution_authorized": False,
        "run_id": "cal:SWE_G01:A1:r1",
        "system_id": "A1_ORIGINAL",
        "group_id": "SWE_G01",
        "repeat_index": 1,
        "expected_native_enqueue_order": ["p1:r1", "p2:r1", "p1:r2"],
        "request_inputs": [
            {"request_id": "p1:r1", "program_id": "p1"},
            {"request_id": "p2:r1", "program_id": "p2"},
            {"request_id": "p1:r2", "program_id": "p1"},
        ],
    }
    run = {"status": "PASS"}
    validation = {"status": "PASS", "nec_materialization_ready": True}
    common = {
        "native_hash_block_size": 16,
        "native_hash_process_id": "engine-7",
        "native_hash_function": "SHA256_CBOR_BYTES",
    }
    a, b, c = "a" * 64, "b" * 64, "c" * 64
    evidence = [
        _event(
            0,
            "VLLM_NATIVE_REQUEST_OBSERVATION",
            "p1:r1",
            {
                **common,
                "native_prompt_tokens": 32,
                "native_cached_prefix_tokens": 0,
                "native_apc_block_hashes": [a, b],
            },
        ),
        _event(
            2,
            "VLLM_NATIVE_REQUEST_OBSERVATION",
            "p2:r1",
            {
                **common,
                "native_prompt_tokens": 32,
                "native_cached_prefix_tokens": 16,
                "native_apc_block_hashes": [a, c],
            },
        ),
        _event(
            4,
            "VLLM_NATIVE_REQUEST_OBSERVATION",
            "p1:r2",
            {
                **common,
                "native_prompt_tokens": 48,
                "native_cached_prefix_tokens": 16,
                "native_apc_block_hashes": [a, b, c],
            },
        ),
        _event(
            1,
            "VLLM_PREFIX_SNAPSHOT",
            "p1:r1",
            {
                **common,
                "ordered_native_hashes": [a, b],
                "hash_num_tokens": 32,
            },
        ),
        _event(
            3,
            "VLLM_PREFIX_SNAPSHOT",
            "p2:r1",
            {
                **common,
                "ordered_native_hashes": [a, c],
                "hash_num_tokens": 32,
            },
        ),
        _event(
            5,
            "VLLM_PREFIX_SNAPSHOT",
            "p1:r2",
            {
                **common,
                "ordered_native_hashes": [a, b, c],
                "hash_num_tokens": 48,
            },
        ),
    ]
    return contract, run, validation, evidence


def test_materializes_independent_run_level_e_minus_c() -> None:
    contract, run, validation, evidence = _inputs()
    result = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run,
        evidence_validation=validation,
        native_evidence=evidence,
    )
    assert result["record"]["request_count"] == 3
    assert result["record"]["total_E"] == 48
    assert result["record"]["total_C"] == 32
    assert result["record"]["recomputed_tokens_E_minus_C"] == 16
    assert result["detail"]["requests"][1]["E"] == 16
    assert result["detail"]["requests"][1]["e_source_request_id"] == "p1:r1"
    assert result["detail"]["e_source"] == (
        "INDEPENDENT_LONGEST_COMPATIBLE_PRIOR_INITIAL_APC_OR_PREFIX_SNAPSHOT_"
        "STRICTLY_BEFORE_CURRENT_INITIAL_APC"
    )


def test_formal_role_preserves_stratum_and_requires_formal_authorization() -> None:
    contract, run, validation, evidence = _inputs()
    contract.update(
        {
            "formal_execution_authorized": True,
            "stratum": "BFCL_DERIVED_CONTROLLED_TIMING",
        }
    )
    result = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run,
        evidence_validation=validation,
        native_evidence=evidence,
        execution_role="FORMAL",
    )
    assert result["record"]["formal_group"] is True
    assert result["record"]["stratum"] == "BFCL_DERIVED_CONTROLLED_TIMING"
    assert result["detail"]["schema_version"] == "phase5.formal_run_nec.v1"

    contract["formal_execution_authorized"] = False
    with pytest.raises(CalibrationAnalysisError, match="Formal archive"):
        materialize_calibration_run_record(
            run_contract=contract,
            run_result=run,
            evidence_validation=validation,
            native_evidence=evidence,
            execution_role="FORMAL",
        )


def test_rejects_c_larger_than_independently_derived_e() -> None:
    contract, run, validation, evidence = _inputs()
    evidence[2]["payload"]["native_apc_block_hashes"] = ["f" * 64] * 3
    with pytest.raises(CalibrationAnalysisError, match="0 <= C <= E <= N"):
        materialize_calibration_run_record(
            run_contract=contract,
            run_result=run,
            evidence_validation=validation,
            native_evidence=evidence,
        )


def test_uses_initial_apc_lookup_not_self_prefill_final_lookup() -> None:
    contract, run, validation, evidence = _inputs()
    initial = evidence[2]
    initial["event_type"] = "VLLM_NATIVE_REQUEST_PROBE"
    initial["payload"].update(
        {
            "native_apc_lookup_attempt_index": 1,
            "native_apc_lookup_attempt_count": 2,
            "native_apc_observation_role": "SUPERSEDED_SCHEDULING_PROBE",
        }
    )
    final = {
        **initial,
        "event_index": 5,
        "event_type": "VLLM_NATIVE_REQUEST_OBSERVATION",
        "payload": {
            **initial["payload"],
            "native_prompt_tokens": 64,
            "native_cached_prefix_tokens": 48,
            "native_apc_block_hashes": ["a" * 64, "b" * 64, "c" * 64, "d" * 64],
            "native_apc_lookup_attempt_index": 2,
            "native_apc_observation_role": "FINAL_PRE_ALLOCATION_LOOKUP",
        },
    }
    evidence[-1]["event_index"] = 6
    evidence.insert(3, final)
    result = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run,
        evidence_validation=validation,
        native_evidence=evidence,
    )
    request = result["detail"]["requests"][2]
    assert request["N"] == 48
    assert request["C"] == 16
    assert request["E"] == 32
    assert result["detail"]["c_source"] == ("INITIAL_NATIVE_APC_LOOKUP_BEFORE_SELF_PREFILL")


def test_inflight_cross_program_prefix_uses_prior_initial_lookup() -> None:
    contract, run, validation, evidence = _inputs()
    evidence[3]["event_index"] = 7
    result = materialize_calibration_run_record(
        run_contract=contract,
        run_result=run,
        evidence_validation=validation,
        native_evidence=evidence,
    )
    request = result["detail"]["requests"][1]
    assert request["C"] == 16
    assert request["E"] == 16
    assert request["historical_snapshot_count"] == 0
    assert request["e_source_type"] == "INITIAL_NATIVE_APC_LOOKUP"
    assert request["e_source_request_id"] == "p1:r1"


def test_optional_legacy_archive_member_can_be_absent(tmp_path) -> None:
    import tarfile

    archive_path = tmp_path / "legacy.tar.gz"
    source = tmp_path / "run.json"
    source.write_text("{}\n", encoding="utf-8")
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(source, arcname="run.json")
    with tarfile.open(archive_path, "r:gz") as archive:
        assert _archive_member(archive, "evidence-validation.json", required=False) is None
        with pytest.raises(CalibrationAnalysisError, match="exactly one"):
            _archive_member(archive, "evidence-validation.json")
