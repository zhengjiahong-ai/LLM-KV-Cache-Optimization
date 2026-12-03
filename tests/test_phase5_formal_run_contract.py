from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kvopt.workload.phase5_formal_run_contract import (
    FormalRunContractError,
    claim_formal_run_once,
    materialize_formal_run_contract,
)
from kvopt.workload.phase5_replay import canonical_sha256


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _fixtures(tmp_path: Path) -> tuple[Path, Path, Path, Path, str]:
    run_id = "phase5-formal-swe-g05-r1-native"
    token_ids = [1, 2, 3]
    plan_payload = {
        "schema_version": "phase5.dual_stratum_formal_first_campaign_plan.v3",
        "run_count": 192,
        "runs": [
            {
                "run_id": run_id if index == 0 else f"placeholder-{index}",
                "system_id": "NATIVE",
                "stratum": "SWE_BENCH" if index < 96 else "BFCL_DERIVED_CONTROLLED_TIMING",
                "group_id": "SWE_G05" if index < 96 else "BFCL_DERIVED_G04",
                "repeat_index": 1,
                "execution_order_index": index % 6,
                "workload_seal_sha256": "a" * 64,
                "arrival_realization_sha256": "b" * 64,
            }
            for index in range(192)
        ],
    }
    plan = {**plan_payload, "plan_sha256": canonical_sha256(plan_payload)}
    plan_path = tmp_path / "plan.json"
    _write(plan_path, plan)
    manifest = {
        "schema_version": "phase5.formal_first_execution_manifest.v1",
        "git_sha": "c" * 40,
        "sap_version": "phase5.dual-stratum-sap.v1.1",
        "sap_sha256": "6ee55e300d20b66a661e6db4eb0e97131b8ca20050aa729c6b56f8a0049df4d3",
        "campaign_plan_sha256": plan["plan_sha256"],
    }
    manifest_path = tmp_path / "manifest.json"
    _write(manifest_path, manifest)
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    authorization = {
        "schema_version": "phase5.formal_first_execution_authorization.v1",
        "formal_execution_authorized": True,
        "git_sha": "c" * 40,
        "sap_sha256": manifest["sap_sha256"],
        "execution_manifest_sha256": manifest_sha,
    }
    auth_path = tmp_path / "auth.json"
    _write(auth_path, authorization)
    request_id = "request-1"
    index = {
        "schema_version": "phase5.formal_first_input_index.v1",
        "groups": [
            {
                "group_id": "SWE_G05",
                "workload_seal_sha256": "a" * 64,
                "arrival_realization_sha256": "b" * 64,
                "policy_id_by_system": {"NATIVE": "VLLM_NATIVE_LRU"},
                "request_inputs": [
                    {
                        "request_id": request_id,
                        "program_id": "p1",
                        "session_id": "s1",
                        "source_trace_sha256": "d" * 64,
                        "token_ids": token_ids,
                        "token_ids_sha256": canonical_sha256(token_ids),
                    }
                ],
                "expected_native_enqueue_order": [request_id],
                "logical_arrival_seconds_by_request": {request_id: 0.0},
                "controller_timers": [],
            }
        ],
    }
    index_path = tmp_path / "inputs.json"
    _write(index_path, index)
    return manifest_path, plan_path, auth_path, index_path, run_id


def test_formal_contract_binds_authorization_plan_and_inputs(tmp_path: Path) -> None:
    manifest, plan, auth, inputs, run_id = _fixtures(tmp_path)
    contract = materialize_formal_run_contract(
        execution_manifest_path=manifest,
        campaign_plan_path=plan,
        authorization_path=auth,
        input_index_path=inputs,
        run_id=run_id,
    )
    assert contract["status"] == "READY_FOR_SINGLE_EXECUTION"
    assert contract["formal_execution_authorized"] is True
    assert contract["automatic_retry_allowed"] is False
    claim = claim_formal_run_once(
        state_root=tmp_path / "state", run_contract=contract, git_sha="c" * 40
    )
    assert claim.is_file()
    with pytest.raises(FormalRunContractError, match="already consumed"):
        claim_formal_run_once(
            state_root=tmp_path / "state", run_contract=contract, git_sha="c" * 40
        )


def test_formal_contract_rejects_changed_authorization(tmp_path: Path) -> None:
    manifest, plan, auth, inputs, run_id = _fixtures(tmp_path)
    value = json.loads(auth.read_text())
    value["execution_manifest_sha256"] = "0" * 64
    _write(auth, value)
    with pytest.raises(FormalRunContractError, match="execution_manifest_sha256"):
        materialize_formal_run_contract(
            execution_manifest_path=manifest,
            campaign_plan_path=plan,
            authorization_path=auth,
            input_index_path=inputs,
            run_id=run_id,
        )
