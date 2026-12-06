"""Read-only SAP v1.1 analysis of the accepted 192-run Formal corpus."""

from __future__ import annotations

import gc
import hashlib
import json
import tarfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive
from .phase5_calibration_analysis import (
    CalibrationAnalysisError,
    _archive_member,
    _object,
    materialize_calibration_run_record,
)
from .phase5_calibration_archive import validate_calibration_native_evidence
from .phase5_formal_first import (
    FORMAL_FIRST_SAP_SHA256,
    FORMAL_FIRST_SAP_VERSION,
    analyze_formal_first_groups,
)
from .phase5_replay import canonical_sha256


class FormalFirstAnalysisError(RuntimeError):
    """The accepted Formal corpus cannot be analyzed without changing evidence."""


_CHECKPOINT_SCHEMA = "phase5.formal_first_analysis_checkpoint.v1"


def _catalog_rows(catalog_path: Path) -> list[dict[str, object]]:
    value = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or len(value) != 192:
        raise FormalFirstAnalysisError("Formal catalog must contain exactly 192 rows")
    rows = [_object(row, "Formal catalog row") for row in value]
    run_ids = [row.get("run_id") for row in rows]
    paths = [row.get("archive_path") for row in rows]
    if (
        any(not isinstance(run_id, str) or not run_id for run_id in run_ids)
        or len(set(run_ids)) != 192
        or any(not isinstance(path, str) or not path for path in paths)
        or len(set(paths)) != 192
    ):
        raise FormalFirstAnalysisError("Formal catalog identities are incomplete or duplicated")
    return rows


def _materialize_archive(catalog_row: Mapping[str, object]) -> dict[str, object]:
    archive_path = Path(str(catalog_row["archive_path"])).resolve()
    if not archive_path.is_file():
        raise FormalFirstAnalysisError(f"Formal archive is missing: {archive_path}")
    validation = validate_phase5_evidence_archive(archive_path)
    if (
        validation.get("archive_sha256") != catalog_row.get("archive_sha256")
        or validation.get("internal_manifest_sha256")
        != catalog_row.get("internal_manifest_sha256")
    ):
        raise FormalFirstAnalysisError(f"Formal archive binding mismatch: {archive_path}")
    with tarfile.open(archive_path, "r:gz") as archive:
        contract = _object(_archive_member(archive, "run-contract.json"), "run contract")
        run_result = _object(_archive_member(archive, "run.json"), "run result")
        evidence_validation = _object(
            _archive_member(archive, "evidence-validation.json"),
            "evidence validation",
        )
        evidence = _archive_member(archive, "native-evidence.json")
    if not isinstance(evidence, list) or any(not isinstance(row, Mapping) for row in evidence):
        raise FormalFirstAnalysisError("Formal Native evidence is not an event array")
    if contract.get("run_id") != catalog_row.get("run_id"):
        raise FormalFirstAnalysisError("Formal catalog/archive Run identity mismatch")
    if (
        contract.get("sap_version") != FORMAL_FIRST_SAP_VERSION
        or contract.get("sap_sha256") != FORMAL_FIRST_SAP_SHA256
    ):
        raise FormalFirstAnalysisError("Formal archive SAP v1.1 binding mismatch")
    recomputed_validation = validate_calibration_native_evidence(
        run_contract=contract,
        native_evidence=evidence,
    )
    if recomputed_validation != evidence_validation:
        raise FormalFirstAnalysisError("archived and recomputed evidence validation differ")
    try:
        result = materialize_calibration_run_record(
            run_contract=contract,
            run_result=run_result,
            evidence_validation=evidence_validation,
            native_evidence=evidence,
            execution_role="FORMAL",
        )
    except CalibrationAnalysisError as error:
        raise FormalFirstAnalysisError(str(error)) from error
    result.update(
        {
            "archive_path": str(archive_path),
            "archive_sha256": validation["archive_sha256"],
            "internal_manifest_sha256": validation["internal_manifest_sha256"],
        }
    )
    return result


def _checkpoint_payload(
    *,
    catalog_sha256: str,
    rows: list[dict[str, object]],
) -> dict[str, object]:
    payload = {
        "schema_version": _CHECKPOINT_SCHEMA,
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "catalog_sha256": catalog_sha256,
        "completed_prefix_count": len(rows),
        "rows": rows,
        "source_archives_modified": False,
        "gpu_execution_performed": False,
    }
    return {**payload, "checkpoint_sha256": canonical_sha256(payload)}


