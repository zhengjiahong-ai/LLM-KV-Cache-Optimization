"""M6 engineering contracts for the Phase 5 dual-stratum campaign.

This module freezes execution shape, identities, output structure and resource
accounting.  It deliberately does not choose the M4-owned inferential method.
GPU execution remains disabled until a byte-exact Statistical Analysis Plan is
bound and M1 freezes the resulting protocol bundle.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import fmean
from typing import Any

import jsonschema

from kvopt.profiling.phase5_formal_analysis import (
    CONTRASTS,
    SYSTEM_IDS,
    analyze_phase5_formal_groups,
)

from .phase5_campaign_plan import balanced_latin_square
from .phase5_replay import canonical_sha256

STRATA = ("SWE_BENCH", "BFCL_DERIVED_CONTROLLED_TIMING")
HYPOTHESIS_TIERS = {
    "PRIMARY": ("A3_vs_A0",),
    "SECONDARY": ("A1_vs_A0", "DVA_vs_A3"),
    "EXPLORATORY": ("DVA_vs_A0", "A1_vs_A3"),
    "SYSTEM_REFERENCE": ("NATIVE_vs_A0", "OFFICIAL_vs_A0"),
}
BFCL_CALIBRATION_GROUPS = (
    "BFCL_DERIVED_G02",
    "BFCL_DERIVED_G10",
    "BFCL_DERIVED_G14",
    "BFCL_DERIVED_G19",
)
BFCL_FORMAL_GROUPS = (
    "BFCL_DERIVED_G04",
    "BFCL_DERIVED_G05",
    "BFCL_DERIVED_G12",
    "BFCL_DERIVED_G13",
    "BFCL_DERIVED_G16",
    "BFCL_DERIVED_G17",
    "BFCL_DERIVED_G21",
    "BFCL_DERIVED_G22",
)


class DualStratumProtocolError(ValueError):
    """Raised when a dual-stratum execution contract fails closed."""


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise DualStratumProtocolError(f"{path} must contain a JSON object")
    return value


def validate_dual_stratum_protocol(
    protocol_path: Path, schema_path: Path
) -> dict[str, Any]:
    """Validate the M6 protocol shape and immutable workload assignments."""

    protocol = _load_object(protocol_path)
    schema = _load_object(schema_path)
    jsonschema.Draft202012Validator.check_schema(schema)
    errors = sorted(
        jsonschema.Draft202012Validator(schema).iter_errors(protocol),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        raise DualStratumProtocolError(
            "protocol schema validation failed: "
            + "; ".join(error.message for error in errors[:5])
        )
    if protocol["systems"] != list(SYSTEM_IDS):
        raise DualStratumProtocolError("six-system order differs from the frozen runtime")
    strata = {row["id"]: row for row in protocol["strata"]}
    if set(strata) != set(STRATA):
        raise DualStratumProtocolError("protocol must contain the two frozen strata")
    bfcl = strata["BFCL_DERIVED_CONTROLLED_TIMING"]
    if tuple(bfcl["calibration_group_ids"]) != BFCL_CALIBRATION_GROUPS:
        raise DualStratumProtocolError("BFCL Calibration partition was changed")
    if tuple(bfcl["formal_group_ids"]) != BFCL_FORMAL_GROUPS:
        raise DualStratumProtocolError("BFCL Evaluation partition was changed")
    for stratum, row in strata.items():
        calibration = tuple(row["calibration_group_ids"])
        formal = tuple(row["formal_group_ids"])
        if set(calibration) & set(formal):
            raise DualStratumProtocolError(f"{stratum} partitions are not disjoint")
    expected_hypotheses = {
        tier.lower(): list(values) for tier, values in HYPOTHESIS_TIERS.items()
    }
    if protocol["hypotheses"] != expected_hypotheses:
        raise DualStratumProtocolError("hypothesis hierarchy differs from M1")
    campaign = protocol["campaign"]
    if (
        campaign["calibration"]["runs"] != 144
        or campaign["formal"]["runs"] != 192
        or campaign["planned_total_runs"] != 336
    ):
        raise DualStratumProtocolError("campaign run budget differs from 144+192")
    if protocol["statistical_binding"]["status"] != "PENDING_M4_FINAL_SAP_HASH":
        raise DualStratumProtocolError("engineering candidate must await M4 SAP binding")
    if protocol["execution_authorized"] is not False:
        raise DualStratumProtocolError("engineering candidate cannot authorize execution")
    return {
        "protocol": protocol,
        "protocol_sha256": hashlib.sha256(protocol_path.read_bytes()).hexdigest(),
        "schema_sha256": hashlib.sha256(schema_path.read_bytes()).hexdigest(),
        "status": "PASS_ENGINEERING_PROTOCOL_GPU_NOT_AUTHORIZED",
    }


def _orders_for(groups: Mapping[str, Sequence[str]], repeats: int) -> dict[str, tuple[str, ...]]:
    square = balanced_latin_square()
    result: dict[str, tuple[str, ...]] = {}
    ordinal = 0
    for stratum in STRATA:
        for group_id in groups[stratum]:
            for repeat in range(1, repeats + 1):
                result[f"{stratum}:{group_id}:r{repeat}"] = square[ordinal % len(square)]
                ordinal += 1
    return result


def materialize_dual_stratum_campaign_plan(
    *,
    protocol: Mapping[str, Any],
    phase: str,
    workload_seal_sha256_by_group: Mapping[str, str],
    arrival_sha256_by_group: Mapping[str, str],
    protocol_sha256: str,
) -> dict[str, object]:
    """Build the exact 144- or 192-run plan without granting GPU authority."""

    if phase not in {"CALIBRATION", "FORMAL"}:
        raise DualStratumProtocolError("phase must be CALIBRATION or FORMAL")
    key = "calibration_group_ids" if phase == "CALIBRATION" else "formal_group_ids"
    repeats = 3 if phase == "CALIBRATION" else 2
    groups = {row["id"]: tuple(row[key]) for row in protocol["strata"]}
    if set(groups) != set(STRATA):
        raise DualStratumProtocolError("campaign Groups do not cover both strata")
    expected_per_stratum = 4 if phase == "CALIBRATION" else 8
    if any(len(rows) != expected_per_stratum for rows in groups.values()):
        raise DualStratumProtocolError("campaign Group count differs from protocol")
    group_ids = {group for rows in groups.values() for group in rows}
    if set(workload_seal_sha256_by_group) != group_ids:
        raise DualStratumProtocolError("workload Seal set differs from campaign Groups")
    if set(arrival_sha256_by_group) != group_ids:
        raise DualStratumProtocolError("arrival set differs from campaign Groups")
    orders = _orders_for(groups, repeats)
    runs: list[dict[str, object]] = []
    for stratum in STRATA:
        for group_id in groups[stratum]:
            for repeat in range(1, repeats + 1):
                order = orders[f"{stratum}:{group_id}:r{repeat}"]
                for position, system_id in enumerate(order):
                    runs.append(
                        {
                            "run_id": f"phase5-{phase.lower()}-{stratum.lower()}-{group_id}-r{repeat}-{system_id.lower()}",
                            "phase": phase,
                            "stratum": stratum,
                            "group_id": group_id,
                            "repeat_index": repeat,
                            "system_id": system_id,
                            "execution_order_index": position,
                            "workload_seal_sha256": workload_seal_sha256_by_group[group_id],
                            "arrival_realization_sha256": arrival_sha256_by_group[group_id],
                        }
                    )
    expected_runs = 144 if phase == "CALIBRATION" else 192
    if len(runs) != expected_runs or len({row["run_id"] for row in runs}) != expected_runs:
        raise DualStratumProtocolError("materialized campaign run matrix is invalid")
    payload = {
        "schema_version": "phase5.dual_stratum_campaign_plan.v2",
        "phase": phase,
        "protocol_sha256": protocol_sha256,
        "systems": list(SYSTEM_IDS),
        "strata": list(STRATA),
        "groups_per_stratum": expected_per_stratum,
        "repeats": repeats,
        "run_count": len(runs),
        "runs": runs,
        "execution_authorized": False,
    }
    return {**payload, "plan_sha256": canonical_sha256(payload)}


def _calibration_cells(
    records: Sequence[Mapping[str, object]],
) -> dict[tuple[str, str, int, str], float]:
    cells: dict[tuple[str, str, int, str], float] = {}
    for ordinal, row in enumerate(records):
        stratum = row.get("stratum")
        group_id = row.get("group_id")
        repeat = row.get("repeat_index")
        system = row.get("system_id")
        value = row.get("recomputed_tokens_E_minus_C")
        if stratum not in STRATA or system not in SYSTEM_IDS:
            raise DualStratumProtocolError(f"row {ordinal} has unknown stratum/system")
        if not isinstance(group_id, str) or not group_id or repeat not in {1, 2, 3}:
            raise DualStratumProtocolError(f"row {ordinal} has invalid Group/repeat")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            raise DualStratumProtocolError(f"row {ordinal} has invalid E-C")
        key = (str(stratum), group_id, int(repeat), str(system))
        if key in cells:
            raise DualStratumProtocolError(f"duplicate Calibration cell: {key}")
        cells[key] = float(value)
    if len(cells) != 144:
        raise DualStratumProtocolError("dual-stratum Calibration requires 144 cells")
    for stratum in STRATA:
        groups = {key[1] for key in cells if key[0] == stratum}
        if len(groups) != 4:
            raise DualStratumProtocolError(f"{stratum} must contain four Calibration Groups")
        expected = {
            (stratum, group, repeat, system)
            for group in groups
            for repeat in (1, 2, 3)
            for system in SYSTEM_IDS
        }
        if expected != {key for key in cells if key[0] == stratum}:
            raise DualStratumProtocolError(f"{stratum} Calibration matrix is incomplete")
    return cells


def estimate_dual_stratum_calibration(
    records: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Produce per-stratum variance components without pooling strata as IID."""

    cells = _calibration_cells(records)
    estimates: dict[str, object] = {}
    for contrast_id, (left, right) in CONTRASTS.items():
        by_stratum: dict[str, object] = {}
        for stratum in STRATA:
            groups = sorted({key[1] for key in cells if key[0] == stratum})
            repeated = [
                [cells[(stratum, group, repeat, left)] - cells[(stratum, group, repeat, right)] for repeat in (1, 2, 3)]
                for group in groups
            ]
            means = [fmean(row) for row in repeated]
            overall = fmean(means)
            ss_between = sum((value - overall) ** 2 for value in means)
            ss_within = sum((value - fmean(row)) ** 2 for row in repeated for value in row)
            sigma_repeat = ss_within / 8.0
            sigma_between_untruncated = ss_between / 3.0 - sigma_repeat / 3.0
            sigma_between = max(0.0, sigma_between_untruncated)
            by_stratum[stratum] = {
                "group_count": 4,
                "repeat_count": 3,
                "df_between": 3,
                "df_within": 8,
                "mean_difference": overall,
                "sigma_between_squared_untruncated": sigma_between_untruncated,
                "sigma_between_squared": sigma_between,
                "sigma_repeat_squared": sigma_repeat,
                "formal_group_mean_variance": sigma_between + sigma_repeat / 2.0,
            }
        estimates[contrast_id] = {
            "by_stratum": by_stratum,
            "interaction_definition": "BFCL_DERIVED_CONTROLLED_TIMING_MINUS_SWE_BENCH",
            "interaction_estimate": (
                by_stratum["BFCL_DERIVED_CONTROLLED_TIMING"]["mean_difference"]
                - by_stratum["SWE_BENCH"]["mean_difference"]
            ),
            "inferential_status": "PENDING_M4_FINAL_SAP_BINDING",
        }
    return {
        "schema_version": "phase5.dual_stratum_calibration_estimate.v2",
        "status": "PASS_ENGINEERING_ESTIMATES_NOT_EXECUTION_AUTHORIZATION",
        "independent_unit": "WORKLOAD_GROUP",
        "strata_pooled_as_iid": False,
        "strata": list(STRATA),
        "df_by_stratum": {stratum: {"between": 3, "within": 8} for stratum in STRATA},
        "fixed_effects": ["INTERCEPT", "STRATUM", "TREATMENT", "STRATUM_X_TREATMENT"],
        "contrasts": estimates,
        "sap_binding": "REQUIRED_BEFORE_CONFIRMATORY_POWER_OR_PVALUE",
    }


