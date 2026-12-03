"""Formal-First contracts for the Phase 5 dual-stratum Formal Campaign.

The v3 contract deliberately leaves the historical SWE Calibration outside the
new execution matrix and never materializes a BFCL Calibration run.  An actual
Formal plan is only materialized after M4's byte-exact SAP v1.1 identity has
been inserted into the protocol and M1 has frozen that protocol.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import jsonschema

from kvopt.profiling.phase5_formal_analysis import SYSTEM_IDS

from .phase5_campaign_plan import balanced_latin_square
from .phase5_dual_stratum_protocol import (
    BFCL_FORMAL_GROUPS,
    HYPOTHESIS_TIERS,
    STRATA,
    analyze_dual_stratum_formal_groups,
)
from .phase5_replay import canonical_sha256

FORMAL_FIRST_SAP_VERSION = "phase5.dual-stratum-sap.v1.1"
FORMAL_FIRST_PLAN_SCHEMA = "phase5.dual_stratum_formal_first_campaign_plan.v3"
SWE_FORMAL_GROUPS = tuple(f"SWE_G{index:02d}" for index in range(5, 13))
FORMAL_GROUPS = {
    "SWE_BENCH": SWE_FORMAL_GROUPS,
    "BFCL_DERIVED_CONTROLLED_TIMING": BFCL_FORMAL_GROUPS,
}


class FormalFirstProtocolError(ValueError):
    """Raised when a Formal-First contract is incomplete or inconsistent."""


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FormalFirstProtocolError(f"{path} must contain a JSON object")
    return value


def validate_formal_first_protocol(
    protocol_path: Path,
    schema_path: Path,
    *,
    sap_path: Path | None = None,
) -> dict[str, Any]:
    """Validate the 192-run design without converting it into authority."""

    protocol = _load_object(protocol_path)
    schema = _load_object(schema_path)
    jsonschema.Draft202012Validator.check_schema(schema)
    errors = sorted(
        jsonschema.Draft202012Validator(schema).iter_errors(protocol),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        raise FormalFirstProtocolError(
            "protocol schema validation failed: "
            + "; ".join(error.message for error in errors[:5])
        )
    if protocol["systems"] != list(SYSTEM_IDS):
        raise FormalFirstProtocolError("six-system order differs from the frozen runtime")
    strata = {row["id"]: row for row in protocol["strata"]}
    if set(strata) != set(STRATA):
        raise FormalFirstProtocolError("protocol must contain the two frozen strata")
    for stratum, expected_groups in FORMAL_GROUPS.items():
        if tuple(strata[stratum]["formal_group_ids"]) != expected_groups:
            raise FormalFirstProtocolError(f"{stratum} Formal partition was changed")
    campaign = protocol["campaign"]
    if campaign["formal"]["runs"] != 192 or campaign["planned_gpu_runs"] != 192:
        raise FormalFirstProtocolError("Formal-First GPU matrix must contain 192 runs")
    calibration = campaign["calibration"]
    if calibration["new_gpu_runs"] != 0:
        raise FormalFirstProtocolError("Formal-First must not schedule Calibration GPU runs")
    if calibration["swe_historical_runs"] != 72:
        raise FormalFirstProtocolError("historical SWE Calibration count must remain 72")
    if calibration["bfcl_status"] != "CANCELLED_NOT_EXECUTED":
        raise FormalFirstProtocolError("BFCL Calibration must remain cancelled")
    provenance = protocol["historical_calibration_provenance"]
    if provenance["retroactively_relabelled_as_sap_v1_1"] is not False:
        raise FormalFirstProtocolError("historical SWE Calibration was retroactively relabelled")
    if provenance["swe_variance_substitutes_for_bfcl"] is not False:
        raise FormalFirstProtocolError("SWE variance cannot substitute for BFCL variance")
    if protocol["execution_authorized"] is not False:
        raise FormalFirstProtocolError("protocol document cannot authorize GPU execution")

    binding = protocol["statistical_binding"]
    if binding["sap_version"] != FORMAL_FIRST_SAP_VERSION:
        raise FormalFirstProtocolError("protocol is not bound to SAP v1.1")
    binding_status = binding["status"]
    sap_sha256 = binding.get("sap_sha256")
    if binding_status == "AWAITING_M4_SAP_V1_1":
        if sap_sha256 is not None or sap_path is not None:
            raise FormalFirstProtocolError("pending SAP binding must not claim a digest")
        validation_status = "PASS_ENGINEERING_CANDIDATE_AWAITING_M4_SAP_V1_1"
    elif binding_status == "FINAL_M4_BINDING":
        if not isinstance(sap_sha256, str) or len(sap_sha256) != 64:
            raise FormalFirstProtocolError("final SAP binding requires SHA-256")
        try:
            bytes.fromhex(sap_sha256)
        except ValueError as error:
            raise FormalFirstProtocolError("final SAP digest is not hexadecimal") from error
        if sap_path is None:
            raise FormalFirstProtocolError("final SAP binding requires byte-exact SAP input")
        if hashlib.sha256(sap_path.read_bytes()).hexdigest() != sap_sha256:
            raise FormalFirstProtocolError("SAP v1.1 byte identity mismatch")
        validation_status = "PASS_FINAL_M4_BINDING_GPU_NOT_AUTHORIZED"
    else:
        raise FormalFirstProtocolError("unknown SAP binding status")
    return {
        "protocol": protocol,
        "protocol_sha256": hashlib.sha256(protocol_path.read_bytes()).hexdigest(),
        "schema_sha256": hashlib.sha256(schema_path.read_bytes()).hexdigest(),
        "sap_sha256": sap_sha256,
        "status": validation_status,
    }


def materialize_formal_first_campaign_plan(
    *,
    protocol: Mapping[str, Any],
    workload_seal_sha256_by_group: Mapping[str, str],
    arrival_sha256_by_group: Mapping[str, str],
    protocol_sha256: str,
) -> dict[str, object]:
    """Materialize exactly 192 Formal runs; never a Calibration dispatcher."""

    binding = protocol.get("statistical_binding")
    if not isinstance(binding, Mapping) or binding.get("status") != "FINAL_M4_BINDING":
        raise FormalFirstProtocolError("Formal plan requires final M4 SAP v1.1 binding")
    sap_sha256 = binding.get("sap_sha256")
    if not isinstance(sap_sha256, str) or len(sap_sha256) != 64:
        raise FormalFirstProtocolError("Formal plan requires SAP v1.1 SHA-256")
    groups = {group for values in FORMAL_GROUPS.values() for group in values}
    if set(workload_seal_sha256_by_group) != groups:
        raise FormalFirstProtocolError("workload Seal set differs from Formal Groups")
    if set(arrival_sha256_by_group) != groups:
        raise FormalFirstProtocolError("arrival set differs from Formal Groups")
    square = balanced_latin_square()
    runs: list[dict[str, object]] = []
    cell_index = 0
    for stratum in STRATA:
        for group_id in FORMAL_GROUPS[stratum]:
            for repeat in (1, 2):
                order: Sequence[str] = square[cell_index % len(square)]
                cell_index += 1
                for position, system_id in enumerate(order):
                    runs.append(
                        {
                            "run_id": f"phase5-formal-{stratum.lower()}-{group_id}-r{repeat}-{system_id.lower()}",
                            "phase": "FORMAL",
                            "analysis_role": "EVALUATION" if stratum == STRATA[1] else "FORMAL",
                            "sap_version": FORMAL_FIRST_SAP_VERSION,
                            "sap_sha256": sap_sha256,
                            "stratum": stratum,
                            "group_id": group_id,
                            "repeat_index": repeat,
                            "system_id": system_id,
                            "execution_order_index": position,
                            "workload_seal_sha256": workload_seal_sha256_by_group[group_id],
                            "arrival_realization_sha256": arrival_sha256_by_group[group_id],
                            "right_censoring_status": (
                                "OBSERVED_TURNS_NO_IMPUTATION"
                                if stratum == "SWE_BENCH"
                                else "CONTROLLED_SYNTHETIC_NOT_NATURAL_TERMINATION"
                            ),
                        }
                    )
    if len(runs) != 192 or len({row["run_id"] for row in runs}) != 192:
        raise FormalFirstProtocolError("Formal-First matrix is not exactly 192 unique runs")
    payload = {
        "schema_version": FORMAL_FIRST_PLAN_SCHEMA,
        "phase": "FORMAL",
        "protocol_sha256": protocol_sha256,
        "sap_version": FORMAL_FIRST_SAP_VERSION,
        "sap_sha256": sap_sha256,
        "calibration_execution_dependency": "NONE_FORMAL_FIRST",
        "historical_swe_calibration_role": "PROVENANCE_ONLY_NOT_EXECUTION_GATE",
        "bfcl_calibration_status": "CANCELLED_NOT_EXECUTED",
        "systems": list(SYSTEM_IDS),
        "strata": list(STRATA),
        "groups_per_stratum": 8,
        "repeats": 2,
        "run_count": 192,
        "runs": runs,
        "execution_authorized": False,
    }
    return {**payload, "plan_sha256": canonical_sha256(payload)}


def project_formal_first_gpu_budget(
    seconds_per_run_by_stratum_system: Mapping[str, Mapping[str, float]],
    *,
    reserve_fraction: float = 0.10,
) -> dict[str, object]:
    """Project the 192-run budget without adding cancelled Calibration work."""

    if not 0.0 <= reserve_fraction <= 0.50:
        raise FormalFirstProtocolError("reserve_fraction must be between 0 and 0.50")
    by_stratum: dict[str, float] = {}
    for stratum in STRATA:
        rows = seconds_per_run_by_stratum_system.get(stratum)
        if not isinstance(rows, Mapping) or set(rows) != set(SYSTEM_IDS):
            raise FormalFirstProtocolError(f"{stratum} budget lacks six systems")
        seconds = 0.0
        for system_id in SYSTEM_IDS:
            value = rows[system_id]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise FormalFirstProtocolError("per-run budget must be positive")
            seconds += 16 * float(value)
        by_stratum[stratum] = seconds / 3600.0
    base = sum(by_stratum.values())
    return {
        "schema_version": "phase5.formal_first_gpu_budget.v1",
        "formal_runs": 192,
        "new_calibration_gpu_runs": 0,
        "historical_swe_calibration_runs_not_reexecuted": 72,
        "base_gpu_hours_by_stratum": by_stratum,
        "base_gpu_hours": base,
        "reserve_fraction": reserve_fraction,
        "requested_gpu_hours": base * (1.0 + reserve_fraction),
        "execution_authorized": False,
    }


def analyze_formal_first_groups(
    rows: Sequence[Mapping[str, object]],
    *,
    sap_sha256: str,
    bootstrap_resamples: int = 10_000,
    bootstrap_seed: int = 20_261_201,
) -> dict[str, object]:
    """Evaluate Formal data without using Calibration power as a data gate.

    The inherited v1 engine supplies the frozen paired tests, multiplicity,
    sign-flip sensitivity, bootstrap intervals and interactions.  This wrapper
    changes only the Formal-First power boundary and output identity.  It does
    not claim prospective BFCL power and it never substitutes SWE variance.
    """

    if not isinstance(sap_sha256, str) or len(sap_sha256) != 64:
        raise FormalFirstProtocolError("Formal analysis requires SAP v1.1 SHA-256")
    try:
        bytes.fromhex(sap_sha256)
    except ValueError as error:
        raise FormalFirstProtocolError("SAP v1.1 digest is not hexadecimal") from error
    legacy = analyze_dual_stratum_formal_groups(
        rows,
        calibration_report=None,
        bootstrap_resamples=bootstrap_resamples,
        bootstrap_seed=bootstrap_seed,
    )
    primary_family_complete = bool(legacy["primary_family_complete"])
    for stratum in STRATA:
        output = legacy["strata"][stratum]
        primary = output["contrasts"]["A3_vs_A0"]
        supported = bool(
            primary_family_complete
            and primary.get("status") == "PASS"
            and primary.get("mean_difference", 0.0) < 0.0
            and primary.get("bootstrap_ci95", [0.0, 0.0])[1] < 0.0
            and primary.get("adjusted_pvalue", 1.0) < 0.05
            and primary.get("paired_t", {}).get("status") == "PASS"
        )
        primary.update(
            {
                "power_condition_met": None,
                "prospective_power_status": (
                    "HISTORICAL_SWE_CALIBRATION_RETAINED_NOT_V1_1_GATE"
                    if stratum == "SWE_BENCH"
                    else "NOT_ESTABLISHED_NO_BFCL_GPU_CALIBRATION"
                ),
                "primary_supported": supported,
                "claim_status": "PRIMARY_SUPPORTED" if supported else "PRIMARY_NOT_CONFIRMED",
            }
        )
        output["primary_supported"] = supported
        output["claim_status"] = primary["claim_status"]
        for contrast_id in HYPOTHESIS_TIERS["SECONDARY"]:
            secondary = output["contrasts"][contrast_id]
            secondary["claim_status"] = (
                "SECONDARY_SUPPORTED"
                if supported
                and secondary.get("mean_difference", 0.0) < 0.0
                and secondary.get("adjusted_pvalue", 1.0) < 0.05
                else "DESCRIPTIVE_ONLY_PRIMARY_GATE_NOT_MET"
                if not supported
                else "SECONDARY_NOT_CONFIRMED"
            )
    legacy.update(
        {
            "schema_version": "phase5.dual_stratum_formal_first_analysis.v3",
            "status": "PASS_FORMAL_FIRST_SAP_V1_1_BOUND",
            "sap_version": FORMAL_FIRST_SAP_VERSION,
            "sap_sha256": sap_sha256,
            "calibration_power_gate_applied": False,
            "historical_swe_calibration_relabelled": False,
            "swe_variance_used_for_bfcl": False,
            "bfcl_prior_80_percent_power_guarantee": False,
            "post_hoc_power_claim_emitted": False,
            "confirmatory_decisions_emitted": primary_family_complete,
            "sap_binding": "FORMAL_FIRST_V1_1",
        }
    )
    return legacy
