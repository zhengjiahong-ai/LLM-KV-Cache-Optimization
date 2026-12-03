from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kvopt.workload.phase5_formal_first import FORMAL_FIRST_SAP_SHA256
from kvopt.workload.phase5_formal_first_freeze import (
    build_formal_first_freeze_payloads,
    materialize_formal_first_freeze,
)

ROOT = Path(__file__).resolve().parents[1]
GIT_SHA = "f" * 40


def test_freeze_payload_is_exact_96_plus_96_and_non_executable() -> None:
    payloads = build_formal_first_freeze_payloads(repository=ROOT, git_sha=GIT_SHA)
    plan = payloads["plan"]
    assert plan["run_count"] == 192
    assert plan["execution_authorized"] is False
    assert len({row["run_id"] for row in plan["runs"]}) == 192
    assert sum(row["stratum"] == "SWE_BENCH" for row in plan["runs"]) == 96
    assert sum(
        row["stratum"] == "BFCL_DERIVED_CONTROLLED_TIMING"
        for row in plan["runs"]
    ) == 96
    assert {row["workload_seal_sha256"] for row in plan["runs"]} != {""}
    assert {row["arrival_realization_sha256"] for row in plan["runs"]} != {""}


def test_materialized_freeze_hashes_validate_and_authority_stays_false(
    tmp_path: Path,
) -> None:
    output = tmp_path / "freeze"
    report = materialize_formal_first_freeze(
        repository=ROOT, git_sha=GIT_SHA, output_root=output
    )
    assert report["run_count"] == 192
    assert report["swe_run_count"] == report["bfcl_run_count"] == 96
    assert report["sap_sha256"] == FORMAL_FIRST_SAP_SHA256
    assert report["execution_authorized"] is False
    manifest = json.loads((output / "execution-manifest.json").read_text())
    assert manifest["execution_authorized"] is False
    assert manifest["gpu_execution_performed"] is False
    assert manifest["bfcl_calibration_status"] == "CANCELLED_NOT_EXECUTED"
    for line in (output / "sha256-manifest.txt").read_text().splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest


def test_freeze_rejects_invalid_git_identity(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="git_sha"):
        materialize_formal_first_freeze(
            repository=ROOT,
            git_sha="short",
            output_root=tmp_path / "freeze",
        )
