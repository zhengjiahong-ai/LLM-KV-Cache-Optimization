#!/usr/bin/env python3
"""Materialize the 72 frozen Calibration archives and run the exact backend."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_calibration_analysis import analyze_calibration_catalog


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-resamples", type=int, default=10_000)
    parser.add_argument("--bootstrap-seed", type=int, default=20261201)
    arguments = parser.parse_args()
    if arguments.output.exists():
        raise FileExistsError(arguments.output)
    result = analyze_calibration_catalog(
        catalog_path=arguments.catalog,
        bootstrap_resamples=arguments.bootstrap_resamples,
        bootstrap_seed=arguments.bootstrap_seed,
    )
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "archive_count": result["archive_count"],
                "archived_evidence_validation_count": result["archived_evidence_validation_count"],
                "recomputed_legacy_evidence_validation_count": result[
                    "recomputed_legacy_evidence_validation_count"
                ],
                "analysis_sha256": result["analysis"]["analysis_sha256"],
                "archive_analysis_sha256": result["archive_analysis_sha256"],
                "selected_groups_per_stratum": result["analysis"]["sample_size"][
                    "selected_groups_per_stratum"
                ],
                "formal_execution_authorized": False,
                "output": str(arguments.output.resolve()),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
