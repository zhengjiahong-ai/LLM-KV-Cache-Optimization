"""Final read-only catalog and validation package for 192 Formal archives."""

from __future__ import annotations

import hashlib
import json
import tarfile
import tempfile
from collections.abc import Mapping
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive


class FormalCampaignArchiveError(RuntimeError):
    """The final Formal campaign evidence set is incomplete or inconsistent."""


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FormalCampaignArchiveError(f"{path} must contain an object")
    return value


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def finalize_formal_campaign_archive(
    *,
    campaign_plan: Path,
    ledger_path: Path,
    run_archive_root: Path,
    output_root: Path,
    archive_path: Path,
) -> dict[str, object]:
    """Validate every frozen Run archive and package the immutable final catalog."""

    if output_root.exists() or archive_path.exists():
        raise FileExistsError("Formal campaign output already exists")
    plan = _load(campaign_plan)
    ledger = _load(ledger_path)
    rows = plan.get("runs")
    if not isinstance(rows, list) or len(rows) != 192:
        raise FormalCampaignArchiveError("Campaign Plan does not contain 192 Runs")
    expected = [str(row["run_id"]) for row in rows if isinstance(row, Mapping)]
    if len(expected) != 192 or len(set(expected)) != 192:
        raise FormalCampaignArchiveError("Campaign Plan Run IDs are invalid")
    catalog: list[dict[str, object]] = []
    failures: list[dict[str, object]] = []
    missing: list[str] = []
    for run_id in expected:
        path = run_archive_root / f"{run_id}.tar.gz"
        if not path.is_file():
            missing.append(run_id)
            continue
        validation = validate_phase5_evidence_archive(path)
        if validation.get("status") != "PASS":
            failures.append({"run_id": run_id, "reason": "ARCHIVE_VALIDATION_FAILED"})
            continue
        catalog.append(
            {
                "run_id": run_id,
                "archive_path": str(path.resolve()),
                "archive_sha256": validation["archive_sha256"],
                "internal_manifest_sha256": validation["internal_manifest_sha256"],
            }
        )
    status = (
        "PASS"
        if not failures
        and not missing
        and len(catalog) == 192
        and ledger.get("status") == "PASS"
        else "FAIL_CLOSED"
    )
    output_root.mkdir(parents=True)
    summary = {
        "schema_version": "phase5.formal_first_campaign_archive_validation.v1",
        "status": status,
        "expected_run_count": 192,
        "validated_archive_count": len(catalog),
        "failure_count": len(failures),
        "missing_count": len(missing),
        "automatic_retry_allowed": False,
    }
    _write(output_root / "campaign-ledger.json", ledger)
    _write(output_root / "formal-run-catalog.json", catalog)
    _write(output_root / "failures-and-missing.json", {"failures": failures, "missing": missing})
    _write(output_root / "archive-validation.json", summary)
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive_path.parent) as temporary:
        candidate = Path(temporary) / archive_path.name
        with tarfile.open(candidate, "w:gz") as archive:
            for path in sorted(output_root.iterdir()):
                archive.add(path, arcname=path.name)
        candidate.replace(archive_path)
    result = {
        **summary,
        "archive_path": str(archive_path.resolve()),
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
    }
    if status != "PASS":
        raise FormalCampaignArchiveError(json.dumps(result, sort_keys=True))
    return result
