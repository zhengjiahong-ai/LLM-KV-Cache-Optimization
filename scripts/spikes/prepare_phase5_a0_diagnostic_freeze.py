#!/usr/bin/env python3
"""Prepare the fixed eight-run A0 diagnostic freeze without authorizing GPU."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from kvopt.workload.phase5_a0_diagnostic_execution import (
    AUTHORIZATION_SCHEMA,
    build_diagnostic_manifest,
    build_diagnostic_plan,
)


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"{path} must contain an object")
    return value


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--formal-campaign-plan", type=Path, required=True)
    parser.add_argument("--input-index", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    repository = args.repository.resolve()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repository, check=True, capture_output=True, text=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repository, check=True, capture_output=True, text=True
    ).stdout.strip()
    if dirty:
        raise RuntimeError("diagnostic freeze requires a clean worktree")
    output = args.output_root.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.mkdir(parents=True)
    plan = build_diagnostic_plan(formal_plan=_load(args.formal_campaign_plan.resolve()))
    plan_path = output / "campaign-plan.json"
    _write(plan_path, plan)
    manifest = build_diagnostic_manifest(
        git_sha=head,
        plan=plan,
        input_index_sha256=_sha(args.input_index.resolve()),
    )
    manifest_path = output / "execution-manifest.json"
    _write(manifest_path, manifest)
    request = {
        "schema_version": "phase5.a0_full_system_diagnostic_authorization_request.v1",
        "status": "AWAITING_EXACT_M1_GPU_AUTHORIZATION",
        "git_sha": head,
        "execution_manifest_sha256": _sha(manifest_path),
        "campaign_plan_sha256": _sha(plan_path),
        "input_index_sha256": _sha(args.input_index.resolve()),
        "diagnostic_contract_sha256": manifest["diagnostic_contract_sha256"],
        "run_count": 8,
        "first_run_is_native_runtime_conformance_gate": True,
        "automatic_retry_allowed": False,
        "authorization_schema_required": AUTHORIZATION_SCHEMA,
        "gpu_execution_authorized": False,
    }
    _write(output / "authorization-request.json", request)
    _write(
        output / "sha256-manifest.json",
        {
            name: _sha(output / name)
            for name in (
                "campaign-plan.json",
                "execution-manifest.json",
                "authorization-request.json",
            )
        },
    )
    print(json.dumps(request, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
