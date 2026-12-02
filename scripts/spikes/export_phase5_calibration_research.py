#!/usr/bin/env python3
"""Create the M6 read-only handoff for Phase 5 Calibration research analysis."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_calibration_research_export import (
    export_calibration_research_dataset,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    arguments = parser.parse_args()
    result = export_calibration_research_dataset(
        catalog_path=arguments.catalog,
        analysis_path=arguments.analysis,
        output_root=arguments.output_root,
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "run_count": result["run_count"],
                "system_counts": result["system_counts"],
                "row_counts": result["row_counts"],
                "export_sha256": result["export_sha256"],
                "formal_execution_authorized": False,
                "gpu_execution_performed": False,
                "output_root": str(arguments.output_root.resolve()),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
