from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kvopt.workload.phase5_a0_diagnostic_execution import (
    AUTHORIZATION_SCHEMA,
    DIAGNOSTIC_MATRIX,
    Phase5A0DiagnosticExecutionError,
    build_diagnostic_manifest,
    build_diagnostic_plan,
    evaluate_native_runtime_conformance,
    materialize_diagnostic_run_contract,
)
from kvopt.workload.phase5_replay import canonical_sha256
from kvopt.workload.phase5_system_runtime import SYSTEM_RUNTIME_CONTRACTS


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixtures(tmp_path: Path):
    source_rows = []
    for index, (stratum, group_id, _variant, system_id) in enumerate(DIAGNOSTIC_MATRIX):
        key = (stratum, group_id, system_id)
        if any((row["stratum"], row["group_id"], row["system_id"]) == key for row in source_rows):
            continue
        source_rows.append(
            {
                "run_id": f"source-{index}",
                "stratum": stratum,
                "group_id": group_id,
                "system_id": system_id,
                "repeat_index": 1,
                "workload_seal_sha256": "a" * 64,
                "arrival_realization_sha256": "b" * 64,
            }
        )
    plan = build_diagnostic_plan(formal_plan={"runs": source_rows})
    plan_path = tmp_path / "plan.json"
    _write(plan_path, plan)
    request = {
        "request_id": "p:turn:1",
        "program_id": "p",
        "session_id": "s",
        "source_trace_sha256": "c" * 64,
        "token_ids": [1, 2, 3],
        "token_ids_sha256": canonical_sha256([1, 2, 3]),
    }
    groups = []
    for group_id in ("SWE_G05", "BFCL_DERIVED_G04"):
        groups.append(
            {
                "group_id": group_id,
                "workload_seal_sha256": "a" * 64,
                "arrival_realization_sha256": "b" * 64,
                "policy_id_by_system": {
                    key: value["policy_id"] for key, value in SYSTEM_RUNTIME_CONTRACTS.items()
                },
                "request_inputs": [request],
                "expected_native_enqueue_order": ["p:turn:1"],
                "logical_arrival_seconds_by_request": {"p:turn:1": 0.0},
                "controller_timers": [],
            }
        )
    index_path = tmp_path / "inputs.json"
    _write(index_path, {"schema_version": "phase5.formal_first_input_index.v1", "groups": groups})
    manifest = build_diagnostic_manifest(
        git_sha="d" * 40, plan=plan, input_index_sha256=_sha(index_path)
    )
    manifest_path = tmp_path / "manifest.json"
    _write(manifest_path, manifest)
    auth = {
        "schema_version": AUTHORIZATION_SCHEMA,
        "gpu_execution_authorized": True,
        "git_sha": "d" * 40,
        "diagnostic_contract_sha256": manifest["diagnostic_contract_sha256"],
        "execution_manifest_sha256": _sha(manifest_path),
        "campaign_plan_sha256": _sha(plan_path),
        "input_index_sha256": _sha(index_path),
    }
    auth_path = tmp_path / "authorization.json"
    _write(auth_path, auth)
    return manifest_path, plan_path, auth_path, index_path, plan


def test_fixed_matrix_starts_with_repaired_a0_gate(tmp_path: Path) -> None:
    manifest, plan_path, auth, inputs, plan = _fixtures(tmp_path)
    rows = plan["runs"]
    assert len(rows) == 8
    assert rows[0]["runtime_variant"] == "REPAIRED_A0"
    assert rows[0]["native_runtime_conformance_gate"] is True
    contract = materialize_diagnostic_run_contract(
        execution_manifest_path=manifest,
        campaign_plan_path=plan_path,
        authorization_path=auth,
        input_index_path=inputs,
        run_id=rows[0]["run_id"],
    )
    assert contract["foundation_mode"] == "FULL_SYSTEM_DIAGNOSTIC_V1"
    assert contract["automatic_retry_allowed"] is False


