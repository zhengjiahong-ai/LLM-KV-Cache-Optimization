"""Materialize the exact private replay inputs for the 192-Run Formal campaign."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path

from .phase5_replay import canonical_sha256
from .phase5_system_runtime import SYSTEM_RUNTIME_CONTRACTS


class FormalInputError(ValueError):
    """Private evidence does not match the frozen Formal population."""


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _object(path: Path) -> dict[str, object]:
    value = _load(path)
    if not isinstance(value, dict):
        raise FormalInputError(f"{path} must contain an object")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(value: object, label: str) -> list[Mapping[str, object]]:
    if not isinstance(value, list) or any(not isinstance(row, Mapping) for row in value):
        raise FormalInputError(f"{label} must be an array of objects")
    return list(value)


def _find_session(roots: Sequence[Path], session_id: str, filename: str) -> Path:
    matches = [root / "sessions" / session_id / filename for root in roots]
    matches = [path for path in matches if path.is_file()]
    if len(matches) != 1:
        raise FormalInputError(f"{session_id} {filename} must resolve exactly once")
    return matches[0]


def _policies() -> dict[str, str]:
    return {key: str(value["policy_id"]) for key, value in SYSTEM_RUNTIME_CONTRACTS.items()}


def _swe_groups(
    *,
    child: Mapping[str, object],
    arrivals: Mapping[str, object],
    inventory: Mapping[str, object],
    evidence_roots: Sequence[Path],
    token_root: Path,
) -> list[dict[str, object]]:
    inventory_rows = _rows(inventory.get("existing_qualified_programs"), "existing Programs")
    inventory_rows += _rows(inventory.get("fresh_qualified_programs"), "fresh Programs")
    by_session = {str(row["session_id"]): row for row in inventory_rows}
    rematerialization_summary = _object(token_root / "collection-summary.json")
    rematerialized = {
        str(row["session_id"]): row
        for row in _rows(rematerialization_summary.get("sessions"), "rematerialized Sessions")
    }
    if rematerialization_summary.get("status") != "PASS" or len(rematerialized) != 48:
        raise FormalInputError("SWE rematerialization root is not the accepted 48-Session set")
    arrival_by_group = {
        str(row["group_id"]): row for row in _rows(arrivals.get("groups"), "SWE arrivals")
    }
    output = []
    for group in _rows(child.get("groups"), "SWE Formal Groups"):
        group_id = str(group["group_id"])
        members = _rows(group.get("members"), f"{group_id} members")
        schedule = arrival_by_group.get(group_id)
        if len(members) != 4 or schedule is None:
            raise FormalInputError(f"{group_id} is not a complete four-Program Group")
        starts = _rows(schedule.get("starts"), f"{group_id} starts")
        if [row["program_id"] for row in members] != [row["program_id"] for row in starts]:
            raise FormalInputError(f"{group_id} membership/arrival order differs")
        requests: list[dict[str, object]] = []
        arrivals_by_request: dict[str, float] = {}
        timers: list[dict[str, object]] = []
        enqueue: list[str] = []
        order_keys: dict[str, tuple[float, str, int, str]] = {}
        for member, start in zip(members, starts, strict=True):
            session_id = str(member["session_id"])
            program_id = str(member["program_id"])
            source = by_session.get(session_id)
            if source is None:
                raise FormalInputError(f"{session_id} is absent from the accepted inventory")
            for field in ("program_id", "source_trace_sha256", "qualification_sha256"):
                if member.get(field) != source.get(field):
                    raise FormalInputError(f"{session_id} differs from inventory: {field}")
            trace_path = _find_session(evidence_roots, session_id, "normalized-trace.json")
            token_path = token_root / "sessions" / session_id / "token-materialization.json"
            rematerialized_row = rematerialized.get(session_id)
            if _sha(trace_path) != source.get("normalized_trace_file_sha256"):
                raise FormalInputError(f"{session_id} Normalized Trace hash mismatch")
            if (
                rematerialized_row is None
                or rematerialized_row.get("prior_token_materialization_file_sha256")
                != member.get("token_materialization_file_sha256")
                or not token_path.is_file()
                or _sha(token_path)
                != rematerialized_row.get("token_materialization_file_sha256")
            ):
                raise FormalInputError(f"{session_id} Token Materialization hash mismatch")
            trace = _object(trace_path)
            token_rows = _rows(_load(token_path), f"{session_id} tokens")
            tokens = {str(row["request_id"]): row for row in token_rows}
            turns = _rows(trace.get("turns"), f"{session_id} Turns")
            if [str(row["request_id"]) for row in turns] != list(tokens):
                raise FormalInputError(f"{session_id} Turn/Token order differs")
            base_submit = float(turns[0]["submitted_at_seconds"])
            start_offset = float(start["start_offset_seconds"])
            for turn_index, turn in enumerate(turns, 1):
                request_id = str(turn["request_id"])
                token = tokens[request_id]
                token_ids = token.get("token_ids")
                if not isinstance(token_ids, list) or canonical_sha256(token_ids) != token.get(
                    "token_ids_sha256"
                ):
                    raise FormalInputError(f"{request_id} Token IDs are invalid")
                logical = start_offset + float(turn["submitted_at_seconds"]) - base_submit
                arrivals_by_request[request_id] = logical
                order_keys[request_id] = (logical, program_id, turn_index, request_id)
                requests.append(
                    {
                        "request_id": request_id,
                        "program_id": program_id,
                        "session_id": session_id,
                        "source_trace_sha256": member["source_trace_sha256"],
                        "token_ids": token_ids,
                        "token_ids_sha256": token["token_ids_sha256"],
                    }
                )
            for current, successor in pairwise(turns):
                predecessor_id = str(current["request_id"])
                successor_id = str(successor["request_id"])
                gap = float(successor["submitted_at_seconds"]) - float(
                    current["completed_at_seconds"]
                )
                if gap < 0:
                    raise FormalInputError(f"{session_id} contains a negative Tool Gap")
                timers.append(
                    {
                        "candidate_id": program_id,
                        "chain_id": f"{predecessor_id}->{successor_id}",
                        "program_id": program_id,
                        "session_id": session_id,
                        "predecessor_request_id": predecessor_id,
                        "successor_request_id": successor_id,
                        "arm_boundary": "OBSERVED_PREDECESSOR_TERMINAL",
                        "timeout_seconds": gap,
                        "successor_logical_arrival_seconds": arrivals_by_request[successor_id],
                        "engine_core_command": "CONTROLLER_ARM_TIMER",
                        "future_content_available": False,
                        "future_reuse_outcome_available": False,
                    }
                )
        enqueue = sorted(order_keys, key=order_keys.__getitem__)
        request_by_id = {str(row["request_id"]): row for row in requests}
        requests = [request_by_id[request_id] for request_id in enqueue]
        output.append(
            {
                "group_id": group_id,
                "stratum": "SWE_BENCH",
                "workload_seal_sha256": group["group_content_sha256"],
                "arrival_realization_sha256": schedule["schedule_sha256"],
                "policy_id_by_system": _policies(),
                "request_inputs": requests,
                "expected_native_enqueue_order": enqueue,
                "logical_arrival_seconds_by_request": arrivals_by_request,
                "controller_timers": timers,
                "program_start_rule": "FROZEN_POISSON_MANIFEST",
            }
        )
    return output


def _bfcl_groups(
    *, child: Mapping[str, object], evidence_root: Path, parent_seal: Mapping[str, object]
) -> list[dict[str, object]]:
    token_identities = parent_seal.get("request_token_identities")
    if not isinstance(token_identities, Mapping):
        raise FormalInputError("BFCL Parent Seal lacks Token identities")
    output = []
    for group in _rows(child.get("groups"), "BFCL Evaluation Groups"):
        group_id = str(group["group_id"])
        programs = _rows(group.get("programs"), f"{group_id} Programs")
        requests: list[dict[str, object]] = []
        arrivals: dict[str, float] = {}
        timers: list[dict[str, object]] = []
        enqueue: list[str] = []
        order_keys: dict[str, tuple[float, str, int, str]] = {}
        if len(programs) != 4:
            raise FormalInputError(f"{group_id} must contain four Programs")
        for program in programs:
            identity = str(program["program_identity"])
            primary = program.get("primary_session")
            if not isinstance(primary, Mapping):
                raise FormalInputError(f"{identity} lacks its Primary Session")
            record_id = str(primary["archive_record_id"])
            root = evidence_root / "sessions" / record_id
            session = _object(root / "derived-session.json")
            schedule = _object(root / "synthetic-tool-gap-schedule.json")
            token_rows = _rows(_load(root / "derived-token-materialization.json"), record_id)
            if canonical_sha256(session) != primary.get("derived_session_sha256") or canonical_sha256(
                schedule
            ) != primary.get("synthetic_tool_gap_schedule_sha256"):
                raise FormalInputError(f"{record_id} Session/Schedule hash mismatch")
            session_requests = _rows(session.get("requests"), f"{record_id} requests")
            tokens = {str(row["request_id"]): row for row in token_rows}
            request_ids = [str(row["request_id"]) for row in session_requests]
            if request_ids != list(tokens):
                raise FormalInputError(f"{record_id} Request/Token order differs")
            gaps = schedule.get("gap_seconds_by_preceding_request_id")
            if not isinstance(gaps, Mapping) or set(gaps) != set(request_ids[:-1]):
                raise FormalInputError(f"{record_id} Tool Gap coverage differs")
            logical = 0.0
            for request_index, request_id in enumerate(request_ids, 1):
                token = tokens[request_id]
                token_ids = token.get("token_ids")
                expected = token_identities.get(request_id)
                if (
                    not isinstance(token_ids, list)
                    or not isinstance(expected, Mapping)
                    or canonical_sha256(token_ids) != token.get("token_ids_sha256")
                    or token.get("token_ids_sha256") != expected.get("token_ids_sha256")
                ):
                    raise FormalInputError(f"{request_id} Token identity mismatch")
                arrivals[request_id] = logical
                order_keys[request_id] = (logical, identity, request_index, request_id)
                requests.append(
                    {
                        "request_id": request_id,
                        "program_id": identity,
                        "session_id": record_id,
                        "source_trace_sha256": primary["derived_session_sha256"],
                        "token_ids": token_ids,
                        "token_ids_sha256": token["token_ids_sha256"],
                    }
                )
                if request_id in gaps:
                    logical += float(gaps[request_id])
            for predecessor_id, successor_id in pairwise(request_ids):
                timers.append(
                    {
                        "candidate_id": identity,
                        "chain_id": f"{predecessor_id}->{successor_id}",
                        "program_id": identity,
                        "session_id": record_id,
                        "predecessor_request_id": predecessor_id,
                        "successor_request_id": successor_id,
                        "arm_boundary": "OBSERVED_PREDECESSOR_TERMINAL",
                        "timeout_seconds": float(gaps[predecessor_id]),
                        "successor_logical_arrival_seconds": arrivals[successor_id],
                        "engine_core_command": "CONTROLLER_ARM_TIMER",
                        "future_content_available": False,
                        "future_reuse_outcome_available": False,
                    }
                )
        enqueue = sorted(order_keys, key=order_keys.__getitem__)
        request_by_id = {str(row["request_id"]): row for row in requests}
        requests = [request_by_id[request_id] for request_id in enqueue]
        arrival_payload = {
            "group_id": group_id,
            "timing_semantics": "DETERMINISTIC_CONSTANT_1S_V1",
            "programs": [
                {
                    "program_identity": row["program_identity"],
                    "primary_schedule_sha256": row["primary_session"][
                        "synthetic_tool_gap_schedule_sha256"
                    ],
                    "paired_schedule_sha256": (
                        None
                        if row.get("paired_mode_alternative") is None
                        else row["paired_mode_alternative"][
                            "synthetic_tool_gap_schedule_sha256"
                        ]
                    ),
                }
                for row in programs
            ],
        }
        output.append(
            {
                "group_id": group_id,
                "stratum": "BFCL_DERIVED_CONTROLLED_TIMING",
                "workload_seal_sha256": group["child_group_content_sha256"],
                "arrival_realization_sha256": canonical_sha256(arrival_payload),
                "policy_id_by_system": _policies(),
                "request_inputs": requests,
                "expected_native_enqueue_order": enqueue,
                "logical_arrival_seconds_by_request": arrivals,
                "controller_timers": timers,
                "program_start_rule": "ALL_FOUR_PRIMARY_SESSIONS_AT_ZERO",
                "timing_semantics": "DETERMINISTIC_CONSTANT_1S_V1_CONTROLLED_TIMING",
            }
        )
    return output


def materialize_formal_input_index(
    *,
    swe_child: Mapping[str, object],
    swe_arrivals: Mapping[str, object],
    swe_inventory: Mapping[str, object],
    swe_evidence_roots: Sequence[Path],
    swe_token_root: Path,
    bfcl_child: Mapping[str, object],
    bfcl_evidence_root: Path,
    bfcl_parent_seal: Mapping[str, object],
) -> dict[str, object]:
    """Create one immutable 16-Group replay index without reading outcomes."""

    groups = _swe_groups(
        child=swe_child,
        arrivals=swe_arrivals,
        inventory=swe_inventory,
        evidence_roots=swe_evidence_roots,
        token_root=swe_token_root,
    ) + _bfcl_groups(
        child=bfcl_child,
        evidence_root=bfcl_evidence_root,
        parent_seal=bfcl_parent_seal,
    )
    if len(groups) != 16 or len({row["group_id"] for row in groups}) != 16:
        raise FormalInputError("Formal input index must contain 16 unique Groups")
    payload = {
        "schema_version": "phase5.formal_first_input_index.v1",
        "status": "PASS",
        "group_count": 16,
        "groups": groups,
        "private_evidence_in_public_archive": False,
        "outcome_fields_read": False,
    }
    return {**payload, "input_index_sha256": canonical_sha256(payload)}
