"""Fail-closed serial orchestration for the frozen SWE Calibration campaign."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tarfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive


class CalibrationCampaignError(RuntimeError):
    """The serial Calibration campaign cannot safely continue."""


def _load_object(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise CalibrationCampaignError(f"{path} must contain one JSON object")
    return value


def _archive_run(archive: Path) -> dict[str, object]:
    validation = validate_phase5_evidence_archive(archive)
    if validation.get("status") != "PASS":
        raise CalibrationCampaignError(f"completed archive is invalid: {archive}")
    with tarfile.open(archive, "r:gz") as bundle:
        members = [member for member in bundle.getmembers() if member.name == "run.json"]
        if len(members) != 1:
            raise CalibrationCampaignError(f"archive run identity is missing: {archive}")
        stream = bundle.extractfile(members[0])
        if stream is None:
            raise CalibrationCampaignError(f"archive run record is unreadable: {archive}")
        value = json.loads(stream.read())
    if not isinstance(value, dict) or value.get("status") != "PASS":
        raise CalibrationCampaignError(f"completed run is not PASS: {archive}")
    return {
        "run_id": value.get("run_id"),
        "system_id": value.get("system_id"),
        "archive_path": str(archive.resolve()),
        "archive_sha256": validation["archive_sha256"],
        "internal_manifest_sha256": validation["internal_manifest_sha256"],
    }


def build_remaining_plan(
    *, manifest: Mapping[str, object], completed_run_ids: frozenset[str]
) -> tuple[dict[str, object], ...]:
    rows = manifest.get("runs")
    if not isinstance(rows, list) or len(rows) != 72:
        raise CalibrationCampaignError("Calibration manifest must contain 72 runs")
    normalized = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise CalibrationCampaignError("Calibration run row is malformed")
        run_id = row.get("run_id")
        order = row.get("execution_order_index")
        if (
            not isinstance(run_id, str)
            or not run_id
            or isinstance(order, bool)
            or not isinstance(order, int)
        ):
            raise CalibrationCampaignError("Calibration run identity is malformed")
        normalized.append(dict(row))
    run_ids = [str(row["run_id"]) for row in normalized]
    if len(set(run_ids)) != 72:
        raise CalibrationCampaignError("Calibration run identities are not unique")
    cells: Counter[tuple[object, object]] = Counter()
    execution_orders: dict[tuple[object, object], list[int]] = {}
    for row in normalized:
        cell = (row.get("group_id"), row.get("repeat_index"))
        cells[cell] += 1
        execution_orders.setdefault(cell, []).append(
            int(row["execution_order_index"])
        )
    if (
        len(cells) != 12
        or set(cells.values()) != {6}
        or any(sorted(orders) != list(range(6)) for orders in execution_orders.values())
    ):
        raise CalibrationCampaignError(
            "Calibration manifest must contain 12 ordered six-system cells"
        )
    if not completed_run_ids <= set(run_ids):
        raise CalibrationCampaignError("completed run is outside the frozen manifest")
    return tuple(row for row in normalized if row["run_id"] not in completed_run_ids)


def _write_ledger(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _preserve_official_residue(*, repository: Path, residue_root: Path, run_id: str) -> None:
    source = repository / "continuum_exp"
    if not source.exists():
        return
    target = residue_root / run_id
    if target.exists():
        raise CalibrationCampaignError("Official runtime residue target already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))


def completed_archive_paths(
    *, explicit_archives: Sequence[Path], resume_ledger: Path | None
) -> tuple[Path, ...]:
    paths = list(explicit_archives)
    if resume_ledger is None:
        return tuple(paths)
    ledger = _load_object(resume_ledger.resolve())
    if (
        ledger.get("schema_version")
        != "phase5.swe_calibration_serial_campaign.v1"
        or ledger.get("status") != "FAIL_CLOSED"
        or ledger.get("automatic_retry_allowed") is not False
    ):
        raise CalibrationCampaignError("resume ledger is not an immutable failed campaign")
    rows = ledger.get("completed")
    if not isinstance(rows, list) or not rows:
        raise CalibrationCampaignError("resume ledger has no completed archives")
    for row in rows:
        if not isinstance(row, Mapping):
            raise CalibrationCampaignError("resume ledger completed row is malformed")
        archive_path = row.get("archive_path")
        if not isinstance(archive_path, str) or not archive_path:
            raise CalibrationCampaignError("resume ledger archive path is missing")
        paths.append(Path(archive_path))
    return tuple(paths)


def run_serial_campaign(
    *,
    repository: Path,
    execution_manifest: Path,
    completed_archives: Sequence[Path],
    state_root: Path,
    output_root: Path,
    ledger_path: Path,
    project_python: Path,
    official_python: Path,
    ninja_bin_directory: Path,
    path_replacement: str,
    resume_ledger: Path | None = None,
) -> dict[str, object]:
    repository = repository.resolve()
    manifest = _load_object(execution_manifest.resolve())
    current_head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if manifest.get("git_sha") != current_head:
        raise CalibrationCampaignError("campaign HEAD differs from the manifest")
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise CalibrationCampaignError("campaign requires a clean worktree")

    archive_paths = completed_archive_paths(
        explicit_archives=completed_archives, resume_ledger=resume_ledger
    )
    completed = [_archive_run(path.resolve()) for path in archive_paths]
    completed_ids = [row.get("run_id") for row in completed]
    if len(completed_ids) != len(set(completed_ids)):
        raise CalibrationCampaignError("completed archives contain duplicate runs")
    plan = build_remaining_plan(
        manifest=manifest,
        completed_run_ids=frozenset(str(value) for value in completed_ids),
    )
    manifest_run_ids = [str(row["run_id"]) for row in manifest["runs"]]  # type: ignore[index]
    if completed_ids != manifest_run_ids[: len(completed)]:
        raise CalibrationCampaignError(
            "completed archives are not the frozen manifest prefix"
        )
    if len(completed) < 6 or len(completed) >= 72 or len(completed) + len(plan) != 72:
        raise CalibrationCampaignError(
            "serial handoff requires a validated prefix of 6 through 71 runs"
        )

    ledger: dict[str, object] = {
        "schema_version": "phase5.swe_calibration_serial_campaign.v1",
        "status": "RUNNING",
        "git_sha": current_head,
        "execution_manifest_sha256": manifest.get("execution_manifest_sha256"),
        "completed": completed,
        "pending_run_ids": [row["run_id"] for row in plan],
        "failed": None,
        "automatic_retry_allowed": False,
        "resumed_from_ledger": (
            str(resume_ledger.resolve()) if resume_ledger is not None else None
        ),
    }
    _write_ledger(ledger_path, ledger)
    runner = repository / "scripts/spikes/run_phase5_calibration.py"
    residue_root = output_root / "official-runtime-residue"

    for position, row in enumerate(plan, start=1):
        run_id = str(row["run_id"])
        system_id = str(row.get("system_id"))
        python = official_python if system_id == "CONTINUUM_OFFICIAL" else project_python
        run_output = output_root / run_id
        archive = output_root / f"{run_id}.tar.gz"
        if run_output.exists() or archive.exists():
            raise CalibrationCampaignError(f"pending run output already exists: {run_id}")
        environment = os.environ.copy()
        environment.update(
            {
                "PATH": f"{ninja_bin_directory}:{environment.get('PATH', '')}",
                "VLLM_ENABLE_V1_MULTIPROCESSING": "0",
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "CUDA_VISIBLE_DEVICES": "0",
                "PYTHONUNBUFFERED": "1",
                "VLLM_PLUGINS": (
                    "kvopt_phase5_official_observer"
                    if system_id == "CONTINUUM_OFFICIAL"
                    else "kvopt_phase5_engine_core"
                ),
            }
        )
        print(
            f"[Phase5 Calibration {position}/66] START {run_id} ({system_id})",
            flush=True,
        )
        command = [
            str(python),
            str(runner),
            "--repository",
            str(repository),
            "--execution-manifest",
            str(execution_manifest.resolve()),
            "--run-id",
            run_id,
            "--state-root",
            str(state_root.resolve()),
            "--output-root",
            str(run_output.resolve()),
            "--archive",
            str(archive.resolve()),
            "--path-map",
            path_replacement,
        ]
        result = subprocess.run(command, cwd=repository, env=environment, check=False)
        _preserve_official_residue(
            repository=repository, residue_root=residue_root, run_id=run_id
        )
        if result.returncode != 0:
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {"run_id": run_id, "exit_code": result.returncode}
            ledger["pending_run_ids"] = [value["run_id"] for value in plan[position:]]
            _write_ledger(ledger_path, ledger)
            raise CalibrationCampaignError(f"Calibration run failed closed: {run_id}")
        try:
            completed_row = _archive_run(archive)
            if (
                completed_row["run_id"] != run_id
                or completed_row["system_id"] != system_id
            ):
                raise CalibrationCampaignError(
                    "completed archive identity differs from the plan"
                )
        except Exception as error:
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {
                "run_id": run_id,
                "exit_code": result.returncode,
                "failure_stage": "ARCHIVE_VALIDATION",
                "failure_reason": repr(error),
            }
            ledger["pending_run_ids"] = [
                value["run_id"] for value in plan[position:]
            ]
            _write_ledger(ledger_path, ledger)
            raise CalibrationCampaignError(
                f"Calibration archive failed closed: {run_id}"
            ) from error
        completed.append(completed_row)
        ledger["completed"] = completed
        ledger["pending_run_ids"] = [value["run_id"] for value in plan[position:]]
        _write_ledger(ledger_path, ledger)
        print(
            f"[Phase5 Calibration {position}/66] PASS {run_id} "
            f"archive={completed_row['archive_sha256']}",
            flush=True,
        )

    ledger["status"] = "PASS"
    ledger["pending_run_ids"] = []
    _write_ledger(ledger_path, ledger)
    return ledger
