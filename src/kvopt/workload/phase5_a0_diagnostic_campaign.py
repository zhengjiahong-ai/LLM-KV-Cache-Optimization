"""Serial eight-run A0 diagnostic with the first Run as the native gate."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tarfile
from collections.abc import Mapping
from pathlib import Path

from .phase5_a0_diagnostic_execution import (
    DIAGNOSTIC_MATRIX,
    Phase5A0DiagnosticExecutionError,
    evaluate_native_runtime_conformance,
)
from .phase5_archive import validate_phase5_evidence_archive
from .phase5_formal_campaign import prepare_formal_runtime_workdir


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise Phase5A0DiagnosticExecutionError(f"{path} must contain an object")
    return value


def _write(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _archive_json(archive: Path, name: str) -> object:
    with tarfile.open(archive, "r:gz") as bundle:
        members = [member for member in bundle.getmembers() if member.name.endswith(name)]
        if len(members) != 1:
            raise Phase5A0DiagnosticExecutionError(
                f"gate archive does not contain exactly one {name}"
            )
        stream = bundle.extractfile(members[0])
        if stream is None:
            raise Phase5A0DiagnosticExecutionError(f"gate {name} is unreadable")
        return json.load(stream)


def _native_evidence(archive: Path) -> list[dict[str, object]]:
    value = _archive_json(archive, "native-evidence.json")
    if not isinstance(value, list) or any(not isinstance(row, Mapping) for row in value):
        raise Phase5A0DiagnosticExecutionError("gate Native evidence is malformed")
    return [dict(row) for row in value]


def _installation_report(archive: Path) -> dict[str, object]:
    value = _archive_json(archive, "preflight.json")
    if not isinstance(value, Mapping) or not isinstance(value.get("runtime_installation"), Mapping):
        raise Phase5A0DiagnosticExecutionError("gate preflight lacks runtime installation report")
    return dict(value["runtime_installation"])


def validate_completed_gate_archive(
    *,
    archive: Path,
    first_plan_row: Mapping[str, object],
    diagnostic_contract_sha256: object,
) -> tuple[dict[str, object], dict[str, object]]:
    """Validate and re-evaluate one immutable PASS first-Run archive read-only."""

    archive = archive.resolve()
    validation = validate_phase5_evidence_archive(archive)
    run_contract = _archive_json(archive, "run-contract.json")
    run_result = _archive_json(archive, "run.json")
    if (
        validation.get("status") != "PASS"
        or not isinstance(run_contract, Mapping)
        or not isinstance(run_result, Mapping)
        or run_result.get("status") != "PASS"
        or run_contract.get("run_id") != first_plan_row.get("run_id")
        or run_contract.get("system_id") != first_plan_row.get("system_id")
        or run_contract.get("group_id") != first_plan_row.get("group_id")
        or run_contract.get("runtime_variant") != "REPAIRED_A0"
        or run_contract.get("foundation_mode") != "FULL_SYSTEM_DIAGNOSTIC_V1"
        or run_contract.get("a0_diagnostic_contract_sha256") != diagnostic_contract_sha256
    ):
        raise Phase5A0DiagnosticExecutionError(
            "completed first-Run archive identity or status differs"
        )
    gate = evaluate_native_runtime_conformance(
        _native_evidence(archive), _installation_report(archive)
    )
    if gate.get("status") != "PASS_NATIVE_RUNTIME_CONFORMANCE":
        raise Phase5A0DiagnosticExecutionError(
            "completed first-Run archive does not pass corrected Native gate"
        )
    gate_record = {
        **gate,
        "source": "IMMUTABLE_COMPLETED_FIRST_RUN_ARCHIVE",
        "archive_path": str(archive),
        "archive_sha256": validation["archive_sha256"],
    }
    completed_record = {
        "run_id": first_plan_row["run_id"],
        "archive_path": str(archive),
        "archive_sha256": validation["archive_sha256"],
        "internal_manifest_sha256": validation["internal_manifest_sha256"],
        "reused_as_completed_native_gate": True,
    }
    return gate_record, completed_record


def run_a0_diagnostic_campaign(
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
    ninja_bin_directory: Path,
    completed_gate_archive: Path | None = None,
) -> dict[str, object]:
    repository = repository.resolve()
    manifest = _load(execution_manifest.resolve())
    plan = _load(campaign_plan.resolve())
    auth = _load(authorization.resolve())
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repository, check=True, capture_output=True, text=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repository, check=True, capture_output=True, text=True
    ).stdout.strip()
    if dirty or head != manifest.get("git_sha") or head != auth.get("git_sha"):
        raise Phase5A0DiagnosticExecutionError("diagnostic HEAD/worktree preflight failed")
    ninja_bin_directory = ninja_bin_directory.resolve()
    ninja = ninja_bin_directory / "ninja"
    if not ninja.is_file() or not os.access(ninja, os.X_OK):
        raise Phase5A0DiagnosticExecutionError(
            "diagnostic Campaign requires an executable ninja before GPU initialization"
        )
    rows = plan.get("runs")
    if not isinstance(rows, list) or len(rows) != len(DIAGNOSTIC_MATRIX):
        raise Phase5A0DiagnosticExecutionError("diagnostic matrix is not eight runs")
    completed: list[dict[str, object]] = []
    start_position = 0
    gate_record: dict[str, object] | None = None
    if completed_gate_archive is not None:
        first = rows[0]
        assert isinstance(first, Mapping)
        gate_record, completed_record = validate_completed_gate_archive(
            archive=completed_gate_archive,
            first_plan_row=first,
            diagnostic_contract_sha256=manifest.get("diagnostic_contract_sha256"),
        )
        completed.append(completed_record)
        start_position = 1
    ledger: dict[str, object] = {
        "schema_version": "phase5.a0_full_system_diagnostic_serial_campaign.v1",
        "status": (
            "RUNNING_AFTER_NATIVE_GATE_PASS" if start_position == 1 else "RUNNING_NATIVE_GATE"
        ),
        "git_sha": head,
        "completed": completed,
        "pending_run_ids": [
            row.get("run_id") for row in rows[start_position:] if isinstance(row, Mapping)
        ],
        "native_runtime_conformance_gate": gate_record,
        "failed": None,
        "automatic_retry_allowed": False,
        "ninja_executable": str(ninja),
    }
    _write(ledger_path, ledger)
    runner = repository / "scripts/spikes/run_phase5_formal.py"
    for position, row in enumerate(rows[start_position:], start=start_position + 1):
        if not isinstance(row, Mapping):
            raise Phase5A0DiagnosticExecutionError("diagnostic plan row is malformed")
        run_id = str(row["run_id"])
        system_id = str(row["system_id"])
        python = official_python if system_id == "CONTINUUM_OFFICIAL" else project_python
        run_output = output_root / run_id
        archive = output_root / f"{run_id}.tar.gz"
        if run_output.exists() or archive.exists():
            raise Phase5A0DiagnosticExecutionError(f"diagnostic output exists: {run_id}")
        workdir = prepare_formal_runtime_workdir(output_root=output_root, run_id=run_id)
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
                "PATH": f"{ninja_bin_directory}{os.pathsep}{environment.get('PATH', '')}",
            }
        )
        print(f"[Phase5 A0 Diagnostic {position}/8] START {run_id}", flush=True)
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
            cwd=workdir,
            env=environment,
            check=False,
        )
        if result.returncode != 0:
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {"run_id": run_id, "exit_code": result.returncode}
            _write(ledger_path, ledger)
            raise Phase5A0DiagnosticExecutionError(f"diagnostic Run failed: {run_id}")
        validation = validate_phase5_evidence_archive(archive)
        if validation.get("status") != "PASS":
            ledger["status"] = "FAIL_CLOSED"
            ledger["failed"] = {"run_id": run_id, "reason": "ARCHIVE_VALIDATION_FAILED"}
            _write(ledger_path, ledger)
            raise Phase5A0DiagnosticExecutionError("diagnostic archive validation failed")
        if position == 1:
            gate = evaluate_native_runtime_conformance(
                _native_evidence(archive), _installation_report(archive)
            )
            gate_path = output_root / "native-runtime-conformance-gate.json"
            _write(gate_path, gate)
            ledger["native_runtime_conformance_gate"] = {
                **gate,
                "file_path": str(gate_path.resolve()),
                "file_sha256": _sha(gate_path),
            }
            if gate["status"] != "PASS_NATIVE_RUNTIME_CONFORMANCE":
                ledger["status"] = "FAIL_CLOSED"
                ledger["failed"] = {"run_id": run_id, "reason": "NATIVE_GATE_FAILED"}
                _write(ledger_path, ledger)
                raise Phase5A0DiagnosticExecutionError("first Run Native gate failed closed")
            ledger["status"] = "RUNNING_AFTER_NATIVE_GATE_PASS"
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
        ledger["pending_run_ids"] = [
            item.get("run_id") for item in rows[position:] if isinstance(item, Mapping)
        ]
        _write(ledger_path, ledger)
        print(f"[Phase5 A0 Diagnostic {position}/8] PASS {run_id}", flush=True)
    ledger["status"] = "PASS"
    _write(ledger_path, ledger)
    return ledger


__all__ = ["run_a0_diagnostic_campaign", "validate_completed_gate_archive"]
