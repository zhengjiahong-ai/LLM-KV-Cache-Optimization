#!/usr/bin/env python3
"""Execute exactly one authorized Phase 5 Formal-First Run."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from pathlib import Path

from kvopt.workload.phase5_a0_diagnostic_execution import (
    MANIFEST_SCHEMA as A0_DIAGNOSTIC_MANIFEST_SCHEMA,
)
from kvopt.workload.phase5_a0_diagnostic_execution import (
    claim_diagnostic_run_once,
    materialize_diagnostic_run_contract,
)
from kvopt.workload.phase5_calibration_archive import normalize_calibration_native_evidence
from kvopt.workload.phase5_calibration_runner import (
    build_calibration_request_inputs,
    create_calibration_asyncllm,
    execute_calibration_replay,
    install_official_calibration_runtime,
    install_project_calibration_runtime,
    official_timer_sink,
    project_timer_sink,
)
from kvopt.workload.phase5_formal_run_archive import finalize_formal_run_archive
from kvopt.workload.phase5_formal_run_contract import (
    FormalRunContractError,
    claim_formal_run_once,
    materialize_formal_run_contract,
)


def _head(repository: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repository, check=True, capture_output=True, text=True
    ).stdout.strip()


def _prepare(arguments: argparse.Namespace) -> tuple[dict[str, object], Path, object]:
    repository = arguments.repository.resolve()
    manifest = json.loads(arguments.execution_manifest.read_text(encoding="utf-8"))
    diagnostic = manifest.get("schema_version") == A0_DIAGNOSTIC_MANIFEST_SCHEMA
    materializer = (
        materialize_diagnostic_run_contract if diagnostic else materialize_formal_run_contract
    )
    contract = materializer(
        execution_manifest_path=arguments.execution_manifest.resolve(),
        campaign_plan_path=arguments.campaign_plan.resolve(),
        authorization_path=arguments.authorization.resolve(),
        input_index_path=arguments.input_index.resolve(),
        run_id=arguments.run_id,
    )
    head = _head(repository)
    if head != contract["git_sha"]:
        raise FormalRunContractError("runtime HEAD differs from Formal authorization")
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise FormalRunContractError("Formal execution requires a clean worktree")
    claim_function = claim_diagnostic_run_once if diagnostic else claim_formal_run_once
    claim = claim_function(
        state_root=arguments.state_root.resolve(), run_contract=contract, git_sha=head
    )
    try:
        engine = create_calibration_asyncllm(contract)
    except BaseException as error:
        consumption = json.loads(claim.read_text(encoding="utf-8"))
        finalize_formal_run_archive(
            output_root=arguments.output_root.resolve(),
            archive_path=arguments.archive.resolve(),
            run_contract=contract,
            consumption_record=consumption,
            preflight={"status": "FAIL_CLOSED_BEFORE_ENGINE_INITIALIZATION"},
            controller_result=None,
            native_evidence=(),
            engine_cleanup={"status": "NOT_STARTED"},
            failure=error,
        )
        raise
    return contract, claim, engine


async def _shutdown(engine: object) -> dict[str, object]:
    shutdown = getattr(engine, "shutdown", None)
    if not callable(shutdown):
        return {"status": "FAIL_CLOSED", "reason": "shutdown unavailable"}
    shutdown()
    output = getattr(engine, "output_handler", None)
    if isinstance(output, asyncio.Task) and not output.done():
        await asyncio.gather(output, return_exceptions=True)
    return {"status": "PASS", "output_handler_done": output is None or output.done()}


async def _run(
    arguments: argparse.Namespace, prepared: tuple[dict[str, object], Path, object]
) -> dict[str, object]:
    contract, claim, engine = prepared
    epoch = time.monotonic()
    controller = None
    evidence: list[dict[str, object]] = []
    cleanup: dict[str, object] = {"status": "NOT_RUN"}
    preflight: dict[str, object] = {}
    failure: BaseException | None = None
    try:
        if contract["system_id"] == "CONTINUUM_OFFICIAL":
            runtime = await install_official_calibration_runtime(
                engine=engine,
                run_contract=contract,
                run_epoch_monotonic=epoch,
                clock=time.monotonic,
            )
            timer_sink = official_timer_sink()
        else:
            runtime = await install_project_calibration_runtime(
                engine=engine,
                run_contract=contract,
                run_epoch_monotonic=epoch,
                clock=time.monotonic,
            )
            timer_sink = project_timer_sink(runtime)
        preflight = {
            "status": "PASS",
            "run_id": contract["run_id"],
            "git_sha": contract["git_sha"],
            "run_contract_sha256": contract["run_contract_sha256"],
            "runtime_installation": dict(runtime.installation_report),
            "preheat_performed": False,
            "empty_cache_preflight_passed": True,
        }
        from vllm.sampling_params import SamplingParams  # type: ignore[import-not-found]

        sampling = SamplingParams(
            temperature=0.0,
            top_p=1.0,
            top_k=0,
            seed=20261201,
            max_tokens=128,
            ignore_eos=False,
        )
        requests = build_calibration_request_inputs(run_contract=contract, sampling_params=sampling)
        controller = await execute_calibration_replay(
            run_id=str(contract["run_id"]),
            expected_enqueue_order=contract["expected_native_enqueue_order"],
            requests=requests,
            adapter=runtime.adapter,
            timer_sink=timer_sink,
            run_epoch_monotonic=epoch,
            completion_timeout_seconds=600.0,
            monotonic=time.monotonic,
        )
        if contract["system_id"] == "CONTINUUM_OFFICIAL":
            exported = await runtime.export_evidence()
            rows = exported.get("events")
            if not isinstance(rows, list):
                raise RuntimeError("Official Formal evidence lacks events")
            evidence = [dict(row) for row in rows if isinstance(row, dict)]
        else:
            await runtime.evidence.refresh()
            evidence = [dict(row) for row in runtime.evidence.raw_evidence()]
        evidence = normalize_calibration_native_evidence(evidence)
    except BaseException as error:  # noqa: BLE001
        failure = error
    finally:
        try:
            cleanup = await _shutdown(engine)
        except BaseException as error:  # noqa: BLE001
            cleanup = {"status": "FAIL_CLOSED", "failure_reason": repr(error)}
            failure = failure or error
    result = finalize_formal_run_archive(
        output_root=arguments.output_root.resolve(),
        archive_path=arguments.archive.resolve(),
        run_contract=contract,
        consumption_record=json.loads(claim.read_text(encoding="utf-8")),
        preflight=preflight or {"status": "FAIL_CLOSED_BEFORE_INSTALL"},
        controller_result=controller,
        native_evidence=evidence,
        engine_cleanup=cleanup,
        failure=failure,
    )
    if failure is not None:
        raise failure
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--execution-manifest", type=Path, required=True)
    parser.add_argument("--campaign-plan", type=Path, required=True)
    parser.add_argument("--authorization", type=Path, required=True)
    parser.add_argument("--input-index", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    arguments = parser.parse_args()
    result = asyncio.run(_run(arguments, _prepare(arguments)))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
