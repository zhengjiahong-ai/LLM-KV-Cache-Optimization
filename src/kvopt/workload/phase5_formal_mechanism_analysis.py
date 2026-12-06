"""Checkpointed M0--M5 analysis for the accepted Formal campaign."""

from __future__ import annotations

import hashlib
import json
import tarfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path

from kvopt.profiling.phase5_candidate_exposure import evaluate_run_candidate_exposure

from .phase5_archive import validate_phase5_evidence_archive
from .phase5_calibration_analysis import _archive_member, _object
from .phase5_formal_first import FORMAL_FIRST_SAP_SHA256, FORMAL_FIRST_SAP_VERSION
from .phase5_formal_first_analysis import _catalog_rows
from .phase5_replay import canonical_sha256

_SCHEMA = "phase5.formal_mechanism_analysis.v1"
_CHECKPOINT_SCHEMA = "phase5.formal_mechanism_run_checkpoint.v1"
_A0 = "CONTINUUM_ADAPTED"


class FormalMechanismAnalysisError(RuntimeError):
    """Formal mechanism evidence is incomplete or differently bound."""


def _payload(row: Mapping[str, object], label: str) -> dict[str, object]:
    value = row.get("payload")
    if not isinstance(value, Mapping):
        raise FormalMechanismAnalysisError(f"{label} payload must be an object")
    return dict(value)


def _stable_block_identities(
    events: Sequence[Mapping[str, object]],
) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """Resolve planned and actual victims to stable Native cache keys."""

    block_identity: dict[int, str] = {}
    planned: dict[str, tuple[str, ...]] = {}
    actual: dict[str, tuple[str, ...]] = {}
    for event in events:
        event_type = event.get("event_type")
        payload = _payload(event, str(event_type))
        if event_type == "VLLM_PREFIX_SNAPSHOT":
            blocks = payload.get("block_ids")
            keys = payload.get("native_cache_keys")
            if isinstance(blocks, list) and isinstance(keys, list):
                for block, key in zip(blocks, keys, strict=False):
                    if (
                        not isinstance(block, bool)
                        and isinstance(block, int)
                        and isinstance(key, str)
                        and key
                    ):
                        block_identity[block] = key
        elif event_type == "NATIVE_ENTRY_RELEASE_SELECTION_PLAN":
            decision_id = payload.get("decision_id")
            blocks = payload.get("selected_native_block_ids")
            if blocks is None:
                blocks = payload.get("selected_block_ids")
            if isinstance(decision_id, str) and isinstance(blocks, list):
                planned[decision_id] = tuple(
                    sorted(
                        {
                            block_identity[block]
                            for block in blocks
                            if isinstance(block, int) and block in block_identity
                        }
                    )
                )
        elif event_type == "NATIVE_ENTRY_RELEASE_PHYSICAL_OUTCOME":
            decision_id = payload.get("decision_id")
            blocks = payload.get("matched_physical_block_ids")
            if isinstance(decision_id, str) and isinstance(blocks, list):
                actual[decision_id] = tuple(
                    sorted(
                        {
                            block_identity[block]
                            for block in blocks
                            if isinstance(block, int) and block in block_identity
                        }
                    )
                )
    return planned, actual


