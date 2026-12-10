"""Read-only audit of the Continuum baseline used by Phase 5 Formal.

This module deliberately does not repair the runtime.  It binds the source
path used by the accepted Formal runner to evidence already present in the
192 run archives and reports any mismatch with the protocol description.
"""

from __future__ import annotations

import inspect
import json
import tarfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from .phase5_calibration_runner import create_calibration_asyncllm
from .phase5_replay import canonical_sha256
from .phase5e_production_integration import Phase5EProductionIntegration

PROJECT_SYSTEMS = {
    "CONTINUUM_ADAPTED",
    "A1_ORIGINAL",
    "A3_SUFFIX",
    "DVA_ER_V1",
}


class Phase5FormalA0BaselineAuditError(RuntimeError):
    """The accepted corpus cannot support the requested baseline audit."""


def _member(archive: tarfile.TarFile, name: str) -> object:
    matches = [member for member in archive.getmembers() if Path(member.name).name == name]
    if len(matches) != 1:
        raise Phase5FormalA0BaselineAuditError(
            f"archive does not contain exactly one {name}"
        )
    handle = archive.extractfile(matches[0])
    if handle is None:
        raise Phase5FormalA0BaselineAuditError(f"archive member {name} is unreadable")
    return json.loads(handle.read())


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise Phase5FormalA0BaselineAuditError(f"{label} must be an object")
    return value


def _catalog_paths(catalog_path: Path) -> tuple[Path, ...]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if isinstance(catalog, list):
        runs = catalog
    elif isinstance(catalog, Mapping):
        runs = catalog.get("runs")
    else:
        runs = None
    if not isinstance(runs, list) or len(runs) != 192:
        raise Phase5FormalA0BaselineAuditError("Formal catalog must contain 192 runs")
    paths: list[Path] = []
    for source in runs:
        row = _mapping(source, "catalog run")
        raw = row.get("archive_path")
        if not isinstance(raw, str) or not raw:
            raise Phase5FormalA0BaselineAuditError("catalog run lacks archive_path")
        path = Path(raw)
        paths.append((catalog_path.parent / path if not path.is_absolute() else path).resolve())
    if len(set(paths)) != 192:
        raise Phase5FormalA0BaselineAuditError("Formal catalog archive paths are not unique")
    return tuple(paths)


def _source_audit() -> dict[str, object]:
    terminal_source = inspect.getsource(
        Phase5EProductionIntegration.observe_terminal_request_snapshot
    )
    engine_source = inspect.getsource(create_calibration_asyncllm)
    return {
        "formal_runner_reuses_calibration_runtime": True,
        "project_engine_requests_native_scheduler": "scheduling_policy" not in engine_source.split(
            'if system_id == "CONTINUUM_OFFICIAL":', 1
        )[0],
        "official_engine_requests_continuum_scheduler": (
            'engine_options["scheduling_policy"] = "continuum"' in engine_source
        ),
        "terminal_path_calls_dynamic_ttl_estimator": "estimate_ttl(" in terminal_source,
        "terminal_path_constructs_ttl_decision_directly": "TTLDecision(" in terminal_source,
        "terminal_path_fixed_ttl_seconds": "ttl_seconds=_DEFAULT_TTL_SECONDS" in terminal_source,
        "terminal_path_empty_global_history": "global_server_gap_samples_seconds=()"
        in terminal_source,
        "terminal_path_empty_tool_history": "tool_server_gap_samples_seconds=()"
        in terminal_source,
        "terminal_path_tool_type_none": "next_tool_type=None" in terminal_source,
        "terminal_path_queue_delay_zero": "queue_delay_t_seconds=0.0" in terminal_source,
        "terminal_path_eta_one": "eta=1.0" in terminal_source,
        "terminal_path_prefill_reload_001": "prefill_reload_seconds=0.01"
        in terminal_source,
        "terminal_path_cold_start": "history_mode=TTLHistoryMode.COLD_START"
        in terminal_source,
    }


