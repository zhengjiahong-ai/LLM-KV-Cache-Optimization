#!/usr/bin/env python3
"""Extract all safely recoverable multidimensional Formal metrics."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_multidimensional_analysis import (
    analyze_formal_multidimensional,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--nec-checkpoint", type=Path, required=True)
    parser.add_argument("--checkpoint-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    arguments = parser.parse_args()
    result = analyze_formal_multidimensional(
        catalog_path=arguments.catalog,
        nec_checkpoint_path=arguments.nec_checkpoint,
        checkpoint_root=arguments.checkpoint_root,
        output_root=arguments.output_root,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
