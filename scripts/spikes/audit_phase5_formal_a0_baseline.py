#!/usr/bin/env python3
"""Audit the actual A0 foundation used by the accepted Phase 5 Formal runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_a0_baseline_audit import write_formal_a0_baseline_audit


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    result = write_formal_a0_baseline_audit(
        catalog_path=arguments.catalog,
        output_path=arguments.output,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if str(result["status"]).startswith("PASS_") else 1


if __name__ == "__main__":
    raise SystemExit(main())
