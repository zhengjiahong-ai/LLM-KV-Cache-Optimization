#!/usr/bin/env python3
"""Materialize the private 16-Group Phase 5 Formal Input Index."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from kvopt.workload.phase5_formal_inputs import materialize_formal_input_index


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"{path} must contain an object")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--swe-inventory", type=Path, required=True)
    parser.add_argument("--swe-evidence-root", type=Path, action="append", required=True)
    parser.add_argument("--swe-token-root", type=Path, required=True)
    parser.add_argument("--bfcl-evidence-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    repository = arguments.repository.resolve()
    output = arguments.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    result = materialize_formal_input_index(
        swe_child=_load(
            repository
            / "docs/experiments/phase5-swe-cohort-data/swe-formal-candidate-child-manifest.json"
        ),
        swe_arrivals=_load(
            repository
            / "docs/experiments/phase5-swe-cohort-data/swe-frozen-poisson-arrival-manifest.json"
        ),
        swe_inventory=_load(arguments.swe_inventory.resolve()),
        swe_evidence_roots=[path.resolve() for path in arguments.swe_evidence_root],
        swe_token_root=arguments.swe_token_root.resolve(),
        bfcl_child=_load(
            repository
            / "docs/experiments/phase5-bfcl-derived-supplement-data/"
            "bfcl-derived-evaluation-child-manifest.json"
        ),
        bfcl_evidence_root=arguments.bfcl_evidence_root.resolve(),
        bfcl_parent_seal=_load(
            repository
            / "docs/experiments/phase5-bfcl-derived-cohort-data/lineage/"
            "parent-bfcl-derived-workload-seal.json"
        ),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": result["status"],
                "group_count": result["group_count"],
                "input_index_sha256": result["input_index_sha256"],
                "output": str(output),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
