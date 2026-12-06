#!/usr/bin/env python3
"""Run the SAP v1.1 read-only analysis over 192 accepted Formal archives."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_first_analysis import analyze_formal_first_catalog


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--bootstrap-resamples", type=int, default=10_000)
    parser.add_argument("--bootstrap-seed", type=int, default=20_261_201)
    arguments = parser.parse_args()
    if arguments.output.exists():
        raise FileExistsError(arguments.output)
    result = analyze_formal_first_catalog(
        catalog_path=arguments.catalog,
        bootstrap_resamples=arguments.bootstrap_resamples,
        bootstrap_seed=arguments.bootstrap_seed,
        checkpoint_path=arguments.checkpoint,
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
                "stratum_counts": result["stratum_counts"],
                "system_counts": result["system_counts"],
                "offline_analysis_sha256": result["offline_analysis_sha256"],
                "checkpoint": str(arguments.checkpoint.resolve()),
                "output": str(arguments.output.resolve()),
                "gpu_execution_performed": False,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
