#!/usr/bin/env python3
"""Materialize the unified Phase 5 Formal-First Freeze Package."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_first_freeze import materialize_formal_first_freeze


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--git-sha", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    arguments = parser.parse_args()
    result = materialize_formal_first_freeze(
        repository=arguments.repository,
        git_sha=arguments.git_sha,
        output_root=arguments.output_root,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