def analyze_dual_stratum_formal_groups(
    rows: Sequence[Mapping[str, object]],
    *,
    bootstrap_resamples: int = 10_000,
    bootstrap_seed: int = 20_261_201,
) -> dict[str, object]:
    """Create separated stratum outputs and descriptive interaction estimates."""

    outputs: dict[str, object] = {}
    raw_by_stratum: dict[str, Sequence[Mapping[str, object]]] = {
        stratum: [row for row in rows if row.get("stratum") == stratum] for stratum in STRATA
    }
    if any(not part for part in raw_by_stratum.values()):
        raise DualStratumProtocolError("Formal evaluator requires both strata")
    for index, stratum in enumerate(STRATA):
        normalized = [dict(row, stratum="SWE_BENCH") for row in raw_by_stratum[stratum]]
        report = analyze_phase5_formal_groups(
            normalized,
            bootstrap_resamples=bootstrap_resamples,
            bootstrap_seed=bootstrap_seed + index * 1000,
        )
        result = dict(report["strata"]["SWE_BENCH"])
        raw_contrasts = dict(result["contrasts"])
        a3_vs_a1 = dict(raw_contrasts["A3_vs_A1"])
        a1_vs_a3 = dict(a3_vs_a1)
        if a1_vs_a3.get("status") == "PASS":
            a1_vs_a3["mean_difference"] = -float(a3_vs_a1["mean_difference"])
            a1_vs_a3["median_difference"] = -float(a3_vs_a1["median_difference"])
            low, high = a3_vs_a1["bootstrap_ci"]
            a1_vs_a3["bootstrap_ci"] = [-float(high), -float(low)]
            a1_vs_a3["reference_mean"] = None
            a1_vs_a3["relative_effect"] = None
            paired_t = dict(a3_vs_a1["paired_t_test"])
            if isinstance(paired_t.get("statistic"), (int, float)):
                paired_t["statistic"] = -float(paired_t["statistic"])
            a1_vs_a3["paired_t_test"] = paired_t
            a1_vs_a3["direction_reversal_source"] = "NEGATED_A3_vs_A1"
        raw_contrasts["A1_vs_A3"] = a1_vs_a3
        registered = {
            contrast for contrasts in HYPOTHESIS_TIERS.values() for contrast in contrasts
        }
        result["contrasts"] = {
            contrast: value
            for contrast, value in raw_contrasts.items()
            if contrast in registered
        }
        result.pop("families", None)
        outputs[stratum] = result
    tier_by_contrast = {
        contrast: tier for tier, contrasts in HYPOTHESIS_TIERS.items() for contrast in contrasts
    }
    interactions = {}
    for contrast_id in tier_by_contrast:
        swe = outputs["SWE_BENCH"]["contrasts"][contrast_id]
        bfcl = outputs["BFCL_DERIVED_CONTROLLED_TIMING"]["contrasts"][contrast_id]
        interactions[contrast_id] = {
            "status": "DESCRIPTIVE_PENDING_M4_FINAL_SAP",
            "definition": "BFCL_MINUS_SWE",
            "estimate": bfcl["mean_difference"] - swe["mean_difference"],
        }
    return {
        "schema_version": "phase5.dual_stratum_formal_analysis.v2",
        "status": "PASS_STRATIFIED_OUTPUT_INFERENCE_PENDING_M4_SAP",
        "independent_unit": "WORKLOAD_GROUP",
        "strata_pooled_as_iid": False,
        "hypothesis_tiers": {tier: list(values) for tier, values in HYPOTHESIS_TIERS.items()},
        "tier_by_contrast": tier_by_contrast,
        "confirmatory_decisions_emitted": False,
        "strata": outputs,
        "stratum_interactions": interactions,
        "mechanism_levels_required": ["M0", "M1", "M2", "M3", "M4", "M5"],
        "mechanism_positive_gate": False,
        "right_censoring_output_required": True,
        "sap_binding": "REQUIRED_BEFORE_CONFIRMATORY_DECISIONS",
    }


