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


def analyze_formal_first_catalog(
    *,
    catalog_path: Path,
    bootstrap_resamples: int = 10_000,
    bootstrap_seed: int = 20_261_201,
) -> dict[str, object]:
    """Validate, materialize and analyze all 192 immutable Formal archives."""

    catalog_path = catalog_path.resolve()
    catalog_rows = _catalog_rows(catalog_path)
    records: list[dict[str, object]] = []
    for ordinal, row in enumerate(catalog_rows, start=1):
        result = _materialize_archive(row)
        record = dict(result["record"])
        records.append(record)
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
        "catalog_file_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
        "archive_count": len(records),
        "stratum_counts": dict(sorted(stratum_counts.items())),
        "system_counts": dict(sorted(system_counts.items())),
        "records": records,
        "analysis": analysis,
        "gpu_execution_performed": False,
        "source_archives_modified": False,
    }
    return {**payload, "offline_analysis_sha256": canonical_sha256(payload)}
