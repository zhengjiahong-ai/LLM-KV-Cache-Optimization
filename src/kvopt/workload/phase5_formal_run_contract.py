"""Fail-closed per-Run contract for the Formal-First GPU campaign."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path

from .phase5_formal_first import FORMAL_FIRST_SAP_SHA256, FORMAL_FIRST_SAP_VERSION
from .phase5_replay import canonical_sha256
from .phase5_system_runtime import SYSTEM_RUNTIME_CONTRACTS


class FormalRunContractError(ValueError):
    """A Formal run is not exactly bound to authorized inputs."""


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FormalRunContractError(f"{path} must contain an object")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def materialize_formal_run_contract(
    *,
    execution_manifest_path: Path,
    campaign_plan_path: Path,
    authorization_path: Path,
    input_index_path: Path,
    run_id: str,
) -> dict[str, object]:
    """Join one frozen plan row to externally materialized, hash-bound inputs."""

    manifest = _load(execution_manifest_path)
    plan = _load(campaign_plan_path)
    authorization = _load(authorization_path)
    inputs = _load(input_index_path)
    if manifest.get("schema_version") != "phase5.formal_first_execution_manifest.v1":
        raise FormalRunContractError("unsupported Formal execution manifest")
    if authorization.get("schema_version") != "phase5.formal_first_execution_authorization.v1":
        raise FormalRunContractError("unsupported Formal authorization")
    if authorization.get("formal_execution_authorized") is not True:
        raise FormalRunContractError("Formal execution is not authorized")
    for field in ("git_sha", "sap_sha256", "execution_manifest_sha256"):
        expected = _sha(execution_manifest_path) if field == "execution_manifest_sha256" else manifest.get(field)
        if authorization.get(field) != expected:
            raise FormalRunContractError(f"authorization {field} mismatch")
    if manifest.get("sap_version") != FORMAL_FIRST_SAP_VERSION or manifest.get(
        "sap_sha256"
    ) != FORMAL_FIRST_SAP_SHA256:
        raise FormalRunContractError("Formal SAP identity mismatch")
    if plan.get("plan_sha256") != manifest.get("campaign_plan_sha256"):
        raise FormalRunContractError("Campaign Plan identity mismatch")
    rows = plan.get("runs")
    if not isinstance(rows, list) or len(rows) != 192:
        raise FormalRunContractError("Campaign Plan is not the frozen 192-run matrix")
    matches = [row for row in rows if isinstance(row, Mapping) and row.get("run_id") == run_id]
    if len(matches) != 1:
        raise FormalRunContractError("run_id does not resolve exactly once")
    run = matches[0]
    if inputs.get("schema_version") != "phase5.formal_first_input_index.v1":
        raise FormalRunContractError("unsupported Formal input index")
    groups = inputs.get("groups")
    if not isinstance(groups, list):
        raise FormalRunContractError("Formal input Groups are absent")
    group_rows = [
        row
        for row in groups
        if isinstance(row, Mapping) and row.get("group_id") == run.get("group_id")
    ]
    if len(group_rows) != 1:
        raise FormalRunContractError("Formal input Group does not resolve exactly once")
    group = group_rows[0]
    if group.get("workload_seal_sha256") != run.get("workload_seal_sha256"):
        raise FormalRunContractError("Formal input workload identity mismatch")
    if group.get("arrival_realization_sha256") != run.get("arrival_realization_sha256"):
        raise FormalRunContractError("Formal input arrival identity mismatch")
    requests = group.get("request_inputs")
    arrivals = group.get("logical_arrival_seconds_by_request")
    enqueue = group.get("expected_native_enqueue_order")
    timers = group.get("controller_timers")
    if not isinstance(requests, list) or not isinstance(arrivals, Mapping) or not isinstance(
        enqueue, list
    ) or not isinstance(timers, list):
        raise FormalRunContractError("Formal replay inputs are incomplete")
    if any(not isinstance(row, Mapping) for row in requests) or any(
        not isinstance(row, Mapping) for row in timers
    ):
        raise FormalRunContractError("Formal request or Timer rows are invalid")
    request_ids = [row.get("request_id") for row in requests if isinstance(row, Mapping)]
    if (
        len(request_ids) != len(requests)
        or request_ids != enqueue
        or set(arrivals) != set(enqueue)
        or len(enqueue) != len(set(enqueue))
        or any(
            isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
            for value in arrivals.values()
        )
    ):
        raise FormalRunContractError("Formal request and arrival identities differ")
    for row in requests:
        assert isinstance(row, Mapping)
        token_ids = row.get("token_ids")
        if not isinstance(token_ids, list) or not token_ids or canonical_sha256(token_ids) != row.get(
            "token_ids_sha256"
        ):
            raise FormalRunContractError("Formal Prompt Token IDs are invalid")
    system_id = run.get("system_id")
    runtime = SYSTEM_RUNTIME_CONTRACTS.get(str(system_id))
    if runtime is None:
        raise FormalRunContractError("Formal System identity is unknown")
    indexed_policies = group.get("policy_id_by_system")
    if not isinstance(indexed_policies, Mapping) or indexed_policies.get(system_id) != runtime.get(
        "policy_id"
    ):
        raise FormalRunContractError("Formal input policy identity mismatch")
    payload = {
        "schema_version": "phase5.formal_first_run_contract.v1",
        "status": "READY_FOR_SINGLE_EXECUTION",
        "run_id": run_id,
        "system_id": system_id,
        "policy_id": runtime["policy_id"],
        "stratum": run.get("stratum"),
        "group_id": run.get("group_id"),
        "repeat_index": run.get("repeat_index"),
        "execution_position": run.get("execution_order_index"),
        "git_sha": manifest.get("git_sha"),
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "execution_manifest_file_sha256": _sha(execution_manifest_path),
        "campaign_plan_file_sha256": _sha(campaign_plan_path),
        "authorization_file_sha256": _sha(authorization_path),
        "input_index_file_sha256": _sha(input_index_path),
        "expected_native_enqueue_order": enqueue,
        "expected_enqueue_sequence_sha256": canonical_sha256(enqueue),
        "logical_arrival_seconds_by_request": dict(arrivals),
        "request_inputs": [dict(row) for row in requests],
        "controller_timers": [dict(row) for row in timers],
        "timer_runtime_rule": "REMAINING_DELAY_FROM_FROZEN_ABSOLUTE_ARRIVAL_AFTER_REAL_TERMINAL",
        "automatic_retry_allowed": False,
        "formal_execution_authorized": True,
        "calibration_execution": False,
    }
    return {**payload, "run_contract_sha256": canonical_sha256(payload)}


def claim_formal_run_once(
    *, state_root: Path, run_contract: Mapping[str, object], git_sha: str
) -> Path:
    """Atomically consume one authorized Formal Run ID."""

    if run_contract.get("formal_execution_authorized") is not True:
        raise FormalRunContractError("Formal run claim lacks authorization")
    run_id = run_contract.get("run_id")
    if not isinstance(run_id, str) or not run_id or git_sha != run_contract.get("git_sha"):
        raise FormalRunContractError("Formal run claim identity mismatch")
    state_root.mkdir(parents=True, exist_ok=True)
    claim = state_root / f".{run_id}.consumed.json"
    payload = {
        "schema_version": "phase5.formal_first_run_consumption.v1",
        "run_id": run_id,
        "git_sha": git_sha,
        "run_contract_sha256": run_contract.get("run_contract_sha256"),
        "execution_manifest_file_sha256": run_contract.get(
            "execution_manifest_file_sha256"
        ),
        "automatic_retry_allowed": False,
    }
    try:
        descriptor = os.open(claim, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise FormalRunContractError("Formal run was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    return claim
