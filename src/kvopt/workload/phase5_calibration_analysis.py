"""Independent N/E/C materialization from frozen Calibration archives."""

from __future__ import annotations

import hashlib
import json
import tarfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_archive import validate_phase5_evidence_archive
from .phase5_calibration import SYSTEM_IDS
from .phase5_calibration_archive import validate_calibration_native_evidence
from .phase5_calibration_backend import run_frozen_calibration_analysis
from .phase5_replay import canonical_sha256


class CalibrationAnalysisError(RuntimeError):
    """Calibration evidence cannot be converted into statistical input."""


def _object(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, Mapping):
        raise CalibrationAnalysisError(f"{label} must be an object")
    return dict(value)


def _integer(value: object, label: str, *, positive: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CalibrationAnalysisError(f"{label} must be an integer")
    if value < (1 if positive else 0):
        raise CalibrationAnalysisError(f"{label} is outside its valid range")
    return value


def _hashes(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or len(item) != 64 for item in value
    ):
        raise CalibrationAnalysisError(f"{label} is not a SHA-256 chain")
    return tuple(value)


def _lcp(left: Sequence[str], right: Sequence[str]) -> int:
    result = 0
    for first, second in zip(left, right, strict=False):
        if first != second:
            break
        result += 1
    return result


def _one_by_request(
    events: Sequence[Mapping[str, object]], event_type: str, expected: set[str]
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for source in events:
        if source.get("event_type") != event_type:
            continue
        request_id = source.get("request_id")
        if not isinstance(request_id, str) or request_id not in expected:
            continue
        if request_id in result:
            raise CalibrationAnalysisError(f"duplicate {event_type} for request {request_id}")
        result[request_id] = dict(source)
    if set(result) != expected:
        raise CalibrationAnalysisError(f"{event_type} request coverage is incomplete")
    return result


def _initial_apc_by_request(
    events: Sequence[Mapping[str, object]], expected: set[str]
) -> dict[str, dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = {request_id: [] for request_id in expected}
    for source in events:
        if source.get("event_type") not in {
            "VLLM_NATIVE_REQUEST_PROBE",
            "VLLM_NATIVE_REQUEST_OBSERVATION",
        }:
            continue
        request_id = source.get("request_id")
        if isinstance(request_id, str) and request_id in expected:
            grouped[request_id].append(dict(source))
    result: dict[str, dict[str, object]] = {}
    for request_id, rows in grouped.items():
        if not rows:
            raise CalibrationAnalysisError(f"request {request_id} lacks Native APC lookup evidence")
        attempts = []
        for row in rows:
            payload = _object(row.get("payload"), "Native APC lookup payload")
            attempt = payload.get("native_apc_lookup_attempt_index")
            count = payload.get("native_apc_lookup_attempt_count")
            if attempt is None and count is None and len(rows) == 1:
                attempt, count = 1, 1
            attempt = _integer(attempt, "Native APC lookup attempt index", positive=True)
            count = _integer(count, "Native APC lookup attempt count", positive=True)
            attempts.append((attempt, count, row))
        counts = {count for _, count, _ in attempts}
        indices = {attempt for attempt, _, _ in attempts}
        if len(counts) != 1 or counts != {len(rows)} or indices != set(range(1, len(rows) + 1)):
            raise CalibrationAnalysisError(
                f"request {request_id} Native APC lookup sequence is incomplete"
            )
        result[request_id] = min(attempts, key=lambda value: value[0])[2]
    return result


def materialize_calibration_run_record(
    *,
    run_contract: Mapping[str, object],
    run_result: Mapping[str, object],
    evidence_validation: Mapping[str, object],
    native_evidence: Sequence[Mapping[str, object]],
    execution_role: str = "CALIBRATION",
) -> dict[str, object]:
    """Derive one run-level E-C value without consuming policy aggregates."""

    contract = _object(run_contract, "run contract")
    if execution_role not in {"CALIBRATION", "FORMAL"}:
        raise CalibrationAnalysisError("unknown execution role")
    expected_formal_authorization = execution_role == "FORMAL"
    if (
        contract.get("status") != "READY_FOR_SINGLE_EXECUTION"
        or contract.get("formal_execution_authorized") is not expected_formal_authorization
        or run_result.get("status") != "PASS"
        or evidence_validation.get("status") != "PASS"
        or evidence_validation.get("nec_materialization_ready") is not True
    ):
        raise CalibrationAnalysisError(
            f"{execution_role.title()} archive is not a PASS N/E/C input"
        )
    enqueue_value = contract.get("expected_native_enqueue_order")
    inputs_value = contract.get("request_inputs")
    if (
        not isinstance(enqueue_value, list)
        or not enqueue_value
        or len(enqueue_value) != len(set(enqueue_value))
        or not all(isinstance(item, str) and item for item in enqueue_value)
        or not isinstance(inputs_value, list)
    ):
        raise CalibrationAnalysisError("frozen request inventory is malformed")
    enqueue = tuple(enqueue_value)
    expected = set(enqueue)
    program_by_request: dict[str, str] = {}
    for source in inputs_value:
        row = _object(source, "request input")
        request_id = row.get("request_id")
        program_id = row.get("program_id")
        if (
            not isinstance(request_id, str)
            or request_id in program_by_request
            or not isinstance(program_id, str)
            or not program_id
        ):
            raise CalibrationAnalysisError("request Program identity is invalid")
        program_by_request[request_id] = program_id
    if set(program_by_request) != expected:
        raise CalibrationAnalysisError("request inputs differ from frozen enqueue order")

    observations = _initial_apc_by_request(native_evidence, expected)
    snapshots = _one_by_request(native_evidence, "VLLM_PREFIX_SNAPSHOT", expected)
    event_indices: set[int] = set()
    for event_type, rows in (
        ("Native observation", observations),
        ("Prefix Snapshot", snapshots),
    ):
        for request_id, row in rows.items():
            event_index = _integer(row.get("event_index"), f"{event_type} event_index")
            if event_index in event_indices:
                raise CalibrationAnalysisError(
                    f"duplicate evidence event_index {event_index} at {request_id}"
                )
            event_indices.add(event_index)

    request_rows: list[dict[str, object]] = []
    totals = Counter()
    for request_id in enqueue:
        observation_payload = _object(
            observations[request_id].get("payload"), "Native observation payload"
        )
        n = _integer(observation_payload.get("native_prompt_tokens"), "N")
        c = _integer(observation_payload.get("native_cached_prefix_tokens"), "C")
        block_size = _integer(
            observation_payload.get("native_hash_block_size"),
            "Native block size",
            positive=True,
        )
        process_id = observation_payload.get("native_hash_process_id")
        hash_function = observation_payload.get("native_hash_function")
        current = _hashes(
            observation_payload.get("native_apc_block_hashes"),
            "Native observation hash chain",
        )
        full_blocks = n // block_size
        if len(current) < full_blocks:
            raise CalibrationAnalysisError("Native hash chain does not cover prompt blocks")
        current = current[:full_blocks]
        observation_index = _integer(
            observations[request_id].get("event_index"),
            "Native observation event_index",
        )
        historical_snapshots = [
            predecessor
            for predecessor in enqueue
            if _integer(
                snapshots[predecessor].get("event_index"),
                "Prefix Snapshot event_index",
            )
            < observation_index
        ]
        historical_lookups = [
            predecessor
            for predecessor in enqueue
            if predecessor != request_id
            and _integer(
                observations[predecessor].get("event_index"),
                "Prior Native APC lookup event_index",
            )
            < observation_index
        ]
        compatible: list[tuple[str, str, tuple[str, ...]]] = []
        for predecessor in historical_snapshots:
            payload = _object(snapshots[predecessor].get("payload"), "Prefix Snapshot payload")
            prior_block_size = _integer(
                payload.get("native_hash_block_size"),
                "Prefix Snapshot block size",
                positive=True,
            )
            prior = _hashes(payload.get("ordered_native_hashes"), "Prefix hash chain")
            hash_tokens = _integer(payload.get("hash_num_tokens"), "hash_num_tokens")
            if hash_tokens != len(prior) * prior_block_size:
                raise CalibrationAnalysisError("Prefix Snapshot hash coverage differs")
            if (
                prior_block_size == block_size
                and payload.get("native_hash_process_id") == process_id
                and payload.get("native_hash_function") == hash_function
            ):
                compatible.append(("PREFIX_SNAPSHOT", predecessor, prior))
        for predecessor in historical_lookups:
            payload = _object(
                observations[predecessor].get("payload"),
                "Prior Native APC lookup payload",
            )
            prior_block_size = _integer(
                payload.get("native_hash_block_size"),
                "Prior Native APC block size",
                positive=True,
            )
            prior_n = _integer(payload.get("native_prompt_tokens"), "Prior N")
            prior = _hashes(
                payload.get("native_apc_block_hashes"),
                "Prior Native APC hash chain",
            )
            prior_full_blocks = prior_n // prior_block_size
            if len(prior) < prior_full_blocks:
                raise CalibrationAnalysisError(
                    "Prior Native APC hash chain does not cover prompt blocks"
                )
            if (
                prior_block_size == block_size
                and payload.get("native_hash_process_id") == process_id
                and payload.get("native_hash_function") == hash_function
            ):
                compatible.append(
                    (
                        "INITIAL_NATIVE_APC_LOOKUP",
                        predecessor,
                        prior[:prior_full_blocks],
                    )
                )
        ranked = sorted(
            (
                (_lcp(current, prior), source_type, predecessor)
                for source_type, predecessor, prior in compatible
            ),
            key=lambda row: (row[0], row[1], row[2]),
            reverse=True,
        )
        longest, e_source_type, e_source_request_id = ranked[0] if ranked else (0, None, None)
        reusable_blocks = (n - 1) // block_size if n else 0
        e = min(longest, reusable_blocks) * block_size
        if not 0 <= c <= e <= n:
            raise CalibrationAnalysisError(
                f"request {request_id} violates independently derived 0 <= C <= E <= N"
            )
        recomputed = e - c
        totals.update(N=n, E=e, C=c, E_minus_C=recomputed)
        request_rows.append(
            {
                "request_id": request_id,
                "program_id": program_by_request[request_id],
                "N": n,
                "E": e,
                "C": c,
                "recomputed_tokens_E_minus_C": recomputed,
                "historical_snapshot_count": len(historical_snapshots),
                "historical_initial_lookup_count": len(historical_lookups),
                "compatible_evidence_count": len(compatible),
                "e_source_type": e_source_type,
                "e_source_request_id": e_source_request_id,
            }
        )

    run_id = contract.get("run_id")
    system_id = contract.get("system_id")
    group_id = contract.get("group_id")
    repeat_index = contract.get("repeat_index")
    if (
        not isinstance(run_id, str)
        or system_id not in SYSTEM_IDS
        or not isinstance(group_id, str)
        or isinstance(repeat_index, bool)
        or not isinstance(repeat_index, int)
    ):
        raise CalibrationAnalysisError("run statistical identity is invalid")
    stratum = contract.get("stratum", "SWE_BENCH")
    if execution_role == "CALIBRATION" and stratum != "SWE_BENCH":
        raise CalibrationAnalysisError("Calibration N/E/C input must be SWE_BENCH")
    if execution_role == "FORMAL" and stratum not in {
        "SWE_BENCH",
        "BFCL_DERIVED_CONTROLLED_TIMING",
    }:
        raise CalibrationAnalysisError("Formal N/E/C input has unknown stratum")
    detail = {
        "schema_version": (
            "phase5.formal_run_nec.v1"
            if execution_role == "FORMAL"
            else "phase5.calibration_run_nec.v1"
        ),
        "run_id": run_id,
        "system_id": system_id,
        "group_id": group_id,
        "repeat_index": repeat_index,
        "request_count": len(request_rows),
        "totals": dict(totals),
        "requests": request_rows,
        "e_source": (
            "INDEPENDENT_LONGEST_COMPATIBLE_PRIOR_INITIAL_APC_OR_PREFIX_SNAPSHOT_"
            "STRICTLY_BEFORE_CURRENT_INITIAL_APC"
        ),
        "c_source": "INITIAL_NATIVE_APC_LOOKUP_BEFORE_SELF_PREFILL",
    }
    record = {
        "run_id": run_id,
        "stratum": stratum,
        "group_id": group_id,
        "system_id": system_id,
        "repeat_index": repeat_index,
        "status": "PASS",
        "formal_group": execution_role == "FORMAL",
        "recomputed_tokens_E_minus_C": totals["E_minus_C"],
        "request_count": len(request_rows),
        "total_N": totals["N"],
        "total_E": totals["E"],
        "total_C": totals["C"],
        "run_nec_sha256": canonical_sha256(detail),
    }
    return {"record": record, "detail": detail}


def _archive_member(archive: tarfile.TarFile, name: str, *, required: bool = True) -> object | None:
    matches = [row for row in archive.getmembers() if Path(row.name).name == name]
    if not matches and not required:
        return None
    if len(matches) != 1:
        raise CalibrationAnalysisError(f"archive does not contain exactly one {name}")
    handle = archive.extractfile(matches[0])
    if handle is None:
        raise CalibrationAnalysisError(f"archive member {name} is unreadable")
    return json.loads(handle.read())


def materialize_calibration_archive(archive_path: Path) -> dict[str, object]:
    validation = validate_phase5_evidence_archive(archive_path)
    with tarfile.open(archive_path, "r:gz") as archive:
        contract = _archive_member(archive, "run-contract.json")
        run_result = _archive_member(archive, "run.json")
        evidence = _archive_member(archive, "native-evidence.json")
        evidence_validation = _archive_member(archive, "evidence-validation.json", required=False)
    if not isinstance(evidence, list) or not all(isinstance(row, Mapping) for row in evidence):
        raise CalibrationAnalysisError("native evidence must be an event array")
    contract_object = _object(contract, "run-contract.json")
    validation_source = "ARCHIVED"
    if evidence_validation is None:
        evidence_validation = validate_calibration_native_evidence(
            run_contract=contract_object,
            native_evidence=evidence,
        )
        validation_source = "RECOMPUTED_FOR_LEGACY_ARCHIVE"
    result = materialize_calibration_run_record(
        run_contract=contract_object,
        run_result=_object(run_result, "run.json"),
        evidence_validation=_object(evidence_validation, "evidence-validation.json"),
        native_evidence=evidence,
    )
    result["archive_sha256"] = validation["archive_sha256"]
    result["archive_path"] = str(archive_path.resolve())
    result["evidence_validation_source"] = validation_source
    return result


def _catalog_archives(catalog: Mapping[str, object], catalog_path: Path) -> tuple[Path, ...]:
    if (
        catalog.get("status") != "PASS"
        or catalog.get("run_count") != 72
        or catalog.get("failed_run_count") != 0
        or catalog.get("formal_execution_authorized") is not False
    ):
        raise CalibrationAnalysisError("72-run catalog is not accepted")
    runs = catalog.get("runs")
    if not isinstance(runs, list) or len(runs) != 72:
        raise CalibrationAnalysisError("72-run catalog inventory is incomplete")
    paths = []
    for source in runs:
        row = _object(source, "catalog run")
        value = row.get("archive_path")
        if not isinstance(value, str) or not value:
            raise CalibrationAnalysisError("catalog run lacks archive_path")
        path = Path(value)
        if not path.is_absolute():
            path = catalog_path.parent / path
        paths.append(path.resolve())
    if len(paths) != len(set(paths)):
        raise CalibrationAnalysisError("catalog contains duplicate archive paths")
    return tuple(paths)


def analyze_calibration_catalog(
    *, catalog_path: Path, bootstrap_resamples: int, bootstrap_seed: int
) -> dict[str, object]:
    catalog_path = catalog_path.resolve()
    catalog = _object(json.loads(catalog_path.read_text()), "Calibration catalog")
    materialized = [
        materialize_calibration_archive(path) for path in _catalog_archives(catalog, catalog_path)
    ]
    records = [row["record"] for row in materialized]
    analysis = run_frozen_calibration_analysis(
        records,
        bootstrap_resamples=bootstrap_resamples,
        bootstrap_seed=bootstrap_seed,
    )
    payload = {
        "schema_version": "phase5.calibration_archive_analysis.v1",
        "status": "CALIBRATION_ANALYZED_EXECUTION_NOT_AUTHORIZED",
        "catalog_file_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
        "catalog_git_sha": catalog.get("git_sha"),
        "archive_count": len(materialized),
        "archived_evidence_validation_count": sum(
            row["evidence_validation_source"] == "ARCHIVED" for row in materialized
        ),
        "recomputed_legacy_evidence_validation_count": sum(
            row["evidence_validation_source"] == "RECOMPUTED_FOR_LEGACY_ARCHIVE"
            for row in materialized
        ),
        "records": records,
        "run_details": [row["detail"] for row in materialized],
        "analysis": analysis,
        "formal_execution_authorized": False,
    }
    return {**payload, "archive_analysis_sha256": canonical_sha256(payload)}