def project_dual_stratum_gpu_budget(
    per_run_seconds: Mapping[str, Mapping[str, Mapping[str, float]]],
    *,
    failure_reserve_fraction: float = 0.10,
) -> dict[str, object]:
    """Project the 336-run budget with separate System/Stratum timings."""

    if not 0.0 <= failure_reserve_fraction < 1.0:
        raise DualStratumProtocolError("failure reserve fraction is invalid")
    required = {"calibration", "formal", "startup", "restart", "archive", "evaluator"}
    seconds_by_stratum = {stratum: 0.0 for stratum in STRATA}
    for stratum in STRATA:
        system_rows = per_run_seconds.get(stratum)
        if not isinstance(system_rows, Mapping) or set(system_rows) != set(SYSTEM_IDS):
            raise DualStratumProtocolError(f"resource timings are incomplete for {stratum}")
        for system in SYSTEM_IDS:
            row = system_rows[system]
            if set(row) != required:
                raise DualStratumProtocolError(f"resource timing fields are incomplete for {stratum}/{system}")
            values = {key: float(value) for key, value in row.items()}
            if any(not math.isfinite(value) or value < 0.0 for value in values.values()):
                raise DualStratumProtocolError(f"resource timing is invalid for {stratum}/{system}")
            overhead = sum(values[key] for key in ("startup", "restart", "archive", "evaluator"))
            seconds_by_stratum[stratum] += 12 * (values["calibration"] + overhead) + 16 * (values["formal"] + overhead)
    raw_seconds = sum(seconds_by_stratum.values())
    reserved_seconds = raw_seconds * (1.0 + failure_reserve_fraction)
    return {
        "schema_version": "phase5.dual_stratum_resource_budget.v2",
        "planned_runs": 336,
        "calibration_runs": 144,
        "formal_runs": 192,
        "seconds_by_stratum": seconds_by_stratum,
        "raw_gpu_hours": raw_seconds / 3600.0,
        "failure_reserve_fraction": failure_reserve_fraction,
        "reserved_gpu_hours": reserved_seconds / 3600.0,
        "gpu_execution_authorized": False,
        "budget_status": "ESTIMATE_REQUIRES_M1_RESOURCE_CEILING",
    }


