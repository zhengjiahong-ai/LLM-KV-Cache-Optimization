from __future__ import annotations

import json
from pathlib import Path

import pytest

from kvopt.workload.phase5_formal_inputs import FormalInputError, _bfcl_groups
from kvopt.workload.phase5_replay import canonical_sha256


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def test_bfcl_formal_inputs_bind_primary_sessions_tokens_and_timers(tmp_path: Path) -> None:
    programs = []
    token_identities = {}
    for index in range(4):
        record_id = f"record-{index}"
        program_id = f"program-{index}"
        request_ids = [f"request-{index}-1", f"request-{index}-2"]
        session = {
            "schema_version": "phase5.bfcl_derived_session.v1",
            "requests": [{"request_id": request_id} for request_id in request_ids],
        }
        schedule = {
            "schema_version": "phase5.bfcl_synthetic_tool_gap_schedule.v1",
            "gap_seconds_by_preceding_request_id": {request_ids[0]: 1.0},
        }
        tokens = []
        for ordinal, request_id in enumerate(request_ids, 1):
            token_ids = [index + 1, ordinal]
            token_sha = canonical_sha256(token_ids)
            tokens.append(
                {
                    "request_id": request_id,
                    "token_ids": token_ids,
                    "token_ids_sha256": token_sha,
                }
            )
            token_identities[request_id] = {"token_ids_sha256": token_sha}
        root = tmp_path / "sessions" / record_id
        _write(root / "derived-session.json", session)
        _write(root / "synthetic-tool-gap-schedule.json", schedule)
        _write(root / "derived-token-materialization.json", tokens)
        programs.append(
            {
                "program_identity": program_id,
                "primary_session": {
                    "archive_record_id": record_id,
                    "derived_session_sha256": canonical_sha256(session),
                    "synthetic_tool_gap_schedule_sha256": canonical_sha256(schedule),
                },
                "paired_mode_alternative": None,
            }
        )
    group = {
        "group_id": "BFCL_DERIVED_G04",
        "child_group_content_sha256": "a" * 64,
        "programs": programs,
    }
    result = _bfcl_groups(
        child={"groups": [group]},
        evidence_root=tmp_path,
        parent_seal={"request_token_identities": token_identities},
    )
    assert len(result) == 1
    assert result[0]["program_start_rule"] == "ALL_FOUR_PRIMARY_SESSIONS_AT_ZERO"
    assert len(result[0]["request_inputs"]) == 8
    assert len(result[0]["controller_timers"]) == 4
    assert result[0]["logical_arrival_seconds_by_request"]["request-0-1"] == 0.0
    assert result[0]["logical_arrival_seconds_by_request"]["request-0-2"] == 1.0

    token_identities["request-0-1"] = {"token_ids_sha256": "0" * 64}
    with pytest.raises(FormalInputError, match="Token identity mismatch"):
        _bfcl_groups(
            child={"groups": [group]},
            evidence_root=tmp_path,
            parent_seal={"request_token_identities": token_identities},
        )
