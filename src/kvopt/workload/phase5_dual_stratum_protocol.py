"""M6 engineering contracts for the Phase 5 dual-stratum campaign.

This module freezes execution shape, identities, output structure, the
byte-exact M4 Statistical Analysis Plan binding, and resource accounting.
GPU execution remains disabled until M1 freezes the resulting protocol bundle.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import fmean
from typing import Any

import jsonschema

from kvopt.profiling.phase5_formal_analysis import (
    CONTRASTS,
    SYSTEM_IDS,
    _bootstrap_ci,
    _holm_adjust,
    _paired_permutation_pvalue,
    _paired_t_test,
    _regularized_incomplete_beta,
)
from kvopt.workload.phase5_calibration_backend import (
    _noncentral_t_upper_power,
    _student_t_quantile,
)

from .phase5_campaign_plan import balanced_latin_square
from .phase5_replay import canonical_sha256

STRATA = ("SWE_BENCH", "BFCL_DERIVED_CONTROLLED_TIMING")
SAP_VERSION = "phase5.dual-stratum-sap.v1"
SAP_SHA256 = "74bb4eded77686866a56e3afb0d28bb98d19b142f319efbef1ef30ef20d4fb89"
SAP_BOOTSTRAP_RESAMPLES = 10_000
SAP_BOOTSTRAP_SEED = 20_261_201
HYPOTHESIS_TIERS = {
    "PRIMARY": ("A3_vs_A0",),
    "SECONDARY": ("A1_vs_A0", "DVA_vs_A3"),
    "EXPLORATORY": ("DVA_vs_A0", "A1_vs_A3"),
    "SYSTEM_REFERENCE": ("NATIVE_vs_A0", "OFFICIAL_vs_A0"),
}
SAP_CONTRASTS = {
    **CONTRASTS,
    "A1_vs_A3": ("A1_ORIGINAL", "A3_SUFFIX"),
}
REGISTERED_CONTRASTS = tuple(
    contrast for tier in HYPOTHESIS_TIERS.values() for contrast in tier
)
COVARIANCE_CONTRASTS = (*REGISTERED_CONTRASTS, "DVA_vs_A1")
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
    protocol_path: Path, schema_path: Path, *, sap_path: Path | None = None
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
    binding = protocol["statistical_binding"]
    if binding["status"] != "FINAL_M4_BINDING":
        raise DualStratumProtocolError("protocol does not contain the final M4 SAP binding")
    if binding["sap_version"] != SAP_VERSION or binding["sap_sha256"] != SAP_SHA256:
        raise DualStratumProtocolError("protocol SAP identity differs from M4 binding")
    if sap_path is not None:
        actual_sap_sha256 = hashlib.sha256(sap_path.read_bytes()).hexdigest()
        if actual_sap_sha256 != SAP_SHA256:
            raise DualStratumProtocolError("SAP Markdown SHA-256 differs from M4 sidecar")
    if protocol["execution_authorized"] is not False:
        raise DualStratumProtocolError("engineering candidate cannot authorize execution")
    protocol_status = protocol["status"]
    if protocol_status not in {"M4_M6_REVIEWED", "M1_FROZEN"}:
        raise DualStratumProtocolError(
            "dual-stratum protocol must be M4_M6_REVIEWED or M1_FROZEN"
        )
    validation_status = (
        "PASS_M1_FROZEN_GPU_NOT_AUTHORIZED"
        if protocol_status == "M1_FROZEN"
        else "PASS_M4_M6_REVIEWED_GPU_NOT_AUTHORIZED"
    )
    return {
        "protocol": protocol,
        "protocol_sha256": hashlib.sha256(protocol_path.read_bytes()).hexdigest(),
        "schema_sha256": hashlib.sha256(schema_path.read_bytes()).hexdigest(),
        "sap_sha256": SAP_SHA256,
        "status": validation_status,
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
                            "analysis_role": (
                                "EVALUATION"
                                if phase == "FORMAL" and stratum == "BFCL_DERIVED_CONTROLLED_TIMING"
                                else phase
                            ),
                            "sap_version": SAP_VERSION,
                            "sap_sha256": SAP_SHA256,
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
    expected_runs = 144 if phase == "CALIBRATION" else 192
    if len(runs) != expected_runs or len({row["run_id"] for row in runs}) != expected_runs:
        raise DualStratumProtocolError("materialized campaign run matrix is invalid")
    payload = {
        "schema_version": "phase5.dual_stratum_campaign_plan.v2",
        "phase": phase,
        "protocol_sha256": protocol_sha256,
        "sap_version": SAP_VERSION,
        "sap_sha256": SAP_SHA256,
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


def _matrix_rank(matrix: Sequence[Sequence[float]], *, tolerance: float = 1.0e-10) -> int:
    rows = [list(map(float, row)) for row in matrix]
    if not rows:
        return 0
    rank = 0
    column_count = len(rows[0])
    for column in range(column_count):
        pivot = max(range(rank, len(rows)), key=lambda index: abs(rows[index][column]))
        if abs(rows[pivot][column]) <= tolerance:
            continue
        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        pivot_value = rows[rank][column]
        rows[rank] = [value / pivot_value for value in rows[rank]]
        for index in range(len(rows)):
            if index == rank:
                continue
            factor = rows[index][column]
            rows[index] = [
                value - factor * pivot_value
                for value, pivot_value in zip(rows[index], rows[rank], strict=True)
            ]
        rank += 1
        if rank == len(rows):
            break
    return rank


def _covariance_matrix(vectors: Sequence[Sequence[float]]) -> list[list[float]]:
    if len(vectors) < 2:
        raise DualStratumProtocolError("covariance requires at least two Groups")
    width = len(vectors[0])
    means = [fmean(row[index] for row in vectors) for index in range(width)]
    return [
        [
            sum((row[left] - means[left]) * (row[right] - means[right]) for row in vectors)
            / (len(vectors) - 1)
            for right in range(width)
        ]
        for left in range(width)
    ]


def _symmetric_eigenvalues(
    matrix: Sequence[Sequence[float]], *, tolerance: float = 1.0e-12
) -> list[float]:
    """Return Jacobi eigenvalues for the small symmetric covariance matrix."""

    values = [list(map(float, row)) for row in matrix]
    size = len(values)
    if any(len(row) != size for row in values):
        raise DualStratumProtocolError("covariance matrix must be square")
    for _ in range(100 * max(1, size * size)):
        left, right = max(
            ((i, j) for i in range(size) for j in range(i + 1, size)),
            key=lambda pair: abs(values[pair[0]][pair[1]]),
            default=(0, 0),
        )
        if left == right or abs(values[left][right]) <= tolerance:
            break
        angle = 0.5 * math.atan2(
            2.0 * values[left][right],
            values[right][right] - values[left][left],
        )
        cosine = math.cos(angle)
        sine = math.sin(angle)
        for index in range(size):
            if index in {left, right}:
                continue
            old_left = values[index][left]
            old_right = values[index][right]
            values[index][left] = values[left][index] = (
                cosine * old_left - sine * old_right
            )
            values[index][right] = values[right][index] = (
                sine * old_left + cosine * old_right
            )
        old_ll = values[left][left]
        old_rr = values[right][right]
        old_lr = values[left][right]
        values[left][left] = (
            cosine * cosine * old_ll
            - 2.0 * sine * cosine * old_lr
            + sine * sine * old_rr
        )
        values[right][right] = (
            sine * sine * old_ll
            + 2.0 * sine * cosine * old_lr
            + cosine * cosine * old_rr
        )
        values[left][right] = values[right][left] = 0.0
    return sorted(values[index][index] for index in range(size))


def _power_curve(*, variance: float, mde: float, alpha: float) -> tuple[dict[str, float], int | None]:
    powers: dict[str, float] = {}
    required = None
    for sample_size in range(2, 65):
        if variance <= 0.0:
            power = 1.0
        else:
            ncp = mde / math.sqrt(variance / sample_size)
            critical = _student_t_quantile(1.0 - alpha / 2.0, sample_size - 1)
            power = _noncentral_t_upper_power(
                critical=critical, df=sample_size - 1, ncp=ncp
            )
        powers[str(sample_size)] = power
        if required is None and power >= 0.8:
            required = sample_size
    return powers, required


def _bootstrap_formal_variance_upper_bound(
    repeated: Sequence[Sequence[float]], *, resamples: int, seed: int
) -> float:
    rng = random.Random(seed)
    estimates: list[float] = []
    for _ in range(resamples):
        sampled = [repeated[rng.randrange(len(repeated))] for _ in repeated]
        group_means = [fmean(row) for row in sampled]
        overall = fmean(group_means)
        ss_between = sum((value - overall) ** 2 for value in group_means)
        ss_within = sum(
            (value - fmean(row)) ** 2 for row in sampled for value in row
        )
        sigma_repeat = ss_within / 8.0
        sigma_between = max(0.0, ss_between / 3.0 - sigma_repeat / 3.0)
        estimates.append(sigma_between + sigma_repeat / 2.0)
    ordered = sorted(estimates)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def estimate_dual_stratum_calibration(
    records: Sequence[Mapping[str, object]],
    *,
    bootstrap_resamples: int = SAP_BOOTSTRAP_RESAMPLES,
    bootstrap_seed: int = SAP_BOOTSTRAP_SEED,
) -> dict[str, object]:
    """Produce per-stratum variance components without pooling strata as IID."""

    if bootstrap_resamples <= 0:
        raise DualStratumProtocolError("bootstrap_resamples must be positive")
    cells = _calibration_cells(records)
    estimates: dict[str, object] = {}
    native_means: dict[str, float] = {}
    covariance_by_stratum: dict[str, object] = {}
    for stratum in STRATA:
        groups = sorted({key[1] for key in cells if key[0] == stratum})
        native_means[stratum] = fmean(
            fmean(cells[(stratum, group, repeat, "NATIVE")] for repeat in (1, 2, 3))
            for group in groups
        )
        vectors = []
        for group in groups:
            vector = []
            for contrast_id in COVARIANCE_CONTRASTS:
                left, right = SAP_CONTRASTS[contrast_id]
                vector.append(
                    fmean(
                        cells[(stratum, group, repeat, left)]
                        - cells[(stratum, group, repeat, right)]
                        for repeat in (1, 2, 3)
                    )
                )
            vectors.append(vector)
        covariance = _covariance_matrix(vectors)
        rank = _matrix_rank(covariance)
        eigenvalues = _symmetric_eigenvalues(covariance)
        spectral_scale = max(1.0, max(abs(value) for value in eigenvalues))
        psd_tolerance = max(1.0e-12, 8.0 * math.ulp(1.0) * spectral_scale)
        psd = min(eigenvalues) >= -psd_tolerance
        if not psd:
            raise DualStratumProtocolError("contrast covariance is not PSD")
        covariance_by_stratum[stratum] = {
            "contrast_order": list(COVARIANCE_CONTRASTS),
            "contrast_covariance_8x8": covariance,
            "covariance_rank": rank,
            "covariance_psd_status": "PASS_EIGENVALUE_CHECK",
            "covariance_eigenvalues": eigenvalues,
            "covariance_min_eigenvalue": min(eigenvalues),
            "covariance_psd_tolerance": psd_tolerance,
            "direct_inverse_permitted": False,
            "rank_limit": 3,
        }
        if rank > 3:
            raise DualStratumProtocolError("four-Group covariance rank exceeds three")
    mde_by_stratum = {
        stratum: max(512.0, 0.05 * native_means[stratum]) for stratum in STRATA
    }
    for contrast_id in REGISTERED_CONTRASTS:
        left, right = SAP_CONTRASTS[contrast_id]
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
            formal_variance = sigma_between + sigma_repeat / 2.0
            variance_upper = _bootstrap_formal_variance_upper_bound(
                repeated,
                resamples=bootstrap_resamples,
                seed=bootstrap_seed
                + list(REGISTERED_CONTRASTS).index(contrast_id) * 100
                + list(STRATA).index(stratum),
            )
            tier = next(
                name for name, contrasts in HYPOTHESIS_TIERS.items() if contrast_id in contrasts
            )
            family_size = 2 if tier == "PRIMARY" else 4
            alpha = 0.05 / family_size
            point_power_by_n, point_required_n = _power_curve(
                variance=formal_variance,
                mde=mde_by_stratum[stratum],
                alpha=alpha,
            )
            power_by_n, required_n = _power_curve(
                variance=variance_upper,
                mde=mde_by_stratum[stratum],
                alpha=alpha,
            )
            by_stratum[stratum] = {
                "sap_sha256": SAP_SHA256,
                "group_count": 4,
                "repeat_count": 3,
                "df_between": 3,
                "df_within": 8,
                "mean_difference": overall,
                "sigma_between_squared_untruncated": sigma_between_untruncated,
                "sigma_between_squared": sigma_between,
                "sigma_repeat_squared": sigma_repeat,
                "formal_group_mean_variance": formal_variance,
                "formal_group_mean_variance_bootstrap_upper_bound": variance_upper,
                "mde": mde_by_stratum[stratum],
                "power_by_n": power_by_n,
                "point_variance_power_by_n": point_power_by_n,
                "bootstrap_upper_bound_power_by_n": power_by_n,
                "required_n": required_n,
                "point_variance_required_n": point_required_n,
                "power_at_n8": power_by_n["8"],
                "underpowered_at_n8": required_n is None or required_n > 8,
                "contrast_covariance_8x8": covariance_by_stratum[stratum][
                    "contrast_covariance_8x8"
                ],
                "covariance_rank": covariance_by_stratum[stratum]["covariance_rank"],
                "covariance_psd_status": covariance_by_stratum[stratum][
                    "covariance_psd_status"
                ],
            }
        estimates[contrast_id] = {
            "by_stratum": by_stratum,
            "interaction_definition": "BFCL_DERIVED_CONTROLLED_TIMING_MINUS_SWE_BENCH",
            "interaction_estimate": (
                by_stratum["BFCL_DERIVED_CONTROLLED_TIMING"]["mean_difference"]
                - by_stratum["SWE_BENCH"]["mean_difference"]
            ),
            "inferential_status": "FINAL_SAP_BOUND",
        }
    return {
        "schema_version": "phase5.dual_stratum_calibration_estimate.v2",
        "status": "PASS_FINAL_SAP_BOUND_NOT_EXECUTION_AUTHORIZATION",
        "sap_version": SAP_VERSION,
        "sap_sha256": SAP_SHA256,
        "independent_unit": "WORKLOAD_GROUP",
        "strata_pooled_as_iid": False,
        "strata": list(STRATA),
        "df_by_stratum": {stratum: {"between": 3, "within": 8} for stratum in STRATA},
        "stratum_model": "SEPARATE_RANDOM_GROUP_MODELS_NO_POOLING",
        "native_group_mean_recomputed_tokens": native_means,
        "mde_by_stratum": mde_by_stratum,
        "bootstrap_resamples": bootstrap_resamples,
        "bootstrap_seed": bootstrap_seed,
        "covariance_by_stratum": covariance_by_stratum,
        "contrasts": estimates,
        "sap_binding": "FINAL_M4_BINDING",
    }


def _bh_adjust(raw: Mapping[str, float]) -> dict[str, float]:
    ordered = sorted(raw, key=lambda name: (raw[name], name), reverse=True)
    count = len(ordered)
    running = 1.0
    adjusted: dict[str, float] = {}
    for reverse_index, name in enumerate(ordered):
        rank = count - reverse_index
        running = min(running, min(1.0, raw[name] * count / rank))
        adjusted[name] = running
    return adjusted


def _student_t_cdf(value: float, df: float) -> float:
    x = df / (df + value * value)
    tail = 0.5 * _regularized_incomplete_beta(x, df / 2.0, 0.5)
    return 1.0 - tail if value >= 0.0 else tail


def _formal_group_differences(
    rows: Sequence[Mapping[str, object]],
) -> tuple[dict[str, dict[str, list[float]]], list[dict[str, object]]]:
    cells: dict[tuple[str, str, str, int], float] = {}
    group_ids = {stratum: set() for stratum in STRATA}
    exclusions: list[dict[str, object]] = []
    for ordinal, row in enumerate(rows):
        stratum = row.get("stratum")
        group_id = row.get("group_id")
        system = row.get("system_id")
        repeat = row.get("repeat_index")
        if stratum not in STRATA or system not in SYSTEM_IDS:
            raise DualStratumProtocolError(f"Formal row {ordinal} has unknown identity")
        if not isinstance(group_id, str) or not group_id or repeat not in {1, 2}:
            raise DualStratumProtocolError(f"Formal row {ordinal} has invalid Group/repeat")
        group_ids[str(stratum)].add(group_id)
        value = row.get("metric_value")
        if row.get("status") != "PASS" or not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            exclusions.append({"stratum": stratum, "group_id": group_id, "reason": "NON_PASS_OR_NONFINITE"})
            continue
        key = (str(stratum), group_id, str(system), int(repeat))
        if key in cells:
            raise DualStratumProtocolError(f"duplicate Formal cell: {key}")
        cells[key] = float(value)
    if any(len(group_ids[stratum]) != 8 for stratum in STRATA):
        raise DualStratumProtocolError("Formal evaluator requires eight Groups per stratum")
    differences = {stratum: {contrast: [] for contrast in REGISTERED_CONTRASTS} for stratum in STRATA}
    for stratum in STRATA:
        for group_id in sorted(group_ids[stratum]):
            required = {
                (stratum, group_id, system, repeat)
                for system in SYSTEM_IDS
                for repeat in (1, 2)
            }
            if not required <= set(cells):
                exclusions.append({"stratum": stratum, "group_id": group_id, "reason": "INCOMPLETE_SIX_SYSTEM_TWO_REPEAT_GROUP"})
                continue
            means = {
                system: fmean(cells[(stratum, group_id, system, repeat)] for repeat in (1, 2))
                for system in SYSTEM_IDS
            }
            for contrast_id in REGISTERED_CONTRASTS:
                left, right = SAP_CONTRASTS[contrast_id]
                differences[stratum][contrast_id].append(means[left] - means[right])
    return differences, exclusions


def analyze_dual_stratum_formal_groups(
    rows: Sequence[Mapping[str, object]],
    *,
    calibration_report: Mapping[str, object] | None = None,
    bootstrap_resamples: int = SAP_BOOTSTRAP_RESAMPLES,
    bootstrap_seed: int = SAP_BOOTSTRAP_SEED,
) -> dict[str, object]:
    """Apply the final M4 SAP without pooling the two workload strata."""

    differences, exclusions = _formal_group_differences(rows)
    outputs: dict[str, object] = {}
    raw_pvalues: dict[str, dict[str, float]] = {
        tier: {
            f"{stratum}:{contrast}": 1.0
            for stratum in STRATA
            for contrast in contrasts
        }
        for tier, contrasts in HYPOTHESIS_TIERS.items()
    }
    for stratum_index, stratum in enumerate(STRATA):
        contrasts: dict[str, object] = {}
        for contrast_index, contrast_id in enumerate(REGISTERED_CONTRASTS):
            values = differences[stratum][contrast_id]
            if len(values) != 8:
                contrasts[contrast_id] = {
                    "status": "INCOMPLETE_OR_UNDERPOWERED",
                    "group_count": len(values),
                    "claim_status": "CONFIRMATORY_CLAIM_NOT_PERMITTED",
                }
                continue
            ci = _bootstrap_ci(
                values,
                resamples=bootstrap_resamples,
                seed=bootstrap_seed + stratum_index * 1000 + contrast_index,
                confidence=0.95,
            )
            t_result = _paired_t_test(values)
            pvalue = float(t_result["two_sided_pvalue"])
            tier = next(name for name, members in HYPOTHESIS_TIERS.items() if contrast_id in members)
            family_key = f"{stratum}:{contrast_id}"
            raw_pvalues[tier][family_key] = pvalue
            contrasts[contrast_id] = {
                "status": "PASS",
                "group_count": 8,
                "group_level_differences": values,
                "mean_difference": fmean(values),
                "bootstrap_ci95": list(ci),
                "paired_t": t_result,
                "exact_sign_flip_p_two_sided": _paired_permutation_pvalue(values),
                "tier": tier,
            }
        outputs[stratum] = {
            "stratum": stratum,
            "complete_group_count": len(differences[stratum]["A3_vs_A0"]),
            "contrasts": contrasts,
        }

    primary_adjusted = _holm_adjust(raw_pvalues["PRIMARY"])
    secondary_adjusted = _holm_adjust(raw_pvalues["SECONDARY"])
    exploratory_adjusted = _bh_adjust(raw_pvalues["EXPLORATORY"])
    reference_adjusted = _holm_adjust(raw_pvalues["SYSTEM_REFERENCE"])
    adjusted_by_tier = {
        "PRIMARY": primary_adjusted,
        "SECONDARY": secondary_adjusted,
        "EXPLORATORY": exploratory_adjusted,
        "SYSTEM_REFERENCE": reference_adjusted,
    }
    for tier, adjusted in adjusted_by_tier.items():
        for key, value in adjusted.items():
            stratum, contrast_id = key.split(":", 1)
            outputs[stratum]["contrasts"][contrast_id]["adjusted_pvalue"] = value
            outputs[stratum]["contrasts"][contrast_id]["multiplicity"] = (
                "BH_FDR_0_05" if tier == "EXPLORATORY" else "HOLM_0_05"
            )

    primary_family_complete = all(
        len(differences[stratum]["A3_vs_A0"]) == 8 for stratum in STRATA
    )
    power_by_stratum: dict[str, bool] = {}
    if calibration_report is not None:
        if calibration_report.get("sap_sha256") != SAP_SHA256:
            raise DualStratumProtocolError("Formal evaluator Calibration SAP binding mismatch")
        primary_calibration = calibration_report["contrasts"]["A3_vs_A0"]["by_stratum"]
        power_by_stratum = {
            stratum: not bool(primary_calibration[stratum]["underpowered_at_n8"])
            for stratum in STRATA
        }
    for stratum in STRATA:
        primary = outputs[stratum]["contrasts"]["A3_vs_A0"]
        complete = primary.get("group_count") == 8
        powered = power_by_stratum.get(stratum, False)
        supported = bool(
            complete
            and primary_family_complete
            and powered
            and primary.get("status") == "PASS"
            and primary["mean_difference"] < 0.0
            and primary["bootstrap_ci95"][1] < 0.0
            and primary["adjusted_pvalue"] < 0.05
            and primary["paired_t"]["status"] == "PASS"
        )
        primary.update(
            {
                "primary_contrast": "A3_vs_A0",
                "primary_estimate_delta": primary.get("mean_difference"),
                "primary_ci95": primary.get("bootstrap_ci95"),
                "primary_t": primary.get("paired_t", {}).get("statistic"),
                "primary_df": 7,
                "primary_p_two_sided": primary.get("paired_t", {}).get("two_sided_pvalue"),
                "primary_p_holm": primary.get("adjusted_pvalue"),
                "power_condition_met": powered,
                "primary_supported": supported,
                "claim_status": "PRIMARY_SUPPORTED" if supported else "PRIMARY_NOT_CONFIRMED",
            }
        )
        for contrast_id in HYPOTHESIS_TIERS["SECONDARY"]:
            row = outputs[stratum]["contrasts"][contrast_id]
            row["claim_status"] = (
                "SECONDARY_SUPPORTED"
                if supported
                and row.get("mean_difference", 0.0) < 0.0
                and row.get("adjusted_pvalue", 1.0) < 0.05
                else "DESCRIPTIVE_ONLY_PRIMARY_GATE_NOT_MET"
                if not supported
                else "SECONDARY_NOT_CONFIRMED"
            )
        for contrast_id in HYPOTHESIS_TIERS["EXPLORATORY"]:
            outputs[stratum]["contrasts"][contrast_id]["claim_status"] = "EXPLORATORY_ONLY"
        for contrast_id in HYPOTHESIS_TIERS["SYSTEM_REFERENCE"]:
            outputs[stratum]["contrasts"][contrast_id]["claim_status"] = "SYSTEM_CONTEXT_ONLY"
        outputs[stratum]["claim_status"] = primary["claim_status"]
        outputs[stratum].update(
            {
                "primary_contrast": "A3_vs_A0",
                "primary_estimate_delta": primary["primary_estimate_delta"],
                "primary_ci95": primary["primary_ci95"],
                "primary_t": primary["primary_t"],
                "primary_df": primary["primary_df"],
                "primary_p_two_sided": primary["primary_p_two_sided"],
                "primary_p_holm": primary["primary_p_holm"],
                "primary_supported": primary["primary_supported"],
                "secondary_results": {
                    contrast: outputs[stratum]["contrasts"][contrast]
                    for contrast in HYPOTHESIS_TIERS["SECONDARY"]
                },
                "exploratory_results": {
                    contrast: outputs[stratum]["contrasts"][contrast]
                    for contrast in HYPOTHESIS_TIERS["EXPLORATORY"]
                },
                "system_reference_results": {
                    contrast: outputs[stratum]["contrasts"][contrast]
                    for contrast in HYPOTHESIS_TIERS["SYSTEM_REFERENCE"]
                },
            }
        )

    interactions: dict[str, object] = {}
    for contrast_id in REGISTERED_CONTRASTS:
        swe_values = differences["SWE_BENCH"][contrast_id]
        bfcl_values = differences["BFCL_DERIVED_CONTROLLED_TIMING"][contrast_id]
        if len(swe_values) != 8 or len(bfcl_values) != 8:
            interactions[contrast_id] = {"interaction_status": "NOT_EVALUABLE_INCOMPLETE"}
            continue
        swe_variance = sum((value - fmean(swe_values)) ** 2 for value in swe_values) / 7.0
        bfcl_variance = sum((value - fmean(bfcl_values)) ** 2 for value in bfcl_values) / 7.0
        variance = swe_variance / 8.0 + bfcl_variance / 8.0
        estimate = fmean(bfcl_values) - fmean(swe_values)
        if variance == 0.0:
            df = 14.0
            statistic = 0.0 if estimate == 0.0 else math.copysign(math.inf, estimate)
            pvalue = 1.0 if estimate == 0.0 else 0.0
            margin = 0.0
        else:
            numerator = variance**2
            denominator = (swe_variance / 8.0) ** 2 / 7.0 + (bfcl_variance / 8.0) ** 2 / 7.0
            df = numerator / denominator
            statistic = estimate / math.sqrt(variance)
            pvalue = 2.0 * min(
                _student_t_cdf(statistic, df),
                1.0 - _student_t_cdf(statistic, df),
            )
            margin = _student_t_quantile(0.975, max(1, math.floor(df))) * math.sqrt(
                variance
            )
        interactions[contrast_id] = {
            "interaction_estimate": estimate,
            "interaction_ci95": [estimate - margin, estimate + margin],
            "interaction_df": df,
            "interaction_t": statistic,
            "interaction_p": pvalue,
            "interaction_status": "DESCRIPTIVE",
        }
    primary_interaction = interactions["A3_vs_A0"]
    for stratum in STRATA:
        outputs[stratum].update(primary_interaction)
    return {
        "schema_version": "phase5.dual_stratum_formal_analysis.v2",
        "status": "PASS_FINAL_SAP_BOUND",
        "sap_version": SAP_VERSION,
        "sap_sha256": SAP_SHA256,
        "independent_unit": "WORKLOAD_GROUP",
        "strata_pooled_as_iid": False,
        "hypothesis_tiers": {tier: list(values) for tier, values in HYPOTHESIS_TIERS.items()},
        "primary_family_complete": primary_family_complete,
        "confirmatory_decisions_emitted": (
            calibration_report is not None and primary_family_complete
        ),
        "strata": outputs,
        "stratum_interactions": interactions,
        "incomplete_groups": exclusions,
        "mechanism_levels_required": ["M0", "M1", "M2", "M3", "M4", "M5"],
        "mechanism_positive_gate": False,
        "right_censoring_output_required": True,
        "sap_binding": "FINAL_M4_BINDING",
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
    analysis_role: str = "FORMAL",
) -> dict[str, object]:
    """Bind N/E/C, serving, resources and M0--M5 without positive gates."""

    if not run_id or stratum not in STRATA or system_id not in SYSTEM_IDS:
        raise DualStratumProtocolError("run output identity is invalid")
    if analysis_role not in {"CALIBRATION", "FORMAL", "EVALUATION"}:
        raise DualStratumProtocolError("run output analysis_role is invalid")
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
        "sap_version": SAP_VERSION,
        "sap_sha256": SAP_SHA256,
        "stratum": stratum,
        "analysis_role": analysis_role,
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
            "status": (
                "OBSERVED_TURNS_NO_IMPUTATION"
                if stratum == "SWE_BENCH"
                else "CONTROLLED_SYNTHETIC_NOT_NATURAL_TERMINATION"
            ),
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