def _compact_run_mechanism(
    *,
    catalog_row: Mapping[str, object],
    nec_record: Mapping[str, object],
) -> dict[str, object]:
    archive_path = Path(str(catalog_row["archive_path"])).resolve()
    validation = validate_phase5_evidence_archive(archive_path)
    if (
        validation.get("archive_sha256") != catalog_row.get("archive_sha256")
        or validation.get("internal_manifest_sha256")
        != catalog_row.get("internal_manifest_sha256")
    ):
        raise FormalMechanismAnalysisError("Formal mechanism archive binding mismatch")
    with tarfile.open(archive_path, "r:gz") as archive:
        contract = _object(_archive_member(archive, "run-contract.json"), "run contract")
        evidence = _archive_member(archive, "native-evidence.json")
    if not isinstance(evidence, list) or any(not isinstance(row, Mapping) for row in evidence):
        raise FormalMechanismAnalysisError("Native evidence must be an event array")
    events = [dict(row) for row in evidence]
    indices = [row.get("event_index") for row in events]
    if (
        any(isinstance(value, bool) or not isinstance(value, int) for value in indices)
        or indices != sorted(indices)
        or len(indices) != len(set(indices))
    ):
        raise FormalMechanismAnalysisError("Native event indices are not ordered and unique")
    run_id = catalog_row.get("run_id")
    if contract.get("run_id") != run_id or nec_record.get("run_id") != run_id:
        raise FormalMechanismAnalysisError("mechanism Run identity mismatch")
    exposure = evaluate_run_candidate_exposure(
        run_id=str(run_id), arm=str(contract["system_id"]), events=events
    )
    planned, actual = _stable_block_identities(events)
    decisions = []
    for row in exposure["decisions"]:
        decision_id = row["decision_id"]
        decisions.append(
            {
                "decision_identity": row["decision_identity"],
                "decision_id_within_run": decision_id,
                "legal_candidate_count": row["legal_candidate_count"],
                "multi_candidate": row["multi_candidate"],
                "scored_candidate_count": row["scored_candidate_count"],
                "invalid_score_candidate_count": row["invalid_score_candidate_count"],
                "selected_program_ids": row["selected_program_ids"],
                "downstream_reuse_opportunity_program_ids": row[
                    "downstream_reuse_opportunity_program_ids"
                ],
                "planned_stable_content_identities": list(planned.get(decision_id, ())),
                "actual_stable_content_identities": list(actual.get(decision_id, ())),
                "planned_stable_identity_observed": bool(planned.get(decision_id)),
                "actual_stable_identity_observed": bool(actual.get(decision_id)),
            }
        )
    event_counts = Counter(str(row.get("event_type")) for row in events)
    payload = {
        "schema_version": _CHECKPOINT_SCHEMA,
        "run_id": run_id,
        "archive_sha256": validation["archive_sha256"],
        "internal_manifest_sha256": validation["internal_manifest_sha256"],
        "stratum": contract["stratum"],
        "group_id": contract["group_id"],
        "repeat_index": contract["repeat_index"],
        "system_id": contract["system_id"],
        "recomputed_tokens_E_minus_C": nec_record["recomputed_tokens_E_minus_C"],
        "actual_prefill_tokens_N_minus_C": nec_record["total_N"] - nec_record["total_C"],
        "total_N": nec_record["total_N"],
        "total_E": nec_record["total_E"],
        "total_C": nec_record["total_C"],
        "native_event_count": len(events),
        "event_type_counts": dict(sorted(event_counts.items())),
        "decision_count": exposure["decision_count"],
        "multi_candidate_decision_count": exposure["multi_candidate_decision_count"],
        "decisions": decisions,
        "archive_size_bytes": archive_path.stat().st_size,
        "cross_run_physical_identity": "NATIVE_CACHE_KEY_ONLY",
    }
    return {**payload, "run_mechanism_sha256": canonical_sha256(payload)}


def _load_nec_checkpoint(path: Path, catalog_sha256: str) -> list[dict[str, object]]:
    value = _object(json.loads(path.read_text()), "N/E/C checkpoint")
    supplied = value.pop("checkpoint_sha256", None)
    if supplied != canonical_sha256(value):
        raise FormalMechanismAnalysisError("N/E/C checkpoint digest mismatch")
    if (
        value.get("catalog_sha256") != catalog_sha256
        or value.get("sap_sha256") != FORMAL_FIRST_SAP_SHA256
        or value.get("completed_prefix_count") != 192
    ):
        raise FormalMechanismAnalysisError("N/E/C checkpoint binding mismatch")
    rows = value.get("rows")
    if not isinstance(rows, list) or len(rows) != 192:
        raise FormalMechanismAnalysisError("N/E/C checkpoint is incomplete")
    return [
        _object(_object(row, "N/E/C checkpoint row").get("record"), "N/E/C record")
        for row in rows
    ]


