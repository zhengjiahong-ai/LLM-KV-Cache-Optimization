from __future__ import annotations

import json
import tarfile
from pathlib import Path

from kvopt.workload.phase5_formal_a0_baseline_audit import (
    _source_audit,
    audit_formal_a0_baseline,
)


SYSTEMS = (
    "NATIVE",
    "CONTINUUM_OFFICIAL",
    "CONTINUUM_ADAPTED",
    "A1_ORIGINAL",
    "A3_SUFFIX",
    "DVA_ER_V1",
)


def _archive(path: Path, *, index: int, system_id: str) -> None:
    root = path.parent / f"run-{index}"
    root.mkdir()
    project = system_id in {
        "CONTINUUM_ADAPTED",
        "A1_ORIGINAL",
        "A3_SUFFIX",
        "DVA_ER_V1",
    }
    values = {
        "run-contract.json": {"system_id": system_id},
        "preflight.json": {
            "runtime_installation": {
                "mode": (
                    "PHASE5_SWE_CALIBRATION"
                    if system_id != "CONTINUUM_OFFICIAL"
                    else "CONTINUUM_OFFICIAL_OBSERVATION"
                )
            }
        },
        "native-evidence.json": (
            [
                {
                    "event_index": 0,
                    "event_type": "FORCED_RELEASE_DECISION",
                    "payload": {
                        "candidates": [
                            {
                                "ttl_seconds": 30.0,
                                "ttl_history_mode": "cold_start",
                                "next_tool_type": None,
                                "queue_delay_t_seconds": 0.0,
                                "eta": 1.0,
                                "prefill_reload_seconds": 0.01,
                            }
                        ]
                    },
                }
            ]
            if project
            else []
        ),
    }
    for name, value in values.items():
        (root / name).write_text(json.dumps(value), encoding="utf-8")
    with tarfile.open(path, "w:gz") as archive:
        for name in values:
            archive.add(root / name, arcname=f"run-{index}/{name}")


def test_source_audit_detects_fixed_cold_start_and_native_project_scheduler() -> None:
    result = _source_audit()
    assert result["terminal_path_calls_dynamic_ttl_estimator"] is False
    assert result["terminal_path_constructs_ttl_decision_directly"] is True
    assert result["terminal_path_fixed_ttl_seconds"] is True
    assert result["project_engine_requests_native_scheduler"] is True
    assert result["official_engine_requests_continuum_scheduler"] is True


def test_audit_confirms_project_foundation_gap_from_canonical_array_catalog(
    tmp_path: Path,
) -> None:
    runs = []
    for index in range(192):
        system = SYSTEMS[index % len(SYSTEMS)]
        path = tmp_path / f"run-{index}.tar.gz"
        _archive(path, index=index, system_id=system)
        runs.append({"archive_path": str(path)})
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(runs), encoding="utf-8")

    result = audit_formal_a0_baseline(catalog)

    assert result["status"] == "PASS_BASELINE_IMPLEMENTATION_GAP_CONFIRMED"
    assert result["project_run_count"] == 128
    assert result["project_candidate_count"] == 128
    assert result["research_interpretation"] == {
        "actual_a0_identity": "RETENTION_AWARE_CACHE_ONLY_WITH_FIXED_COLD_START_INPUTS",
        "dynamic_ttl_connected": False,
        "history_connected": False,
        "prefill_profile_connected": False,
        "program_aware_scheduler_connected": False,
        "official_vs_a0_is_algorithm_only_comparison": False,
        "a1_a3_dva_share_affected_foundation": True,
    }


def test_audit_accepts_legacy_object_catalog(tmp_path: Path) -> None:
    runs = []
    for index in range(192):
        system = SYSTEMS[index % len(SYSTEMS)]
        path = tmp_path / f"run-{index}.tar.gz"
        _archive(path, index=index, system_id=system)
        runs.append({"archive_path": str(path)})
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"runs": runs}), encoding="utf-8")

    result = audit_formal_a0_baseline(catalog)

    assert result["status"] == "PASS_BASELINE_IMPLEMENTATION_GAP_CONFIRMED"
