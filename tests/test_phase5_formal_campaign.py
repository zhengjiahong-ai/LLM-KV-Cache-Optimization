from __future__ import annotations

import hashlib
import json

import pytest

from kvopt.workload.phase5_formal_campaign import (
    FormalCampaignError,
    prepare_formal_runtime_workdir,
    validate_completed_formal_prefix,
    validate_formal_execution_order,
)


def _plan() -> dict[str, object]:
    rows = []
    for index in range(192):
        rows.append(
            {
                "run_id": f"run-{index}",
                "stratum": "SWE_BENCH" if index < 96 else "BFCL_DERIVED_CONTROLLED_TIMING",
            }
        )
    return {"runs": rows}


def test_formal_campaign_accepts_exact_96_plus_96() -> None:
    assert len(validate_formal_execution_order(_plan())) == 192


def test_formal_campaign_rejects_duplicate_or_wrong_stratum_count() -> None:
    duplicate = _plan()
    duplicate["runs"][1]["run_id"] = "run-0"  # type: ignore[index]
    with pytest.raises(FormalCampaignError, match="duplicated"):
        validate_formal_execution_order(duplicate)
    wrong = _plan()
    wrong["runs"][95]["stratum"] = "BFCL_DERIVED_CONTROLLED_TIMING"  # type: ignore[index]
    with pytest.raises(FormalCampaignError, match=r"96\+96"):
        validate_formal_execution_order(wrong)


def test_formal_runtime_workdir_isolates_relative_official_outputs(
    tmp_path,
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    output_root = tmp_path / "artifacts" / "formal-campaign"
    workdir = prepare_formal_runtime_workdir(
        output_root=output_root,
        run_id="phase5-formal-swe-G05-r1-continuum_official",
    )

    relative_output = workdir / "continuum_exp" / "scheduler_timestamps"
    relative_output.parent.mkdir()
    relative_output.write_text("official runtime output\n", encoding="utf-8")

    assert relative_output.is_file()
    assert not (repository / "continuum_exp").exists()
    with pytest.raises(FormalCampaignError, match="workdir already exists"):
        prepare_formal_runtime_workdir(
            output_root=output_root,
            run_id="phase5-formal-swe-G05-r1-continuum_official",
        )


def test_formal_resume_accepts_only_validated_contiguous_prefix(
    tmp_path, monkeypatch
) -> None:
    rows = validate_formal_execution_order(_plan())
    archives = []
    for index in range(2):
        archive = tmp_path / f"run-{index}.tar.gz"
        archive.write_bytes(f"archive-{index}".encode())
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        archives.append(
            {
                "run_id": f"run-{index}",
                "archive_path": str(archive),
                "archive_sha256": digest,
                "internal_manifest_sha256": f"manifest-{index}",
            }
        )
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"completed": archives}), encoding="utf-8")
    monkeypatch.setattr(
        "kvopt.workload.phase5_formal_campaign.validate_phase5_evidence_archive",
        lambda path: {
            "status": "PASS",
            "archive_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "internal_manifest_sha256": f"manifest-{path.stem.split('.')[0].split('-')[-1]}",
        },
    )

    assert len(
        validate_completed_formal_prefix(rows=rows, completed_ledger_path=ledger)
    ) == 2
    archives.reverse()
    ledger.write_text(json.dumps({"completed": archives}), encoding="utf-8")
    with pytest.raises(FormalCampaignError, match="contiguous prefix"):
        validate_completed_formal_prefix(rows=rows, completed_ledger_path=ledger)
