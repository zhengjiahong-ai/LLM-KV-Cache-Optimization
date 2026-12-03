#!/usr/bin/env python3
"""Read-only, GPU-free preflight for every frozen Phase 5 Formal Run."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from kvopt.workload.phase5_formal_campaign import validate_formal_execution_order
from kvopt.workload.phase5_formal_run_contract import (
    FormalRunContractError,
    materialize_formal_run_contract,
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
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    repository = arguments.repository.resolve()
    manifest_path = arguments.execution_manifest.resolve()
    plan_path = arguments.campaign_plan.resolve()
    authorization_path = arguments.authorization.resolve()
    input_index_path = arguments.input_index.resolve()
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
    manifest = _load(manifest_path)
    authorization = _load(authorization_path)
    rows = validate_formal_execution_order(_load(plan_path))
    failures: list[dict[str, str]] = []
    validated = 0
    for row in rows:
        run_id = str(row["run_id"])
        try:
            materialize_formal_run_contract(
                execution_manifest_path=manifest_path,
                campaign_plan_path=plan_path,
                authorization_path=authorization_path,
                input_index_path=input_index_path,
                run_id=run_id,
            )
            validated += 1
        except FormalRunContractError as error:
            failures.append({"run_id": run_id, "error": repr(error)})
    binding_ok = (
        not dirty
        and head == manifest.get("git_sha") == authorization.get("git_sha")
        and authorization.get("execution_manifest_sha256") == _sha(manifest_path)
        and authorization.get("formal_execution_authorized") is True
    )
    status = "PASS_READY_FOR_192_FORMAL_RUNS" if binding_ok and not failures else "FAIL_CLOSED"
    result = {
        "schema_version": "phase5.formal_first_campaign_preflight.v1",
        "status": status,
        "gpu_initialized": False,
        "authorization_consumed": False,
        "git_sha": head,
        "execution_manifest_sha256": _sha(manifest_path),
        "input_index_sha256": _sha(input_index_path),
        "run_count": len(rows),
        "validated_run_contract_count": validated,
        "failures": failures,
    }
    arguments.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    arguments.output.resolve().write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if status.startswith("PASS") else 2


if __name__ == "__main__":
    raise SystemExit(main())
