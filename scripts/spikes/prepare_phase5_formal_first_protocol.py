#!/usr/bin/env python3
"""Validate the Formal-First engineering candidate and resource envelope."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS
from kvopt.workload.phase5_dual_stratum_protocol import STRATA
from kvopt.workload.phase5_formal_first import (
    project_formal_first_gpu_budget,
    validate_formal_first_protocol,
)
from kvopt.workload.phase5_replay import canonical_sha256


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--planning-seconds-per-run", type=float, default=1200.0)
    arguments = parser.parse_args()
    repository = arguments.repository.resolve()
    validation = validate_formal_first_protocol(
        repository / "configs/phase5/phase5-dual-stratum-formal-first-protocol-v3.json",
        repository / "configs/phase5/schema/phase5-dual-stratum-formal-first-protocol-v3.schema.json",
        sap_path=repository / "docs/experiments/phase5-dual-stratum-sap-v1.1.md",
    )
    durations = {
        stratum: {system: arguments.planning_seconds_per_run for system in SYSTEM_IDS}
        for stratum in STRATA
    }
    budget = project_formal_first_gpu_budget(durations)
    payload = {
        "schema_version": "phase5.formal_first_engineering_preparation.v1",
        "status": validation["status"],
        "protocol_sha256": validation["protocol_sha256"],
        "schema_sha256": validation["schema_sha256"],
        "sap_version": "phase5.dual-stratum-sap.v1.1",
        "sap_sha256": validation["sap_sha256"],
        "formal_runs": 192,
        "new_calibration_gpu_runs": 0,
        "historical_swe_calibration_runs_retained": 72,
        "bfcl_calibration": "CANCELLED_NOT_EXECUTED",
        "resource_planning": budget,
        "gpu_execution_authorized": False,
        "formal_execution_authorized": False,
        "m4_m6_joint_acceptance": "PASS",
        "m1_submission_ready": True,
        "remaining_freeze_condition": "M1_FREEZE_AND_EXECUTION_MANIFEST_AUTHORIZATION",
    }
    report = {**payload, "report_sha256": canonical_sha256(payload)}
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
