#!/usr/bin/env python3
"""Validate and package the completed 192-Run Formal campaign."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_campaign_archive import (
    finalize_formal_campaign_archive,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-plan", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--run-archive-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    arguments = parser.parse_args()
    result = finalize_formal_campaign_archive(
        campaign_plan=arguments.campaign_plan.resolve(),
        ledger_path=arguments.ledger.resolve(),
        run_archive_root=arguments.run_archive_root.resolve(),
        output_root=arguments.output_root.resolve(),
        archive_path=arguments.archive.resolve(),
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
