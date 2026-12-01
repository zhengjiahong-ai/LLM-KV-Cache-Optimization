#!/usr/bin/env python3
"""Execute the remaining frozen SWE Calibration cells serially."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_calibration_campaign import run_serial_campaign


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--execution-manifest", type=Path, required=True)
    parser.add_argument(
        "--completed-archive", type=Path, action="append", default=[]
    )
    parser.add_argument("--resume-ledger", type=Path)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--project-python", type=Path, required=True)
    parser.add_argument("--official-python", type=Path, required=True)
    parser.add_argument("--ninja-bin-directory", type=Path, required=True)
    parser.add_argument("--path-map", required=True)
    arguments = parser.parse_args()
    result = run_serial_campaign(
        repository=arguments.repository,
        execution_manifest=arguments.execution_manifest,
        completed_archives=arguments.completed_archive,
        state_root=arguments.state_root,
        output_root=arguments.output_root,
        ledger_path=arguments.ledger,
        project_python=arguments.project_python,
        official_python=arguments.official_python,
        ninja_bin_directory=arguments.ninja_bin_directory,
        path_replacement=arguments.path_map,
        resume_ledger=arguments.resume_ledger,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