def build_dual_stratum_run_output(
    *,
    run_id: str,
    stratum: str,
    system_id: str,
    formal_metrics: Mapping[str, object],
    mechanism_counts: Mapping[str, int],
    resource_metrics: Mapping[str, float],
) -> dict[str, object]:
    """Bind N/E/C, serving, resources and M0--M5 without positive gates."""

    if not run_id or stratum not in STRATA or system_id not in SYSTEM_IDS:
        raise DualStratumProtocolError("run output identity is invalid")
    aggregates = formal_metrics.get("aggregates")
    requests = formal_metrics.get("requests")
    if formal_metrics.get("status") != "PASS" or not isinstance(aggregates, Mapping):
        raise DualStratumProtocolError("formal metrics must be a PASS object")
    if not isinstance(requests, list) or not requests:
        raise DualStratumProtocolError("formal metrics requests are absent")
    required_aggregates = {
        "native_prompt_tokens",
        "eligible_prefix_tokens",
        "native_cached_prefix_tokens",
        "recomputed_tokens",
        "actual_prefill_tokens",
        "throughput_requests_per_second",
        "throughput_tokens_per_second",
        "completion_time_ms",
    }
    if not required_aggregates <= set(aggregates):
        raise DualStratumProtocolError("formal metric aggregate set is incomplete")
    n = int(aggregates["native_prompt_tokens"])
    e = int(aggregates["eligible_prefix_tokens"])
    c = int(aggregates["native_cached_prefix_tokens"])
    if not 0 <= c <= e <= n:
        raise DualStratumProtocolError("run aggregates violate 0 <= C <= E <= N")
    if int(aggregates["recomputed_tokens"]) != e - c:
        raise DualStratumProtocolError("E-C aggregate was not independently preserved")
    if int(aggregates["actual_prefill_tokens"]) != n - c:
        raise DualStratumProtocolError("N-C aggregate was not independently preserved")
    if set(mechanism_counts) != {"M0", "M1", "M2", "M3", "M4", "M5"}:
        raise DualStratumProtocolError("M0-M5 mechanism count set is incomplete")
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in mechanism_counts.values()):
        raise DualStratumProtocolError("mechanism counts must be non-negative integers")
    required_resources = {
        "gpu_memory_peak_mib",
        "policy_overhead_ms_per_decision",
        "wall_time_seconds",
        "archive_bytes",
    }
    if set(resource_metrics) != required_resources:
        raise DualStratumProtocolError("resource metric set is incomplete")
    normalized_resources = {key: float(value) for key, value in resource_metrics.items()}
    if any(not math.isfinite(value) or value < 0.0 for value in normalized_resources.values()):
        raise DualStratumProtocolError("resource metrics must be finite and non-negative")
    serving = {
        key: aggregates.get(key)
        for key in (
            "throughput_requests_per_second",
            "throughput_tokens_per_second",
            "completion_time_ms",
        )
    }
    right_censored = sum(bool(row.get("right_censored")) for row in requests)
    payload = {
        "schema_version": "phase5.dual_stratum_run_output.v2",
        "status": "PASS",
        "run_id": run_id,
        "stratum": stratum,
        "system_id": system_id,
        "independent_unit": "WORKLOAD_GROUP",
        "primary_metric": {"id": "recomputed_tokens_E_minus_C", "value": e - c},
        "secondary_metrics": {
            "recomputed_tokens_N_minus_C": n - c,
            "cache_reuse_ratio_C_over_E": None if e == 0 else c / e,
            "cache_reuse_ratio_C_over_N": None if n == 0 else c / n,
        },
        "nec": {"N": n, "E": e, "C": c},
        "serving_metrics": serving,
        "resource_metrics": normalized_resources,
        "mechanism_counts": dict(mechanism_counts),
        "mechanism_positive_gate": False,
        "right_censoring": {
            "request_count": len(requests),
            "right_censored_request_count": right_censored,
            "observed_valid_turns_retained": True,
            "future_requests_imputed": False,
        },
        "bfcl_interpretation": (
            "CONTROLLED_TIMING_ONLY_NO_NATURAL_DELAY_OR_TERMINATION_GENERALIZATION"
            if stratum == "BFCL_DERIVED_CONTROLLED_TIMING"
            else None
        ),
    }
    return {**payload, "output_sha256": canonical_sha256(payload)}
