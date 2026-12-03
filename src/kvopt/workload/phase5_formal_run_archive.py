"""Per-Run evidence archive for the authorized Formal-First campaign."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_archive import create_phase5_evidence_archive
from .phase5_calibration_archive import validate_calibration_native_evidence


class FormalRunArchiveError(RuntimeError):
    """A Formal Run cannot be archived as complete evidence."""


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def finalize_formal_run_archive(
    *,
    output_root: Path,
    archive_path: Path,
    run_contract: Mapping[str, object],
    consumption_record: Mapping[str, object],
    preflight: Mapping[str, object],
    controller_result: Mapping[str, object] | None,
    native_evidence: Sequence[Mapping[str, object]],
    engine_cleanup: Mapping[str, object],
    failure: BaseException | None = None,
) -> dict[str, object]:
    """Persist PASS or FAIL_CLOSED evidence without fabricating missing data."""

    if output_root.exists() or archive_path.exists():
        raise FileExistsError("Formal output or archive already exists")
    output_root.mkdir(parents=True)
    status = "PASS" if failure is None else "FAIL_CLOSED"
    evidence_validation = validate_calibration_native_evidence(
        run_contract=run_contract, native_evidence=native_evidence
    )
    if failure is None and (
        controller_result is None or controller_result.get("status") != "PASS"
    ):
        raise FormalRunArchiveError("PASS Formal archive lacks a PASS controller")
    if failure is None and evidence_validation["status"] != "PASS":
        raise FormalRunArchiveError("PASS Formal archive lacks complete Native evidence")
    files = {
        "run-contract.json": dict(run_contract),
        "authorization-consumption.json": dict(consumption_record),
        "preflight.json": dict(preflight),
        "controller-result.json": controller_result,
        "native-evidence.json": [dict(row) for row in native_evidence],
        "evidence-validation.json": evidence_validation,
        "engine-cleanup.json": dict(engine_cleanup),
        "run.json": {
            "schema_version": "phase5.formal_first_native_run.v1",
            "run_id": run_contract.get("run_id"),
            "system_id": run_contract.get("system_id"),
            "stratum": run_contract.get("stratum"),
            "group_id": run_contract.get("group_id"),
            "repeat_index": run_contract.get("repeat_index"),
            "status": status,
            "failure_reason": None if failure is None else repr(failure),
            "automatic_retry_allowed": False,
            "formal_execution_authorized": True,
        },
    }
    for name, value in files.items():
        _write(output_root / name, value)
    archive = create_phase5_evidence_archive(
        source_root=output_root,
        archive_path=archive_path,
        required_relative_paths=tuple(files),
    )
    return {**archive, "run_status": status, "run_id": run_contract.get("run_id")}
