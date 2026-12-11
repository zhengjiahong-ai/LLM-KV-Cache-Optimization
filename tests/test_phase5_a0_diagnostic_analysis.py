from __future__ import annotations

from kvopt.workload.phase5_a0_diagnostic_analysis import (
    _event_metrics,
    render_a0_diagnostic_markdown,
)


def test_event_metrics_separates_cold_and_global_ttl() -> None:
    events = [
        {
            "event_type": "TTL_DECISION_OBSERVED",
            "event_index": 0,
            "clock_domain": "continuum_lifecycle",
            "timestamp": 1.0,
            "payload": {
                "history_mode": "cold_start",
                "ttl_seconds": 30.0,
                "global_server_gap_sample_count": 0,
            },
        },
        {
            "event_type": "TTL_DECISION_OBSERVED",
            "event_index": 1,
            "clock_domain": "continuum_lifecycle",
            "timestamp": 3.0,
            "payload": {
                "history_mode": "global",
                "ttl_seconds": 4.0,
                "global_server_gap_sample_count": 101,
            },
        },
        {"event_type": "PREFILL_RELOAD_PROVIDER_QUERIED"},
        {"event_type": "PHASE5_CALIBRATION_NATIVE_PRESSURE_BOUNDARY"},
    ]
    result = _event_metrics(events)
    assert result["ttl_history_mode_counts"] == {"cold_start": 1, "global": 1}
    assert result["maximum_global_server_gap_sample_count"] == 101
    assert result["prefill_provider_query_count"] == 1
    assert result["pressure_boundary_count"] == 1
    assert result["observed_event_span_seconds_by_clock_domain"] == {"continuum_lifecycle": 2.0}


def test_report_labels_diagnostic_boundary() -> None:
    mechanism = {
        "ttl_decision_count": 1,
        "ttl_history_mode_counts": {"cold_start": 1},
        "prefill_provider_query_count": 1,
        "scheduler_order_count": 1,
        "pressure_boundary_count": 1,
        "selection_plan_count": 1,
        "physical_outcome_count": 1,
    }
    analysis = {
        "comparisons": [
            {
                "stratum": "SWE_BENCH",
                "runtime_variant": "REPAIRED_A0",
                "E_minus_C": 10,
                "delta_E_minus_C_vs_cache_only_A0": -2,
                "delta_E_minus_C_vs_repaired_A0": 0,
            },
            {
                "stratum": "SWE_BENCH",
                "runtime_variant": "REPAIRED_A3",
                "E_minus_C": 11,
                "delta_E_minus_C_vs_cache_only_A0": -1,
                "delta_E_minus_C_vs_repaired_A0": 1,
            },
            {
                "stratum": "BFCL_DERIVED_CONTROLLED_TIMING",
                "runtime_variant": "REPAIRED_A0",
                "E_minus_C": 20,
                "delta_E_minus_C_vs_cache_only_A0": -5,
                "delta_E_minus_C_vs_repaired_A0": 0,
            },
            {
                "stratum": "BFCL_DERIVED_CONTROLLED_TIMING",
                "runtime_variant": "REPAIRED_A3",
                "E_minus_C": 22,
                "delta_E_minus_C_vs_cache_only_A0": -3,
                "delta_E_minus_C_vs_repaired_A0": 2,
            },
        ],
        "records": [
            {
                "stratum": "SWE_BENCH",
                "runtime_variant": "REPAIRED_A0",
                "mechanism": mechanism,
            }
        ],
    }
    report = render_a0_diagnostic_markdown(analysis)
    assert "not new Formal inference" in report
    assert "REPAIRED_A0" in report
    assert "-2" in report
    assert "Key descriptive findings" in report
