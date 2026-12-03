"""Build the unified, non-executable Phase 5 Formal-First Freeze Package."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS

from .phase5_formal_first import (
    FORMAL_FIRST_SAP_SHA256,
    FORMAL_FIRST_SAP_VERSION,
    FORMAL_GROUPS,
    materialize_formal_first_campaign_plan,
    validate_formal_first_protocol,
)
from .phase5_replay import canonical_sha256
from .phase5_system_runtime import SYSTEM_RUNTIME_CONTRACTS

_GIT_SHA = re.compile(r"^[0-9a-f]{40}$")


class FormalFirstFreezeError(ValueError):
    """Raised when immutable Formal inputs cannot be frozen exactly."""


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FormalFirstFreezeError(f"{path} must contain an object")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, value: object) -> str:
    payload = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def _binding(repository: Path, relative_path: str) -> dict[str, str]:
    path = repository / relative_path
    if not path.is_file():
        raise FormalFirstFreezeError(f"missing frozen input: {relative_path}")
    return {"path": relative_path, "sha256": _sha(path)}


def _formal_assets(repository: Path) -> tuple[dict[str, str], dict[str, str], list[dict[str, str]]]:
    swe_membership_path = "docs/experiments/phase5-swe-cohort-data/swe-formal-candidate-child-manifest.json"
    swe_arrival_path = "docs/experiments/phase5-swe-cohort-data/swe-frozen-poisson-arrival-manifest.json"
    bfcl_membership_path = "docs/experiments/phase5-bfcl-derived-supplement-data/bfcl-derived-evaluation-child-manifest.json"
    bfcl_seal_path = "docs/experiments/phase5-bfcl-derived-supplement-data/bfcl-derived-supplement-seal.json"
    swe_membership = _load(repository / swe_membership_path)
    swe_arrivals = _load(repository / swe_arrival_path)
    bfcl_membership = _load(repository / bfcl_membership_path)
    bfcl_seal = _load(repository / bfcl_seal_path)

    swe_groups = {
        str(row["group_id"]): row
        for row in swe_membership.get("groups", [])
        if isinstance(row, Mapping)
    }
    swe_schedules = {
        str(row["group_id"]): row
        for row in swe_arrivals.get("groups", [])
        if isinstance(row, Mapping)
    }
    bfcl_groups = {
        str(row["group_id"]): row
        for row in bfcl_membership.get("groups", [])
        if isinstance(row, Mapping)
    }
    if set(swe_groups) != set(FORMAL_GROUPS["SWE_BENCH"]):
        raise FormalFirstFreezeError("SWE Formal membership differs from the frozen eight Groups")
    if not set(FORMAL_GROUPS["SWE_BENCH"]) <= set(swe_schedules):
        raise FormalFirstFreezeError("SWE Formal arrival schedules are incomplete")
    if set(bfcl_groups) != set(FORMAL_GROUPS["BFCL_DERIVED_CONTROLLED_TIMING"]):
        raise FormalFirstFreezeError("BFCL Evaluation membership differs from the frozen eight Groups")
    if bfcl_seal.get("evaluation_partition_content_sha256") != bfcl_membership.get(
        "partition_content_sha256"
    ):
        raise FormalFirstFreezeError("BFCL Evaluation partition differs from its seal")

    workload: dict[str, str] = {}
    arrivals: dict[str, str] = {}
    for group_id in FORMAL_GROUPS["SWE_BENCH"]:
        row = swe_groups[group_id]
        schedule = swe_schedules[group_id]
        workload[group_id] = str(row["group_content_sha256"])
        arrivals[group_id] = str(schedule["schedule_sha256"])
        if len(row.get("members", [])) != 4 or len(schedule.get("starts", [])) != 4:
            raise FormalFirstFreezeError("SWE Group is not a four-Program paired unit")
        if [member["program_id"] for member in row["members"]] != [
            start["program_id"] for start in schedule["starts"]
        ]:
            raise FormalFirstFreezeError("SWE membership and arrival order differ")
    for group_id in FORMAL_GROUPS["BFCL_DERIVED_CONTROLLED_TIMING"]:
        row = bfcl_groups[group_id]
        programs = row.get("programs", [])
        if len(programs) != 4:
            raise FormalFirstFreezeError("BFCL Group is not a four-Program paired unit")
        workload[group_id] = str(row["child_group_content_sha256"])
        arrival_payload = {
            "group_id": group_id,
            "timing_semantics": "DETERMINISTIC_CONSTANT_1S_V1",
            "programs": [
                {
                    "program_identity": program["program_identity"],
                    "primary_schedule_sha256": program["primary_session"][
                        "synthetic_tool_gap_schedule_sha256"
                    ],
                        "paired_schedule_sha256": (
                            None
                            if program.get("paired_mode_alternative") is None
                            else program["paired_mode_alternative"][
                                "synthetic_tool_gap_schedule_sha256"
                            ]
                        ),
                }
                for program in programs
            ],
        }
        arrivals[group_id] = canonical_sha256(arrival_payload)
    bindings = [
        _binding(repository, path)
        for path in (
            swe_membership_path,
            swe_arrival_path,
            "docs/experiments/phase5-swe-cohort-data/sha256-manifest.json",
            bfcl_membership_path,
            bfcl_seal_path,
            "docs/experiments/phase5-bfcl-derived-supplement-data/bfcl-derived-child-paired-mode-ledger.json",
            "docs/experiments/phase5-bfcl-derived-supplement-data/sha256-manifest.json",
        )
    ]
    return workload, arrivals, bindings


def build_formal_first_freeze_payloads(*, repository: Path, git_sha: str) -> dict[str, Any]:
    """Build mutually consistent Formal-First payloads without writing files."""

    if _GIT_SHA.fullmatch(git_sha) is None:
        raise FormalFirstFreezeError("git_sha must be a full lowercase Git SHA")
    repository = repository.resolve()
    protocol_path = repository / "configs/phase5/phase5-dual-stratum-formal-first-protocol-v3.json"
    schema_path = repository / "configs/phase5/schema/phase5-dual-stratum-formal-first-protocol-v3.schema.json"
    sap_path = repository / "docs/experiments/phase5-dual-stratum-sap-v1.1.md"
    validation = validate_formal_first_protocol(
        protocol_path, schema_path, sap_path=sap_path
    )
    if validation["protocol"]["status"] != "M1_FROZEN":
        raise FormalFirstFreezeError("Formal-First Protocol is not M1_FROZEN")
    workload, arrivals, asset_bindings = _formal_assets(repository)
    plan = materialize_formal_first_campaign_plan(
        protocol=validation["protocol"],
        workload_seal_sha256_by_group=workload,
        arrival_sha256_by_group=arrivals,
        protocol_sha256=validation["protocol_sha256"],
    )
    counts = {
        stratum: sum(row["stratum"] == stratum for row in plan["runs"])
        for stratum in FORMAL_GROUPS
    }
    if counts != {"SWE_BENCH": 96, "BFCL_DERIVED_CONTROLLED_TIMING": 96}:
        raise FormalFirstFreezeError("Formal plan is not the exact 96+96 matrix")
    runtime_contract = {
        system: dict(SYSTEM_RUNTIME_CONTRACTS[system]) for system in SYSTEM_IDS
    }
    runtime_configuration = {
        "schema_version": "phase5.formal_first_runtime_configuration.v1",
        "native_execution_architecture": "ENGINE_CORE_PLUGIN_UTILITY_RPC_V1",
        "fresh_process_per_run": True,
        "fresh_engine_core_per_run": True,
        "cross_run_cache_reuse": False,
        "preheat_allowed": False,
        "automatic_retry_allowed": False,
        "systems": runtime_contract,
    }
    code_bindings = [
        _binding(repository, path)
        for path in (
            "src/kvopt/workload/phase5_formal_first.py",
            "src/kvopt/workload/phase5_formal_first_freeze.py",
            "src/kvopt/workload/phase5_formal_manifests.py",
            "src/kvopt/workload/phase5_formal_archive.py",
            "src/kvopt/workload/phase5_formal_orchestrator.py",
            "src/kvopt/workload/phase5_formal_run_contract.py",
            "src/kvopt/workload/phase5_formal_run_archive.py",
            "src/kvopt/workload/phase5_formal_campaign.py",
            "src/kvopt/workload/phase5_formal_campaign_archive.py",
            "src/kvopt/workload/phase5_formal_inputs.py",
            "src/kvopt/workload/phase5_system_runtime.py",
            "src/kvopt/workload/phase5_calibration_runner.py",
            "src/kvopt/workload/phase5e_engine_core_plugin.py",
            "scripts/spikes/prepare_phase5_formal_first_freeze.py",
            "scripts/spikes/preflight_phase5_formal_campaign.py",
            "scripts/spikes/materialize_phase5_formal_inputs.py",
            "scripts/spikes/finalize_phase5_formal_campaign.py",
            "scripts/spikes/run_phase5_formal.py",
            "scripts/spikes/run_phase5_formal_campaign.py",
            "pyproject.toml",
        )
    ]
    return {
        "protocol": validation["protocol"],
        "protocol_sha256": validation["protocol_sha256"],
        "schema_sha256": validation["schema_sha256"],
        "plan": plan,
        "runtime_configuration": runtime_configuration,
        "asset_bindings": asset_bindings,
        "code_bindings": code_bindings,
        "git_sha": git_sha,
    }


def materialize_formal_first_freeze(
    *, repository: Path, git_sha: str, output_root: Path
) -> dict[str, object]:
    """Write the unified Freeze directory; never authorize execution."""

    output_root = output_root.resolve()
    if output_root.exists():
        raise FileExistsError(output_root)
    output_root.mkdir(parents=True)
    payloads = build_formal_first_freeze_payloads(repository=repository, git_sha=git_sha)
    input_hashes = {
        "protocol.json": _write(output_root / "protocol.json", payloads["protocol"]),
        "campaign-plan.json": _write(output_root / "campaign-plan.json", payloads["plan"]),
        "runtime-configuration.json": _write(
            output_root / "runtime-configuration.json", payloads["runtime_configuration"]
        ),
    }
    manifest = {
        "schema_version": "phase5.formal_first_execution_manifest.v1",
        "status": "M1_FROZEN_EXECUTION_NOT_AUTHORIZED",
        "git_sha": git_sha,
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "protocol_sha256": payloads["protocol_sha256"],
        "protocol_schema_sha256": payloads["schema_sha256"],
        "campaign_plan_sha256": payloads["plan"]["plan_sha256"],
        "run_count": 192,
        "run_counts_by_stratum": {
            "SWE_BENCH": 96,
            "BFCL_DERIVED_CONTROLLED_TIMING": 96,
        },
        "historical_swe_calibration_runs": 72,
        "historical_swe_calibration_execution_dependency": False,
        "bfcl_calibration_status": "CANCELLED_NOT_EXECUTED",
        "input_file_sha256": input_hashes,
        "asset_bindings": payloads["asset_bindings"],
        "code_bindings": payloads["code_bindings"],
        "single_serial_gpu_campaign": True,
        "automatic_retry_allowed": False,
        "execution_authorized": False,
        "gpu_execution_performed": False,
    }
    manifest_sha = _write(output_root / "execution-manifest.json", manifest)
    request = {
        "schema_version": "phase5.formal_first_freeze_confirmation.v1",
        "status": "READY_FOR_M1_EXECUTION_AUTHORIZATION",
        "git_sha": git_sha,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "execution_manifest_sha256": manifest_sha,
        "campaign_plan_sha256": payloads["plan"]["plan_sha256"],
        "requested_action": "M1_BIND_GPU_AUTHORIZATION_TO_FROZEN_EXECUTION_MANIFEST",
        "execution_authorized": False,
    }
    request_sha = _write(output_root / "confirmation-request.json", request)
    hashes = {
        **input_hashes,
        "execution-manifest.json": manifest_sha,
        "confirmation-request.json": request_sha,
    }
    lines = "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))
    (output_root / "sha256-manifest.txt").write_text(lines, encoding="utf-8")
    return {
        "status": "READY_FOR_M1_EXECUTION_AUTHORIZATION",
        "git_sha": git_sha,
        "run_count": 192,
        "swe_run_count": 96,
        "bfcl_run_count": 96,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "execution_manifest_sha256": manifest_sha,
        "confirmation_request_sha256": request_sha,
        "sha256_manifest_sha256": _sha(output_root / "sha256-manifest.txt"),
        "execution_authorized": False,
    }