def _write_run_checkpoint(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate = path.with_name(path.name + ".tmp")
    candidate.write_text(json.dumps(dict(value), sort_keys=True) + "\n", encoding="utf-8")
    candidate.replace(path)


def _load_run_checkpoints(
    *, root: Path, catalog_rows: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    rows = []
    run_root = root / "runs"
    existing = sorted(run_root.glob("*.json")) if run_root.exists() else []
    for ordinal, catalog in enumerate(catalog_rows, start=1):
        path = run_root / f"{ordinal:03d}.json"
        if not path.exists():
            break
        row = _object(json.loads(path.read_text()), "mechanism checkpoint")
        supplied = row.pop("run_mechanism_sha256", None)
        if supplied != canonical_sha256(row):
            raise FormalMechanismAnalysisError("mechanism checkpoint digest mismatch")
        row["run_mechanism_sha256"] = supplied
        if (
            row.get("run_id") != catalog.get("run_id")
            or row.get("archive_sha256") != catalog.get("archive_sha256")
            or row.get("internal_manifest_sha256")
            != catalog.get("internal_manifest_sha256")
        ):
            raise FormalMechanismAnalysisError("mechanism checkpoint prefix mismatch")
        rows.append(row)
    expected_existing = [run_root / f"{ordinal:03d}.json" for ordinal in range(1, len(rows) + 1)]
    if existing != expected_existing:
        raise FormalMechanismAnalysisError("mechanism checkpoints are not a contiguous prefix")
    return rows


def _cross_system_comparisons(
    runs: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    cells = {
        (row["stratum"], row["group_id"], row["repeat_index"], row["system_id"]): row
        for row in runs
    }
    results = []
    cell_ids = sorted({key[:3] for key in cells})
    systems = sorted({str(row["system_id"]) for row in runs if row["system_id"] != _A0})
    for stratum, group_id, repeat_index in cell_ids:
        reference = cells[(stratum, group_id, repeat_index, _A0)]
        ref_decisions = {row["decision_identity"]: row for row in reference["decisions"]}
        for system in systems:
            target = cells[(stratum, group_id, repeat_index, system)]
            target_decisions = {row["decision_identity"]: row for row in target["decisions"]}
            shared = sorted(set(ref_decisions).intersection(target_decisions))
            logical = planned = actual = 0
            planned_comparable = actual_comparable = 0
            for identity in shared:
                left = target_decisions[identity]
                right = ref_decisions[identity]
                logical += tuple(left["selected_program_ids"]) != tuple(
                    right["selected_program_ids"]
                )
                if left["planned_stable_identity_observed"] and right[
                    "planned_stable_identity_observed"
                ]:
                    planned_comparable += 1
                    planned += tuple(left["planned_stable_content_identities"]) != tuple(
                        right["planned_stable_content_identities"]
                    )
                if left["actual_stable_identity_observed"] and right[
                    "actual_stable_identity_observed"
                ]:
                    actual_comparable += 1
                    actual += tuple(left["actual_stable_content_identities"]) != tuple(
                        right["actual_stable_content_identities"]
                    )
            results.append(
                {
                    "stratum": stratum,
                    "group_id": group_id,
                    "repeat_index": repeat_index,
                    "system_id": system,
                    "reference_system_id": _A0,
                    "shared_decision_count": len(shared),
                    "target_only_decision_count": len(set(target_decisions) - set(ref_decisions)),
                    "reference_only_decision_count": len(set(ref_decisions) - set(target_decisions)),
                    "logical_selection_divergence_count": logical,
                    "planned_stable_identity_comparable_count": planned_comparable,
                    "planned_stable_identity_divergence_count": planned,
                    "actual_stable_identity_comparable_count": actual_comparable,
                    "actual_stable_identity_divergence_count": actual,
                    "target_E_minus_C": target["recomputed_tokens_E_minus_C"],
                    "reference_E_minus_C": reference["recomputed_tokens_E_minus_C"],
                    "E_minus_C_difference": target["recomputed_tokens_E_minus_C"]
                    - reference["recomputed_tokens_E_minus_C"],
                }
            )
    return results


def analyze_formal_mechanisms(
    *,
    catalog_path: Path,
    nec_checkpoint_path: Path,
    formal_analysis_path: Path,
    checkpoint_root: Path,
) -> dict[str, object]:
    catalog_path = catalog_path.resolve()
    catalog_rows = _catalog_rows(catalog_path)
    catalog_sha = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    nec_records = _load_nec_checkpoint(nec_checkpoint_path.resolve(), catalog_sha)
    formal_analysis = _object(json.loads(formal_analysis_path.read_text()), "Formal analysis")
    if (
        formal_analysis.get("status") != "PASS_FORMAL_192_OFFLINE_ANALYSIS"
        or formal_analysis.get("sap_sha256") != FORMAL_FIRST_SAP_SHA256
        or formal_analysis.get("catalog_file_sha256") != catalog_sha
    ):
        raise FormalMechanismAnalysisError("Formal analysis binding mismatch")
    checkpoint_root = checkpoint_root.resolve()
    checkpoint_root.mkdir(parents=True, exist_ok=True)
    runs = _load_run_checkpoints(root=checkpoint_root, catalog_rows=catalog_rows)
    resumed = len(runs)
    if resumed:
        print(f"MECHANISM_CHECKPOINT_RESUMED: {resumed}/192", flush=True)
    for ordinal in range(resumed, 192):
        result = _compact_run_mechanism(
            catalog_row=catalog_rows[ordinal], nec_record=nec_records[ordinal]
        )
        _write_run_checkpoint(
            checkpoint_root / "runs" / f"{ordinal + 1:03d}.json", result
        )
        runs.append(result)
        print(f"[{ordinal + 1:03d}/192] PASS {result['run_id']}", flush=True)
    comparisons = _cross_system_comparisons(runs)
    by_stratum_system = []
    grouped: dict[tuple[str, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in runs:
        grouped[(str(row["stratum"]), str(row["system_id"]))].append(row)
    for (stratum, system), rows in sorted(grouped.items()):
        by_stratum_system.append(
            {
                "stratum": stratum,
                "system_id": system,
                "run_count": len(rows),
                "decision_count": sum(int(row["decision_count"]) for row in rows),
                "multi_candidate_decision_count": sum(
                    int(row["multi_candidate_decision_count"]) for row in rows
                ),
                "E_minus_C_sum": sum(
                    int(row["recomputed_tokens_E_minus_C"]) for row in rows
                ),
                "N_minus_C_sum": sum(
                    int(row["actual_prefill_tokens_N_minus_C"]) for row in rows
                ),
                "archive_size_bytes_sum": sum(int(row["archive_size_bytes"]) for row in rows),
            }
        )
    payload = {
        "schema_version": _SCHEMA,
        "status": "PASS_M0_M5_DESCRIPTIVE_ANALYSIS",
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": FORMAL_FIRST_SAP_SHA256,
        "catalog_sha256": catalog_sha,
        "nec_checkpoint_file_sha256": hashlib.sha256(
            nec_checkpoint_path.read_bytes()
        ).hexdigest(),
        "formal_analysis_file_sha256": hashlib.sha256(
            formal_analysis_path.read_bytes()
        ).hexdigest(),
        "run_count": len(runs),
        "checkpoint_resumed_count": resumed,
        "run_summaries": runs,
        "by_stratum_system": by_stratum_system,
        "cross_system_vs_a0": comparisons,
        "M0": "CANDIDATE_EXPOSURE_AND_MULTI_CANDIDATE_COUNTS",
        "M1": "LOGICAL_SELECTION_DIVERGENCE_VS_A0",
        "M2": "PLANNED_STABLE_CONTENT_IDENTITY_DIVERGENCE_VS_A0",
        "M3": "ACTUAL_STABLE_CONTENT_IDENTITY_DIVERGENCE_VS_A0",
        "M4": "RUN_LEVEL_E_MINUS_C_AND_N_MINUS_C",
        "M5": formal_analysis["analysis"],
        "mechanism_positive_gate": False,
        "cross_run_block_id_comparison_performed": False,
        "gpu_execution_performed": False,
        "source_archives_modified": False,
    }
    return {**payload, "mechanism_analysis_sha256": canonical_sha256(payload)}
