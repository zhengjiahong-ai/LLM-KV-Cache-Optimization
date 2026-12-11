"""Fail-closed execution contract for the M1-approved eight-run A0 diagnostic."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_a0_full_system_foundation import load_diagnostic_contract
from .phase5_replay import canonical_sha256
from .phase5_system_runtime import SYSTEM_RUNTIME_CONTRACTS

MANIFEST_SCHEMA = "phase5.a0_full_system_diagnostic_execution_manifest.v1"
PLAN_SCHEMA = "phase5.a0_full_system_diagnostic_campaign_plan.v1"
AUTHORIZATION_SCHEMA = "phase5.a0_full_system_diagnostic_execution_authorization.v1"
RUN_CONTRACT_SCHEMA = "phase5.a0_full_system_diagnostic_run_contract.v1"

DIAGNOSTIC_MATRIX = (
    ("SWE_BENCH", "SWE_G05", "REPAIRED_A0", "CONTINUUM_ADAPTED"),
    ("SWE_BENCH", "SWE_G05", "REPAIRED_A3", "A3_SUFFIX"),
    ("SWE_BENCH", "SWE_G05", "CACHE_ONLY_A0", "CONTINUUM_ADAPTED"),
    ("SWE_BENCH", "SWE_G05", "CONTINUUM_OFFICIAL", "CONTINUUM_OFFICIAL"),
    (
        "BFCL_DERIVED_CONTROLLED_TIMING",
        "BFCL_DERIVED_G04",
        "REPAIRED_A0",
        "CONTINUUM_ADAPTED",
    ),
    (
        "BFCL_DERIVED_CONTROLLED_TIMING",
        "BFCL_DERIVED_G04",
        "REPAIRED_A3",
        "A3_SUFFIX",
    ),
    (
        "BFCL_DERIVED_CONTROLLED_TIMING",
        "BFCL_DERIVED_G04",
        "CACHE_ONLY_A0",
        "CONTINUUM_ADAPTED",
    ),
    (
        "BFCL_DERIVED_CONTROLLED_TIMING",
        "BFCL_DERIVED_G04",
        "CONTINUUM_OFFICIAL",
        "CONTINUUM_OFFICIAL",
    ),
)


class Phase5A0DiagnosticExecutionError(RuntimeError):
    """The diagnostic differs from the M1-approved fixed eight-run contract."""


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise Phase5A0DiagnosticExecutionError(f"{path} must contain an object")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_id(stratum: str, group_id: str, variant: str) -> str:
    return f"phase5-a0-diagnostic-{stratum.lower()}-{group_id}-r1-{variant.lower()}"


def build_diagnostic_plan(*, formal_plan: Mapping[str, object]) -> dict[str, object]:
    """Bind the fixed matrix to workload identities already frozen for Formal."""

    source_rows = formal_plan.get("runs")
    if not isinstance(source_rows, list):
        raise Phase5A0DiagnosticExecutionError("source Formal plan lacks runs")
    rows: list[dict[str, object]] = []
    for position, (stratum, group_id, variant, system_id) in enumerate(DIAGNOSTIC_MATRIX, 1):
        matches = [
            row
            for row in source_rows
            if isinstance(row, Mapping)
            and row.get("stratum") == stratum
            and row.get("group_id") == group_id
            and row.get("system_id") == system_id
            and row.get("repeat_index") == 1
        ]
        if len(matches) != 1:
            raise Phase5A0DiagnosticExecutionError(
                f"source Formal identity does not resolve once: {group_id}/{system_id}"
            )
        source = matches[0]
        rows.append(
            {
                "execution_order_index": position,
                "run_id": _run_id(stratum, group_id, variant),
                "stratum": stratum,
                "group_id": group_id,
                "repeat_index": 1,
                "runtime_variant": variant,
                "system_id": system_id,
                "policy_id": SYSTEM_RUNTIME_CONTRACTS[system_id]["policy_id"],
                "workload_seal_sha256": source.get("workload_seal_sha256"),
                "arrival_realization_sha256": source.get("arrival_realization_sha256"),
                "source_formal_run_id": source.get("run_id"),
                "native_runtime_conformance_gate": position == 1,
            }
        )
    payload: dict[str, object] = {
        "schema_version": PLAN_SCHEMA,
        "status": "FROZEN_FIXED_EIGHT_RUN_MATRIX",
        "run_count": 8,
        "automatic_retry_allowed": False,
        "first_run_is_native_runtime_conformance_gate": True,
        "gate_pass_continues_remaining_runs": True,
        "gate_failure_stops_campaign": True,
        "runs": rows,
    }
    return {**payload, "plan_sha256": canonical_sha256(payload)}


def build_diagnostic_manifest(
    *, git_sha: str, plan: Mapping[str, object], input_index_sha256: str
) -> dict[str, object]:
    diagnostic = load_diagnostic_contract()
    payload: dict[str, object] = {
        "schema_version": MANIFEST_SCHEMA,
        "status": "READY_FOR_M1_BOUND_EXECUTION_AUTHORIZATION",
        "git_sha": git_sha,
        "diagnostic_contract_id": diagnostic["contract_id"],
        "diagnostic_contract_sha256": diagnostic["file_sha256"],
        "campaign_plan_sha256": plan.get("plan_sha256"),
        "input_index_sha256": input_index_sha256,
        "run_count": 8,
        "gpu_execution_authorized": False,
        "historical_archives_mutable": False,
        "automatic_retry_allowed": False,
    }
    return {**payload, "manifest_content_sha256": canonical_sha256(payload)}


def materialize_diagnostic_run_contract(
    *,
    execution_manifest_path: Path,
    campaign_plan_path: Path,
    authorization_path: Path,
    input_index_path: Path,
    run_id: str,
) -> dict[str, object]:
    manifest = _load(execution_manifest_path)
    plan = _load(campaign_plan_path)
    authorization = _load(authorization_path)
    inputs = _load(input_index_path)
    if manifest.get("schema_version") != MANIFEST_SCHEMA:
        raise Phase5A0DiagnosticExecutionError("unsupported diagnostic manifest")
    if plan.get("schema_version") != PLAN_SCHEMA:
        raise Phase5A0DiagnosticExecutionError("unsupported diagnostic plan")
    if authorization.get("schema_version") != AUTHORIZATION_SCHEMA:
        raise Phase5A0DiagnosticExecutionError("unsupported diagnostic authorization")
    if authorization.get("gpu_execution_authorized") is not True:
        raise Phase5A0DiagnosticExecutionError("diagnostic GPU execution is not authorized")
    for key, expected in (
        ("git_sha", manifest.get("git_sha")),
        ("diagnostic_contract_sha256", manifest.get("diagnostic_contract_sha256")),
        ("execution_manifest_sha256", _sha(execution_manifest_path)),
        ("campaign_plan_sha256", _sha(campaign_plan_path)),
        ("input_index_sha256", _sha(input_index_path)),
    ):
        if authorization.get(key) != expected:
            raise Phase5A0DiagnosticExecutionError(f"authorization {key} mismatch")
    if manifest.get("input_index_sha256") != _sha(input_index_path):
        raise Phase5A0DiagnosticExecutionError("manifest input index mismatch")
    if plan.get("plan_sha256") != manifest.get("campaign_plan_sha256"):
        raise Phase5A0DiagnosticExecutionError("manifest campaign plan mismatch")
    rows = plan.get("runs")
    if not isinstance(rows, list) or len(rows) != 8:
        raise Phase5A0DiagnosticExecutionError("diagnostic plan is not eight runs")
    observed_matrix = tuple(
        (
            row.get("stratum"),
            row.get("group_id"),
            row.get("runtime_variant"),
            row.get("system_id"),
        )
        for row in rows
        if isinstance(row, Mapping)
    )
    if observed_matrix != DIAGNOSTIC_MATRIX:
        raise Phase5A0DiagnosticExecutionError("diagnostic matrix or order differs")
    matches = [row for row in rows if isinstance(row, Mapping) and row.get("run_id") == run_id]
    if len(matches) != 1:
        raise Phase5A0DiagnosticExecutionError("diagnostic run_id does not resolve once")
    run = matches[0]
    groups = inputs.get("groups")
    if inputs.get("schema_version") != "phase5.formal_first_input_index.v1" or not isinstance(
        groups, list
    ):
        raise Phase5A0DiagnosticExecutionError("unsupported Formal input index")
    group_matches = [
        row
        for row in groups
        if isinstance(row, Mapping) and row.get("group_id") == run.get("group_id")
    ]
    if len(group_matches) != 1:
        raise Phase5A0DiagnosticExecutionError("diagnostic input Group does not resolve once")
    group = group_matches[0]
    for key in ("workload_seal_sha256", "arrival_realization_sha256"):
        if group.get(key) != run.get(key):
            raise Phase5A0DiagnosticExecutionError(f"diagnostic {key} mismatch")
    requests = group.get("request_inputs")
    arrivals = group.get("logical_arrival_seconds_by_request")
    enqueue = group.get("expected_native_enqueue_order")
    timers = group.get("controller_timers")
    if (
        not isinstance(requests, list)
        or not isinstance(arrivals, Mapping)
        or not isinstance(enqueue, list)
        or not isinstance(timers, list)
    ):
        raise Phase5A0DiagnosticExecutionError("diagnostic replay inputs are incomplete")
    request_ids = [row.get("request_id") for row in requests if isinstance(row, Mapping)]
    if request_ids != enqueue or set(arrivals) != set(enqueue):
        raise Phase5A0DiagnosticExecutionError("diagnostic request identities differ")
    for request in requests:
        if not isinstance(request, Mapping):
            raise Phase5A0DiagnosticExecutionError("diagnostic request row is malformed")
        token_ids = request.get("token_ids")
        if (
            not isinstance(token_ids, list)
            or not token_ids
            or canonical_sha256(token_ids) != request.get("token_ids_sha256")
        ):
            raise Phase5A0DiagnosticExecutionError("diagnostic Prompt Token IDs are invalid")
    variant = str(run.get("runtime_variant"))
    repaired = variant in {"REPAIRED_A0", "REPAIRED_A3"}
    diagnostic = load_diagnostic_contract()
    system_id = str(run.get("system_id"))
    runtime = SYSTEM_RUNTIME_CONTRACTS.get(system_id)
    indexed_policies = group.get("policy_id_by_system")
    if (
        runtime is None
        or run.get("policy_id") != runtime["policy_id"]
        or not isinstance(indexed_policies, Mapping)
        or indexed_policies.get(system_id) != runtime["policy_id"]
    ):
        raise Phase5A0DiagnosticExecutionError("diagnostic policy identity mismatch")
    payload: dict[str, object] = {
        "schema_version": RUN_CONTRACT_SCHEMA,
        "status": "READY_FOR_SINGLE_EXECUTION",
        "run_id": run_id,
        "system_id": run.get("system_id"),
        "policy_id": run.get("policy_id"),
        "runtime_variant": variant,
        "foundation_mode": ("FULL_SYSTEM_DIAGNOSTIC_V1" if repaired else "CACHE_ONLY_HISTORICAL"),
        "a0_diagnostic_contract_id": diagnostic["contract_id"] if repaired else None,
        "a0_diagnostic_contract_sha256": diagnostic["file_sha256"] if repaired else None,
        "native_runtime_conformance_gate": run.get("native_runtime_conformance_gate", False),
        "stratum": run.get("stratum"),
        "group_id": run.get("group_id"),
        "repeat_index": 1,
        "execution_position": run.get("execution_order_index"),
        "git_sha": manifest.get("git_sha"),
        "execution_manifest_file_sha256": _sha(execution_manifest_path),
        "campaign_plan_file_sha256": _sha(campaign_plan_path),
        "authorization_file_sha256": _sha(authorization_path),
        "input_index_file_sha256": _sha(input_index_path),
        "expected_native_enqueue_order": enqueue,
        "expected_enqueue_sequence_sha256": canonical_sha256(enqueue),
        "logical_arrival_seconds_by_request": dict(arrivals),
        "request_inputs": [dict(row) for row in requests if isinstance(row, Mapping)],
        "controller_timers": [dict(row) for row in timers if isinstance(row, Mapping)],
        "timer_runtime_rule": "REMAINING_DELAY_FROM_FROZEN_ABSOLUTE_ARRIVAL_AFTER_REAL_TERMINAL",
        "automatic_retry_allowed": False,
        "formal_execution_authorized": True,
        "diagnostic_execution": True,
        "calibration_execution": False,
    }
    return {**payload, "run_contract_sha256": canonical_sha256(payload)}


def claim_diagnostic_run_once(
    *, state_root: Path, run_contract: Mapping[str, object], git_sha: str
) -> Path:
    if run_contract.get("diagnostic_execution") is not True:
        raise Phase5A0DiagnosticExecutionError("run claim is not diagnostic")
    run_id = run_contract.get("run_id")
    if not isinstance(run_id, str) or git_sha != run_contract.get("git_sha"):
        raise Phase5A0DiagnosticExecutionError("diagnostic run claim identity mismatch")
    state_root.mkdir(parents=True, exist_ok=True)
    claim = state_root / f".{run_id}.consumed.json"
    payload = {
        "schema_version": "phase5.a0_full_system_diagnostic_run_consumption.v1",
        "run_id": run_id,
        "git_sha": git_sha,
        "run_contract_sha256": run_contract.get("run_contract_sha256"),
        "automatic_retry_allowed": False,
    }
    try:
        descriptor = os.open(claim, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise Phase5A0DiagnosticExecutionError("diagnostic run was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    return claim


def evaluate_native_runtime_conformance(
    native_evidence: Sequence[Mapping[str, object]],
    installation_report: Mapping[str, object],
) -> dict[str, object]:
    """Evaluate the first real Run. Cold-start is valid; empirical history is optional."""

    event_types = [str(row.get("event_type")) for row in native_evidence]
    required = {
        "prefill_reload_provider": "PREFILL_RELOAD_PROVIDER_QUERIED",
        "ttl_decision": "TTL_DECISION_OBSERVED",
        "scheduler_order": "PHASE5_PROGRAM_AWARE_SCHEDULER_ORDER",
        "native_admission": "PHASE5_PROGRAM_AWARE_ADMISSION_OBSERVED",
        "selection_plan": "NATIVE_ENTRY_RELEASE_SELECTION_PLAN",
        "physical_outcome": "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME",
        "pressure_binding": "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY",
    }
    checks = {name: event in event_types for name, event in required.items()}
    checks.update(
        {
            "runtime_coordinator_installed": installation_report.get("foundation_mode")
            == "FULL_SYSTEM_DIAGNOSTIC_V1",
            "same_engine_core": installation_report.get("same_engine_core") is True,
            "native_objects_remain_in_engine_core": installation_report.get(
                "native_objects_cross_process"
            )
            is False,
            "native_utility_rpc_transport": installation_report.get("control_transport")
            == "ASYNCMPLCLIENT_UTILITY_RPC",
            "program_aware_scheduler_installed": installation_report.get("program_aware_scheduler")
            == "CONTROLLED_CONTINUUM_POLICY",
        }
    )
    indexes = [row.get("event_index") for row in native_evidence]
    checks["continuous_unique_event_index"] = (
        bool(indexes)
        and all(isinstance(value, int) and not isinstance(value, bool) for value in indexes)
        and indexes == list(range(int(indexes[0]), int(indexes[0]) + len(indexes)))
    )
    cold = any(
        row.get("event_type") == "TTL_DECISION_OBSERVED"
        and isinstance(row.get("payload"), Mapping)
        and str(row["payload"].get("history_mode", "")).lower() == "cold_start"
        for row in native_evidence
    )
    empirical = any(
        row.get("event_type") == "TTL_DECISION_OBSERVED"
        and isinstance(row.get("payload"), Mapping)
        and str(row["payload"].get("history_mode", "")).lower() in {"global", "tool_specific"}
        for row in native_evidence
    )
    status = "PASS_NATIVE_RUNTIME_CONFORMANCE" if all(checks.values()) else "FAIL_CLOSED"
    return {
        "schema_version": "phase5.a0_native_runtime_conformance_gate.v1",
        "status": status,
        "checks": checks,
        "ttl_validation": {
            "DYNAMIC_TTL_CALL_PATH": "PASS" if checks["ttl_decision"] else "FAIL",
            "COLD_START_FALLBACK": "PASS" if cold else "NOT_OBSERVED",
            "EMPIRICAL_HISTORY_BRANCH": "PASS" if empirical else "NOT_PROVEN",
        },
        "automatic_retry_allowed": False,
    }


__all__ = [
    "AUTHORIZATION_SCHEMA",
    "DIAGNOSTIC_MATRIX",
    "MANIFEST_SCHEMA",
    "PLAN_SCHEMA",
    "Phase5A0DiagnosticExecutionError",
    "build_diagnostic_manifest",
    "build_diagnostic_plan",
    "claim_diagnostic_run_once",
    "evaluate_native_runtime_conformance",
    "materialize_diagnostic_run_contract",
]
