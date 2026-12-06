"""Strict serial launcher for all 192 frozen Formal-First Runs."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive


class FormalCampaignError(RuntimeError):
    """The Formal campaign cannot continue without changing frozen state."""


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FormalCampaignError(f"{path} must contain an object")
    return value


def _write(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_formal_runtime_workdir(*, output_root: Path, run_id: str) -> Path:
    """Create an isolated cwd for relative files emitted by a Formal runtime."""

    runtime_root = output_root.resolve() / ".runtime-workdirs"
    workdir = runtime_root / run_id
    if workdir.exists():
        raise FormalCampaignError(f"Formal runtime workdir already exists: {run_id}")
    workdir.mkdir(parents=True)
    return workdir


def validate_formal_execution_order(plan: Mapping[str, object]) -> tuple[dict[str, object], ...]:
    rows = plan.get("runs")
    if not isinstance(rows, list) or len(rows) != 192:
        raise FormalCampaignError("Formal Campaign Plan must contain 192 Runs")
    normalized = tuple(dict(row) for row in rows if isinstance(row, Mapping))
    if len(normalized) != 192 or len({row.get("run_id") for row in normalized}) != 192:
        raise FormalCampaignError("Formal Run IDs are incomplete or duplicated")
    if sum(row.get("stratum") == "SWE_BENCH" for row in normalized) != 96 or sum(
        row.get("stratum") == "BFCL_DERIVED_CONTROLLED_TIMING" for row in normalized
    ) != 96:
        raise FormalCampaignError("Formal Campaign is not the frozen 96+96 matrix")
    return normalized


def validate_completed_formal_prefix(
    *, rows: tuple[dict[str, object], ...], completed_ledger_path: Path
) -> list[dict[str, object]]:
    """Validate and import one contiguous prefix of immutable PASS archives."""

    source = _load(completed_ledger_path.resolve())
    completed = source.get("completed")
    if not isinstance(completed, list) or not completed:
        raise FormalCampaignError("completed Formal ledger has no PASS prefix")
    if len(completed) >= len(rows) or any(not isinstance(row, Mapping) for row in completed):
        raise FormalCampaignError("completed Formal prefix length is invalid")
    expected_ids = [str(row["run_id"]) for row in rows[: len(completed)]]
    observed_ids = [str(row.get("run_id")) for row in completed]
    if observed_ids != expected_ids:
        raise FormalCampaignError("completed Formal archives are not a contiguous prefix")
    imported: list[dict[str, object]] = []
    for row in completed:
        archive = Path(str(row.get("archive_path", ""))).resolve()
        if not archive.is_file() or _sha(archive) != row.get("archive_sha256"):
            raise FormalCampaignError("completed Formal archive file identity differs")
        validation = validate_phase5_evidence_archive(archive)
        if (
            validation.get("status") != "PASS"
            or validation.get("archive_sha256") != row.get("archive_sha256")
            or validation.get("internal_manifest_sha256")
            != row.get("internal_manifest_sha256")
        ):
            raise FormalCampaignError("completed Formal archive validation differs")
        imported.append(dict(row))
    return imported


def run_formal_campaign(
    *,
    repository: Path,
    execution_manifest: Path,
    campaign_plan: Path,
    authorization: Path,
    input_index: Path,
    state_root: Path,
    output_root: Path,
    ledger_path: Path,
    project_python: Path,
    official_python: Path,
    completed_ledger: Path | None = None,
) -> dict[str, object]:
    """Execute the frozen order once and stop on the first non-zero Run."""

    repository = repository.resolve()
    manifest = _load(execution_manifest.resolve())
    plan = _load(campaign_plan.resolve())
    auth = _load(authorization.resolve())
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if head != manifest.get("git_sha") or head != auth.get("git_sha") or dirty:
        raise FormalCampaignError("Formal campaign HEAD/worktree preflight failed")
    if auth.get("formal_execution_authorized") is not True:
        raise FormalCampaignError("Formal Campaign lacks M1 authorization")
    rows = validate_formal_execution_order(plan)
    completed = (
        []
        if completed_ledger is None
        else validate_completed_formal_prefix(
            rows=rows,
            completed_ledger_path=completed_ledger,
        )
    )
    start_position = len(completed)
    ledger: dict[str, object] = {
        "schema_version": "phase5.formal_first_serial_campaign.v1",
        "status": "RUNNING",
        "git_sha": head,
        "completed": completed,
        "pending_run_ids": [row["run_id"] for row in rows[start_position:]],
        "failed": None,
        "automatic_retry_allowed": False,
        "completed_prefix_source": (
            None
            if completed_ledger is None
            else {
                "ledger_path": str(completed_ledger.resolve()),
                "ledger_sha256": _sha(completed_ledger.resolve()),
                "validated_archive_count": start_position,
            }
        ),
    }
    _write(ledger_path, ledger)
    runner = repository / "scripts/spikes/run_phase5_formal.py"
    for position, row in enumerate(
        rows[start_position:], start=start_position + 1
    ):
        run_id = str(row["run_id"])
        system_id = str(row["system_id"])
        python = official_python if system_id == "CONTINUUM_OFFICIAL" else project_python
        run_output = output_root / run_id
        archive = output_root / f"{run_id}.tar.gz"
        if run_output.exists() or archive.exists():
            raise FormalCampaignError(f"Formal output already exists: {run_id}")
        runtime_workdir = prepare_formal_runtime_workdir(
            output_root=output_root,
            run_id=run_id,
        )
        environment = os.environ.copy()
        environment.update(
            {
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
        print(f"[Phase5 Formal {position}/192] START {run_id} ({system_id})", flush=True)
        result = subprocess.run(
            [
                str(python),
                str(runner),
                "--repository",
                str(repository),
                "--execution-manifest",
                str(execution_manifest.resolve()),
                "--campaign-plan",
                str(campaign_plan.resolve()),
                "--authorization",
                str(authorization.resolve()),
                "--input-index",
                str(input_index.resolve()),
                "--run-id",
                run_id,
                "--state-root",
                str(state_root.resolve()),
                "--output-root",
                str(run_output.resolve()),
                "--archive",
                str(archive.resolve()),
            ],
            cwd=runtime_workdir,
            env=environment,
            check=False,
        )
        if result.returncode != 0:
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {"run_id": run_id, "exit_code": result.returncode}
            _write(ledger_path, ledger)
            raise FormalCampaignError(f"Formal Run failed closed: {run_id}")
        validation = validate_phase5_evidence_archive(archive)
        if validation.get("status") != "PASS":
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {
                "run_id": run_id,
                "exit_code": 0,
                "reason": "EVIDENCE_ARCHIVE_VALIDATION_FAILED",
            }
            _write(ledger_path, ledger)
            raise FormalCampaignError(f"Formal archive failed validation: {run_id}")
        completed = ledger["completed"]
        assert isinstance(completed, list)
        completed.append(
            {
                "run_id": run_id,
                "archive_path": str(archive.resolve()),
                "archive_sha256": validation["archive_sha256"],
                "internal_manifest_sha256": validation["internal_manifest_sha256"],
            }
        )
        ledger["pending_run_ids"] = [item["run_id"] for item in rows[position:]]
        _write(ledger_path, ledger)
        print(f"[Phase5 Formal {position}/192] PASS {run_id}", flush=True)
    ledger["status"] = "PASS"
    _write(ledger_path, ledger)
    return ledger