def _candidate_rows(events: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    result: list[Mapping[str, object]] = []
    for event in events:
        if event.get("event_type") != "FORCED_RELEASE_DECISION":
            continue
        payload = event.get("payload")
        candidates = payload.get("candidates") if isinstance(payload, Mapping) else None
        if isinstance(candidates, list):
            result.extend(row for row in candidates if isinstance(row, Mapping))
    return result


def audit_formal_a0_baseline(catalog_path: Path) -> dict[str, object]:
    """Audit source wiring and all accepted Formal archives without mutation."""

    paths = _catalog_paths(catalog_path.resolve())
    run_counts: Counter[str] = Counter()
    runtime_modes: Counter[str] = Counter()
    event_counts: Counter[str] = Counter()
    candidate_values: dict[str, Counter[object]] = {
        name: Counter()
        for name in (
            "ttl_seconds",
            "ttl_history_mode",
            "next_tool_type",
            "queue_delay_t_seconds",
            "eta",
            "prefill_reload_seconds",
        )
    }
    project_candidate_count = 0
    project_run_count = 0
    scheduler_landmark_run_count = 0
    ttl_history_event_run_count = 0
    for path in paths:
        with tarfile.open(path, "r:gz") as archive:
            contract = _mapping(_member(archive, "run-contract.json"), "run contract")
            preflight = _mapping(_member(archive, "preflight.json"), "preflight")
            raw_events = _member(archive, "native-evidence.json")
        if not isinstance(raw_events, list) or not all(
            isinstance(row, Mapping) for row in raw_events
        ):
            raise Phase5FormalA0BaselineAuditError("native evidence must be an event list")
        events = list(raw_events)
        system_id = str(contract.get("system_id"))
        run_counts[system_id] += 1
        installation = preflight.get("runtime_installation")
        if isinstance(installation, Mapping):
            runtime_modes[str(installation.get("mode"))] += 1
        kinds = Counter(str(row.get("event_type")) for row in events)
        event_counts.update(kinds)
        if kinds["NATIVE_SCHEDULER_OBSERVED"]:
            scheduler_landmark_run_count += 1
        if kinds["TTL_HISTORY_INPUT_OBSERVED"]:
            ttl_history_event_run_count += 1
        if system_id not in PROJECT_SYSTEMS:
            continue
        project_run_count += 1
        candidates = _candidate_rows(events)
        project_candidate_count += len(candidates)
        for candidate in candidates:
            for name, values in candidate_values.items():
                value = candidate.get(name)
                values["<MISSING>" if value is None and name != "next_tool_type" else value] += 1

    source = _source_audit()
    fixed_candidate_inputs = {
        "ttl_seconds": set(candidate_values["ttl_seconds"]) <= {30.0, 30},
        "ttl_history_mode": set(candidate_values["ttl_history_mode"]) <= {"cold_start", "COLD_START"},
        "next_tool_type": set(candidate_values["next_tool_type"]) <= {None},
        "queue_delay_t_seconds": set(candidate_values["queue_delay_t_seconds"]) <= {0.0, 0},
        "eta": set(candidate_values["eta"]) <= {1.0, 1},
        "prefill_reload_seconds": set(candidate_values["prefill_reload_seconds"]) <= {0.01},
    }
    gap_confirmed = bool(
        project_run_count == 128
        and source["terminal_path_constructs_ttl_decision_directly"]
        and not source["terminal_path_calls_dynamic_ttl_estimator"]
        and source["project_engine_requests_native_scheduler"]
        and scheduler_landmark_run_count == 0
        and ttl_history_event_run_count == 0
        and project_candidate_count > 0
        and all(fixed_candidate_inputs.values())
    )
    payload: dict[str, object] = {
        "schema_version": "phase5.formal_a0_baseline_audit.v1",
        "status": (
            "PASS_BASELINE_IMPLEMENTATION_GAP_CONFIRMED"
            if gap_confirmed
            else "FAIL_CLOSED_BASELINE_AUDIT_INCONCLUSIVE"
        ),
        "source_archives_modified": False,
        "gpu_execution_performed": False,
        "run_count": len(paths),
        "system_run_counts": dict(sorted(run_counts.items())),
        "project_run_count": project_run_count,
        "project_candidate_count": project_candidate_count,
        "runtime_mode_counts": dict(sorted(runtime_modes.items())),
        "source_path_audit": source,
        "archive_evidence": {
            "scheduler_landmark_run_count": scheduler_landmark_run_count,
            "ttl_history_event_run_count": ttl_history_event_run_count,
            "candidate_input_values": {
                name: {str(key): count for key, count in sorted(values.items(), key=lambda row: str(row[0]))}
                for name, values in candidate_values.items()
            },
            "fixed_candidate_inputs": fixed_candidate_inputs,
            "event_type_counts": dict(sorted(event_counts.items())),
        },
        "research_interpretation": {
            "actual_a0_identity": "RETENTION_AWARE_CACHE_ONLY_WITH_FIXED_COLD_START_INPUTS",
            "dynamic_ttl_connected": False,
            "history_connected": False,
            "prefill_profile_connected": False,
            "program_aware_scheduler_connected": False,
            "official_vs_a0_is_algorithm_only_comparison": False,
            "a1_a3_dva_share_affected_foundation": True,
        },
    }
    return {**payload, "audit_sha256": canonical_sha256(payload)}


def write_formal_a0_baseline_audit(*, catalog_path: Path, output_path: Path) -> dict[str, object]:
    result = audit_formal_a0_baseline(catalog_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

