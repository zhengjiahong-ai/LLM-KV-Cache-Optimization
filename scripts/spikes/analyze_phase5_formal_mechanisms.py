#!/usr/bin/env python3
"""Extract checkpointed M0--M5 evidence from accepted Formal archives."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_mechanism_analysis import analyze_formal_mechanisms


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--nec-checkpoint", type=Path, required=True)
    parser.add_argument("--formal-analysis", type=Path, required=True)
    parser.add_argument("--checkpoint-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.output.exists():
        raise FileExistsError(arguments.output)
    result = analyze_formal_mechanisms(
        catalog_path=arguments.catalog,
        nec_checkpoint_path=arguments.nec_checkpoint,
        formal_analysis_path=arguments.formal_analysis,
        checkpoint_root=arguments.checkpoint_root,
    )
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "run_count": result["run_count"],
                "checkpoint_resumed_count": result["checkpoint_resumed_count"],
                "mechanism_analysis_sha256": result["mechanism_analysis_sha256"],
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
