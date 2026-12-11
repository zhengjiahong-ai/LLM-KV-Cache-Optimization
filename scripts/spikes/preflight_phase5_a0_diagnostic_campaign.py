#!/usr/bin/env python3
"""GPU-free preflight for the authorized eight-run A0 diagnostic."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

from kvopt.workload.phase5_a0_diagnostic_campaign import (
    validate_completed_gate_archive,
)
from kvopt.workload.phase5_a0_diagnostic_execution import (
    materialize_diagnostic_run_contract,
)


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"{path} must contain an object")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--execution-manifest", type=Path, required=True)
    parser.add_argument("--campaign-plan", type=Path, required=True)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--input-index", type=Path, required=True)
    parser.add_argument("--ninja-bin-directory", type=Path, required=True)
    parser.add_argument("--completed-gate-archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    repository = args.repository.resolve()
    manifest = _load(args.execution_manifest.resolve())
    plan = _load(args.campaign_plan.resolve())
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    failures: list[str] = []
    if dirty:
        failures.append("WORKTREE_NOT_CLEAN")
    if head != manifest.get("git_sha"):
        failures.append("HEAD_MISMATCH")
    ninja = args.ninja_bin_directory.resolve() / "ninja"
    if not ninja.is_file() or not os.access(ninja, os.X_OK):
        failures.append("NINJA_EXECUTABLE_NOT_AVAILABLE")
    contracts: list[dict[str, object]] = []
    for row in plan.get("runs", []):
        try:
            contracts.append(
                materialize_diagnostic_run_contract(
                    execution_manifest_path=args.execution_manifest.resolve(),
                    campaign_plan_path=args.campaign_plan.resolve(),
                    authorization_path=args.authorization.resolve(),
                    input_index_path=args.input_index.resolve(),
                    run_id=str(row["run_id"]),
                )
            )
        except Exception as error:  # noqa: BLE001
            failures.append(f"{row.get('run_id')}: {error!r}")
    completed_gate: dict[str, object] | None = None
    if args.completed_gate_archive is not None:
        try:
            first = plan["runs"][0]
            completed_gate, _ = validate_completed_gate_archive(
                archive=args.completed_gate_archive,
                first_plan_row=first,
                diagnostic_contract_sha256=manifest.get("diagnostic_contract_sha256"),
            )
        except Exception as error:  # noqa: BLE001
            failures.append(f"COMPLETED_NATIVE_GATE_ARCHIVE: {error!r}")
    result = {
        "schema_version": "phase5.a0_full_system_diagnostic_preflight.v1",
        "status": "PASS_READY_FOR_FIRST_NATIVE_GATE_RUN" if not failures else "FAIL_CLOSED",
        "git_sha": head,
        "execution_manifest_sha256": _sha(args.execution_manifest.resolve()),
        "campaign_plan_sha256": _sha(args.campaign_plan.resolve()),
        "authorization_sha256": _sha(args.authorization.resolve()),
        "input_index_sha256": _sha(args.input_index.resolve()),
        "validated_run_contract_count": len(contracts),
        "first_run_is_native_runtime_conformance_gate": True,
        "gpu_initialized": False,
        "authorization_consumed": False,
        "automatic_retry_allowed": False,
        "ninja_executable": str(ninja),
        "completed_native_gate": completed_gate,
        "failures": failures,
    }
    args.output.resolve().write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
