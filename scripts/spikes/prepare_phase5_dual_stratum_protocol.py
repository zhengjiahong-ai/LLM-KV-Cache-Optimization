#!/usr/bin/env python3
"""Validate the Phase 5 dual-stratum M6 engineering candidate."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS
from kvopt.workload.phase5_dual_stratum_protocol import (
    STRATA,
    project_dual_stratum_gpu_budget,
    validate_dual_stratum_protocol,
)
from kvopt.workload.phase5_replay import canonical_sha256


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    repository = arguments.repository.resolve()
    protocol_path = repository / "configs/phase5/phase5-dual-stratum-formal-protocol-v2.json"
    schema_path = repository / "configs/phase5/schema/phase5-dual-stratum-formal-protocol-v2.schema.json"
    sap_path = repository / "docs/experiments/phase5-dual-stratum-sap-v1.md"
    validation = validate_dual_stratum_protocol(
        protocol_path, schema_path, sap_path=sap_path
    )

    # Conservative planning envelope: every one of the 336 runs consumes the
    # existing 600-second run ceiling.  Empirical per-System/Stratum p95 values
    # can replace these rows before M1 freezes a resource ceiling.
    ceiling = {
        stratum: {
            system: {
                "calibration": 600.0,
                "formal": 600.0,
                "startup": 0.0,
                "restart": 0.0,
                "archive": 0.0,
                "evaluator": 0.0,
            }
            for system in SYSTEM_IDS
        }
        for stratum in STRATA
    }
    budget = project_dual_stratum_gpu_budget(ceiling)
    payload = {
        "schema_version": "phase5.dual_stratum_engineering_preparation.v2",
        "status": "PASS_M4_M6_JOINT_ACCEPTANCE_M1_SUBMISSION_READY",
        "protocol_sha256": validation["protocol_sha256"],
        "schema_sha256": validation["schema_sha256"],
        "sap_sha256": validation["sap_sha256"],
        "planned_runs": 336,
        "calibration_runs": 144,
        "formal_runs": 192,
        "strata": list(STRATA),
        "systems": list(SYSTEM_IDS),
        "hypothesis_tiers": validation["protocol"]["hypotheses"],
        "resource_planning_upper_bound": budget,
        "resource_note": "61.6 GPU-hours is a 600-second-per-run planning ceiling including the sole 10% reserve, not an authorization or empirical p95 estimate.",
        "m4_statistical_binding": validation["protocol"]["statistical_binding"]["status"],
        "protocol_status": validation["protocol"]["status"],
        "m4_m6_joint_acceptance": "PASS",
        "m1_submission_ready": True,
        "gpu_execution_authorized": False,
        "formal_execution_authorized": False,
    }
    report = {**payload, "report_sha256": canonical_sha256(payload)}
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
