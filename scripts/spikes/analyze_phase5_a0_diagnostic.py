#!/usr/bin/env python3
"""Analyze the accepted eight-run A0 diagnostic without GPU execution."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_a0_diagnostic_analysis import (
    analyze_a0_diagnostic_catalog,
    render_a0_diagnostic_markdown,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = analyze_a0_diagnostic_catalog(args.catalog)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    args.report.write_text(render_a0_diagnostic_markdown(result), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": result["status"],
                "run_count": result["run_count"],
                "analysis_sha256": result["analysis_sha256"],
                "output": str(args.output.resolve()),
                "report": str(args.report.resolve()),
                "gpu_execution_performed": False,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