def test_cache_only_arm_cannot_enable_full_foundation(tmp_path: Path) -> None:
    manifest, plan_path, auth, inputs, plan = _fixtures(tmp_path)
    run = next(row for row in plan["runs"] if row["runtime_variant"] == "CACHE_ONLY_A0")
    contract = materialize_diagnostic_run_contract(
        execution_manifest_path=manifest,
        campaign_plan_path=plan_path,
        authorization_path=auth,
        input_index_path=inputs,
        run_id=run["run_id"],
    )
    assert contract["foundation_mode"] == "CACHE_ONLY_HISTORICAL"
    assert contract["a0_diagnostic_contract_sha256"] is None


def test_changed_authorization_fails_closed(tmp_path: Path) -> None:
    manifest, plan_path, auth, inputs, plan = _fixtures(tmp_path)
    value = json.loads(auth.read_text())
    value["input_index_sha256"] = "0" * 64
    _write(auth, value)
    with pytest.raises(Phase5A0DiagnosticExecutionError, match="input_index_sha256"):
        materialize_diagnostic_run_contract(
            execution_manifest_path=manifest,
            campaign_plan_path=plan_path,
            authorization_path=auth,
            input_index_path=inputs,
            run_id=plan["runs"][0]["run_id"],
        )


def test_native_gate_accepts_real_cold_start_without_empirical_branch() -> None:
    event_types = (
        "PREFILL_RELOAD_PROVIDER_QUERIED",
        "TTL_DECISION_OBSERVED",
        "PHASE5_PROGRAM_AWARE_SCHEDULER_ORDER",
        "PHASE5_PROGRAM_AWARE_ADMISSION_OBSERVED",
        "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
        "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
        "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY",
    )
    rows = [
        {
            "event_index": index,
            "event_type": event,
            "payload": ({"history_mode": "COLD_START"} if event == "TTL_DECISION_OBSERVED" else {}),
        }
        for index, event in enumerate(event_types, 1)
    ]
    result = evaluate_native_runtime_conformance(
        rows,
        {
            "foundation_mode": "FULL_SYSTEM_DIAGNOSTIC_V1",
            "same_engine_core": True,
            "native_objects_cross_process": False,
            "control_transport": "ASYNCMPLCLIENT_UTILITY_RPC",
            "program_aware_scheduler": "CONTROLLED_CONTINUUM_POLICY",
        },
    )
    assert result["status"] == "PASS_NATIVE_RUNTIME_CONFORMANCE"
    assert result["ttl_validation"]["COLD_START_FALLBACK"] == "PASS"
    assert result["ttl_validation"]["EMPIRICAL_HISTORY_BRANCH"] == "NOT_PROVEN"


def test_native_gate_recognizes_lowercase_global_empirical_history() -> None:
    event_types = (
        "PREFILL_RELOAD_PROVIDER_QUERIED",
        "TTL_DECISION_OBSERVED",
        "PHASE5_PROGRAM_AWARE_SCHEDULER_ORDER",
        "PHASE5_PROGRAM_AWARE_ADMISSION_OBSERVED",
        "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
        "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
        "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY",
    )
    rows = [
        {
            "event_index": index,
            "event_type": event,
            "payload": ({"history_mode": "global"} if event == "TTL_DECISION_OBSERVED" else {}),
        }
        for index, event in enumerate(event_types)
    ]
    result = evaluate_native_runtime_conformance(
        rows,
        {
            "foundation_mode": "FULL_SYSTEM_DIAGNOSTIC_V1",
            "same_engine_core": True,
            "native_objects_cross_process": False,
            "control_transport": "ASYNCMPLCLIENT_UTILITY_RPC",
            "program_aware_scheduler": "CONTROLLED_CONTINUUM_POLICY",
        },
    )
    assert result["status"] == "PASS_NATIVE_RUNTIME_CONFORMANCE"
    assert result["ttl_validation"]["EMPIRICAL_HISTORY_BRANCH"] == "PASS"


def test_native_gate_fails_without_physical_outcome() -> None:
    result = evaluate_native_runtime_conformance(
        [
            {
                "event_index": 1,
                "event_type": "TTL_DECISION_OBSERVED",
                "payload": {"history_mode": "COLD_START"},
            }
        ],
        {},
    )
    assert result["status"] == "FAIL_CLOSED"
