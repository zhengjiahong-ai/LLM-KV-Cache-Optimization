#!/usr/bin/env python3
"""Run the authorized 192-Run Formal-First Campaign serially."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_campaign import run_formal_campaign


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in (
        "repository",
        "execution-manifest",
        "campaign-plan",
        "authorization",
        "input-index",
        "state-root",
        "output-root",
        "ledger",
        "project-python",
        "official-python",
    ):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--completed-ledger", type=Path)
    args = parser.parse_args()
    result = run_formal_campaign(
        repository=args.repository,
        execution_manifest=args.execution_manifest,
        campaign_plan=args.campaign_plan,
        authorization=args.authorization,
        input_index=args.input_index,
        state_root=args.state_root,
        output_root=args.output_root,
        ledger_path=args.ledger,
        project_python=args.project_python,
        official_python=args.official_python,
        completed_ledger=args.completed_ledger,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