def _write_checkpoint(
    *,
    path: Path,
    catalog_sha256: str,
    rows: list[dict[str, object]],
) -> None:
    payload = _checkpoint_payload(catalog_sha256=catalog_sha256, rows=rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate = path.with_name(path.name + ".tmp")
    candidate.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    candidate.replace(path)


def _load_checkpoint(
    *,
    path: Path,
    catalog_sha256: str,
    catalog_rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not path.exists():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    checkpoint = _object(value, "Formal analysis checkpoint")
    supplied_sha = checkpoint.pop("checkpoint_sha256", None)
    if supplied_sha != canonical_sha256(checkpoint):
        raise FormalFirstAnalysisError("Formal analysis checkpoint digest mismatch")
    if (
        checkpoint.get("schema_version") != _CHECKPOINT_SCHEMA
        or checkpoint.get("sap_version") != FORMAL_FIRST_SAP_VERSION
        or checkpoint.get("sap_sha256") != FORMAL_FIRST_SAP_SHA256
        or checkpoint.get("catalog_sha256") != catalog_sha256
        or checkpoint.get("source_archives_modified") is not False
        or checkpoint.get("gpu_execution_performed") is not False
    ):
        raise FormalFirstAnalysisError("Formal analysis checkpoint binding mismatch")
    rows_value = checkpoint.get("rows")
    if not isinstance(rows_value, list) or any(
        not isinstance(row, Mapping) for row in rows_value
    ):
        raise FormalFirstAnalysisError("Formal analysis checkpoint rows are malformed")
    rows = [dict(row) for row in rows_value]
    if checkpoint.get("completed_prefix_count") != len(rows) or len(rows) > 192:
        raise FormalFirstAnalysisError("Formal analysis checkpoint count mismatch")
    for index, row in enumerate(rows):
        catalog = catalog_rows[index]
        if (
            row.get("run_id") != catalog.get("run_id")
            or row.get("archive_sha256") != catalog.get("archive_sha256")
            or row.get("internal_manifest_sha256")
            != catalog.get("internal_manifest_sha256")
            or not isinstance(row.get("record"), Mapping)
            or row["record"].get("run_id") != catalog.get("run_id")
        ):
            raise FormalFirstAnalysisError(
                "Formal analysis checkpoint is not a validated Catalog prefix"
            )
    return rows


def analyze_formal_first_catalog(
    *,
    catalog_path: Path,
    bootstrap_resamples: int = 10_000,
    bootstrap_seed: int = 20_261_201,
    checkpoint_path: Path | None = None,
) -> dict[str, object]:
    """Validate, materialize and analyze all 192 immutable Formal archives."""

    catalog_path = catalog_path.resolve()
    catalog_rows = _catalog_rows(catalog_path)
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    checkpoint_rows = (
        []
        if checkpoint_path is None
        else _load_checkpoint(
            path=checkpoint_path.resolve(),
            catalog_sha256=catalog_sha256,
            catalog_rows=catalog_rows,
        )
    )
    resumed_count = len(checkpoint_rows)
    records = [dict(row["record"]) for row in checkpoint_rows]
    if checkpoint_rows:
        print(
            f"CHECKPOINT_RESUMED: {len(checkpoint_rows)}/192 validated archives",
            flush=True,
        )
    for ordinal, row in enumerate(
        catalog_rows[len(checkpoint_rows) :], start=len(checkpoint_rows) + 1
    ):
        result = _materialize_archive(row)
        record = dict(result["record"])
        records.append(record)
        checkpoint_rows.append(
            {
                "run_id": record["run_id"],
                "archive_sha256": result["archive_sha256"],
                "internal_manifest_sha256": result["internal_manifest_sha256"],
                "record": record,
            }
        )
        if checkpoint_path is not None:
            _write_checkpoint(
                path=checkpoint_path.resolve(),
                catalog_sha256=catalog_sha256,
                rows=checkpoint_rows,
            )
        print(f"[{ordinal:03d}/192] PASS {record['run_id']}", flush=True)
        # A single Native evidence stream can be hundreds of MiB.  The
        # request-level detail proves the run record but is not a statistical
        # input, so never retain it across archives on memory-limited CPU
        # analysis instances.
        del result
        gc.collect()
    stratum_counts = Counter(str(row["stratum"]) for row in records)
    system_counts = Counter(str(row["system_id"]) for row in records)
    if stratum_counts != Counter(
        {"SWE_BENCH": 96, "BFCL_DERIVED_CONTROLLED_TIMING": 96}
    ):
        raise FormalFirstAnalysisError("Formal Stratum matrix differs from 96 + 96")
    if set(system_counts.values()) != {32} or len(system_counts) != 6:
        raise FormalFirstAnalysisError("Formal System matrix differs from six times 32")
    statistical_rows = [
        {
            "run_id": row["run_id"],
            "stratum": row["stratum"],
            "group_id": row["group_id"],
            "system_id": row["system_id"],
            "repeat_index": row["repeat_index"],
            "status": row["status"],
            "metric_value": row["recomputed_tokens_E_minus_C"],
        }
        for row in records
    ]
    analysis = analyze_formal_first_groups(
        statistical_rows,
        sap_sha256=FORMAL_FIRST_SAP_SHA256,
        bootstrap_resamples=bootstrap_resamples,
        bootstrap_seed=bootstrap_seed,
    )
    payload = {
        "schema_version": "phase5.formal_first_archive_analysis.v1",
        "status": "PASS_FORMAL_192_OFFLINE_ANALYSIS",
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "catalog_path": str(catalog_path),
        "catalog_file_sha256": catalog_sha256,
        "checkpoint_path": (
            None if checkpoint_path is None else str(checkpoint_path.resolve())
        ),
        "checkpoint_resumed_count": resumed_count,
        "archive_count": len(records),
        "stratum_counts": dict(sorted(stratum_counts.items())),
        "system_counts": dict(sorted(system_counts.items())),
        "records": records,
        "analysis": analysis,
        "gpu_execution_performed": False,
        "source_archives_modified": False,
    }
    return {**payload, "offline_analysis_sha256": canonical_sha256(payload)}
