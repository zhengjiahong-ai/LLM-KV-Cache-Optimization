from __future__ import annotations

import asyncio
import sys
from types import ModuleType, SimpleNamespace

import pytest

from kvopt.workload.phase2b_fidelity_runner import RequestCompletion, RequestHandle
from kvopt.workload.phase5_calibration_runner import (
    CalibrationRequestInput,
    CalibrationRunnerError,
    build_calibration_request_inputs,
    create_calibration_asyncllm,
    execute_calibration_replay,
    install_official_calibration_runtime,
    install_project_calibration_runtime,
    official_timer_sink,
    project_timer_sink,
    validate_official_dependency_identity,
    validate_official_tokenizer_compatibility,
)
from kvopt.workload.phase5_replay import canonical_sha256


class _Adapter:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[RequestCompletion] = asyncio.Queue()
        self.submitted: list[str] = []
        self.shutdown_called = False

    async def submit(self, spec):
        self.submitted.append(spec.logical_request_id)
        handle = RequestHandle(
            logical_request_id=spec.logical_request_id,
            native_request_id=f"native:{spec.logical_request_id}",
            external_request_id=spec.external_request_id,
            submitted_at=float(len(self.submitted)),
        )
        await self.queue.put(
            RequestCompletion(
                logical_request_id=spec.logical_request_id,
                native_request_id=handle.native_request_id,
                external_request_id=handle.external_request_id,
                status="success",
                completed_at=handle.submitted_at + 0.1,
                failure_reason=None,
            )
        )
        return handle

    async def collect_completed(self, *, timeout_seconds, wait_for_one):
        del timeout_seconds, wait_for_one
        return (await self.queue.get(),)

    async def shutdown(self, **_kwargs):
        self.shutdown_called = True

    def report(self):
        return {"status": "PASS"}


def _request(request_id: str, arrival: float, predecessor: str | None = None):
    return CalibrationRequestInput(
        logical_request_id=request_id,
        prompt_token_ids=(1, 2, 3),
        sampling_params=object(),
        logical_arrival_seconds=arrival,
        program_id=request_id.split(":", 1)[0],
        session_id="session-1",
        predecessor_request_id=predecessor,
    )


def test_calibration_replay_preserves_order_and_arms_after_terminal() -> None:
    adapter = _Adapter()
    timer_payloads = []

    async def timer_sink(payload):
        timer_payloads.append(dict(payload))
        return {"status": "PASS"}

    clock = iter((10.0, 10.0, 10.1, 10.1, 10.2, 10.2, 10.3, 10.3))
    order = ("p1:turn:1", "p2:turn:1", "p1:turn:2")
    result = asyncio.run(
        execute_calibration_replay(
            run_id="run-1",
            expected_enqueue_order=order,
            requests={
                order[0]: _request(order[0], 0.0),
                order[1]: _request(order[1], 0.0),
                order[2]: _request(order[2], 0.2, order[0]),
            },
            adapter=adapter,
            timer_sink=timer_sink,
            run_epoch_monotonic=10.0,
            completion_timeout_seconds=10.0,
            monotonic=lambda: next(clock),
            sleep=lambda _delay: asyncio.sleep(0),
        )
    )
    assert result["status"] == "PASS"
    assert result["actual_enqueue_sequence_sha256"] == canonical_sha256(list(order))
    assert adapter.submitted == list(order)
    assert adapter.shutdown_called is True
    assert timer_payloads[0]["predecessor_request_id"] == order[0]
    assert timer_payloads[0]["successor_request_id"] == order[2]


def test_calibration_replay_rejects_request_set_drift() -> None:
    with pytest.raises(CalibrationRunnerError, match="request inputs"):
        asyncio.run(
            execute_calibration_replay(
                run_id="run-1",
                expected_enqueue_order=("p1:turn:1",),
                requests={},
                adapter=_Adapter(),
                timer_sink=lambda _payload: asyncio.sleep(
                    0, result={"status": "PASS"}
                ),
                run_epoch_monotonic=1.0,
                completion_timeout_seconds=1.0,
                monotonic=lambda: 1.0,
            )
        )


def test_project_runtime_installs_exact_engine_core_contract(monkeypatch) -> None:
    calls = []
    adapter_kwargs = {}

    class Bridge:
        def __init__(self, client):
            assert client == "utility-client"

        async def install(self, contract):
            calls.append(dict(contract))
            report = {
                "status": "PASS",
                "system_id": "A3_SUFFIX",
                "policy_id": "A3_SUFFIX_COST_V1",
                "control_transport": "ASYNCMPLCLIENT_UTILITY_RPC",
                "native_objects_cross_process": False,
            }
            return SimpleNamespace(
                runtime_installation_report=lambda: report,
            )

        async def controller_event(self, event_type, payload):
            calls.append((event_type, dict(payload)))
            return {"status": "PASS"}

    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.AsyncLLMNativeAdapter",
        lambda **kwargs: adapter_kwargs.update(kwargs) or SimpleNamespace(),
    )
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.resolve_async_utility_client",
        lambda _engine: "utility-client",
    )
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.EngineCoreUtilityBridge", Bridge
    )
    contract = {
        "run_id": "run-1",
        "system_id": "A3_SUFFIX",
        "policy_id": "A3_SUFFIX_COST_V1",
        "group_id": "SWE_G01",
        "expected_native_enqueue_order": ["program-1:turn:1"],
        "request_inputs": [{
            "request_id": "program-1:turn:1",
            "program_id": "program-1",
            "session_id": "session-1",
            "source_trace_sha256": "a" * 64,
        }],
    }
    runtime = asyncio.run(
        install_project_calibration_runtime(
            engine=SimpleNamespace(),
            run_contract=contract,
            run_epoch_monotonic=1.0,
            clock=lambda: 1.0,
        )
    )
    assert calls[0]["schema_version"] == "phase5.calibration_engine_core_install.v1"
    assert calls[0]["all_logical_request_ids"] == ["program-1:turn:1"]
    assert calls[0]["session_by_program"] == {"program-1": "session-1"}
    assert calls[0]["program_by_request"] == {
        "program-1:turn:1": "program-1"
    }
    assert adapter_kwargs.get("collector_request_id_fallback_to_external") is None
    result = asyncio.run(project_timer_sink(runtime)({"candidate_id": "program-1"}))
    assert result == {"status": "PASS"}
    assert calls[1][0] == "CONTROLLER_ARM_TIMER"


def test_project_runtime_rejects_official_arm() -> None:
    with pytest.raises(CalibrationRunnerError, match="independent runtime"):
        asyncio.run(
            install_project_calibration_runtime(
                engine=SimpleNamespace(),
                run_contract={"system_id": "CONTINUUM_OFFICIAL"},
                run_epoch_monotonic=1.0,
                clock=lambda: 1.0,
            )
        )


def test_official_runtime_uses_observation_only_utility_rpc(monkeypatch) -> None:
    calls = []
    adapter_kwargs = {}

    class Engine:
        output_handler = None

        def _run_output_handler(self):
            self.output_handler = asyncio.create_task(asyncio.sleep(0))

    class Client:
        async def call_utility_async(self, method, *args):
            calls.append((method, args))
            if method == "kvopt_phase5_official_install":
                return {"installation_report": {
                    "status": "PASS",
                    "system_id": "CONTINUUM_OFFICIAL",
                    "policy_id": "CONTINUUM_OFFICIAL_316A5879",
                    "observation_only": True,
                    "control_transport": "ASYNCMPLCLIENT_UTILITY_RPC",
                    "native_objects_cross_process": False,
                }}
            return {"events": [], "engine_core_pid": 7}

    client = Client()
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.AsyncLLMNativeAdapter",
        lambda **kwargs: adapter_kwargs.update(kwargs) or SimpleNamespace(),
    )
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.resolve_async_utility_client",
        lambda _engine: client,
    )
    runtime = asyncio.run(
        install_official_calibration_runtime(
            engine=Engine(),
            run_contract={
                "run_id": "run-official",
                "system_id": "CONTINUUM_OFFICIAL",
                "policy_id": "CONTINUUM_OFFICIAL_316A5879",
            },
            run_epoch_monotonic=1.0,
            clock=lambda: 1.0,
        )
    )
    assert calls[0][0] == "kvopt_phase5_official_install"
    assert adapter_kwargs["collector_request_id_fallback_to_external"] is True
    assert asyncio.run(runtime.export_evidence())["engine_core_pid"] == 7
    assert asyncio.run(official_timer_sink()({}))["policy_input"] is False


def test_official_runtime_rejects_missing_output_handler_start(monkeypatch) -> None:
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.AsyncLLMNativeAdapter",
        lambda **_kwargs: SimpleNamespace(),
    )
    with pytest.raises(CalibrationRunnerError, match="output handler is unavailable"):
        asyncio.run(
            install_official_calibration_runtime(
                engine=SimpleNamespace(output_handler=None),
                run_contract={
                    "run_id": "run-official",
                    "system_id": "CONTINUUM_OFFICIAL",
                    "policy_id": "CONTINUUM_OFFICIAL_316A5879",
                },
                run_epoch_monotonic=1.0,
                clock=lambda: 1.0,
            )
        )


def _install_fake_vllm(monkeypatch, *, version: str):
    captured = {}
    vllm = ModuleType("vllm")
    vllm.__version__ = version
    engine = ModuleType("vllm.engine")
    arg_utils = ModuleType("vllm.engine.arg_utils")
    async_llm_module = ModuleType("vllm.v1.engine.async_llm")

    class AsyncEngineArgs:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class AsyncLLM:
        @classmethod
        def from_engine_args(cls, _args, *, start_engine_loop):
            assert start_engine_loop is False
            return SimpleNamespace(output_handler=None)

    arg_utils.AsyncEngineArgs = AsyncEngineArgs
    async_llm_module.AsyncLLM = AsyncLLM
    monkeypatch.setitem(sys.modules, "vllm", vllm)
    monkeypatch.setitem(sys.modules, "vllm.engine", engine)
    monkeypatch.setitem(sys.modules, "vllm.engine.arg_utils", arg_utils)
    monkeypatch.setitem(sys.modules, "vllm.v1.engine.async_llm", async_llm_module)
    monkeypatch.setenv("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
    return captured


def test_official_engine_uses_frozen_runtime_and_continuum_policy(monkeypatch) -> None:
    captured = _install_fake_vllm(monkeypatch, version="0.1.dev9+g316a58794")
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.importlib.metadata.version",
        lambda name: "0.1.dev9+g316a58794.cu124" if name == "vllm" else "",
    )
    result = create_calibration_asyncllm({"system_id": "CONTINUUM_OFFICIAL"})
    assert result.output_handler is None
    assert captured["scheduling_policy"] == "continuum"


def test_project_engine_keeps_pinned_runtime_without_official_policy(monkeypatch) -> None:
    captured = _install_fake_vllm(monkeypatch, version="0.27.1")
    result = create_calibration_asyncllm({"system_id": "NATIVE"})
    assert result.output_handler is None
    assert "scheduling_policy" not in captured


def test_official_engine_rejects_project_vllm(monkeypatch) -> None:
    _install_fake_vllm(monkeypatch, version="0.27.1")
    with pytest.raises(CalibrationRunnerError, match="Official Continuum"):
        create_calibration_asyncllm({"system_id": "CONTINUUM_OFFICIAL"})


def test_official_engine_rejects_non_source_built_distribution(monkeypatch) -> None:
    _install_fake_vllm(monkeypatch, version="0.1.dev9+g316a58794")
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.importlib.metadata.version",
        lambda _name: "0.1.dev9+g316a58794",
    )
    with pytest.raises(CalibrationRunnerError, match="Official Continuum"):
        create_calibration_asyncllm({"system_id": "CONTINUUM_OFFICIAL"})


def test_official_engine_rejects_incompatible_precompiled_distribution(
    monkeypatch,
) -> None:
    _install_fake_vllm(monkeypatch, version="0.1.dev9+g316a58794")
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.importlib.metadata.version",
        lambda _name: "0.1.dev9+g316a58794.precompiled",
    )
    with pytest.raises(CalibrationRunnerError, match="Official Continuum"):
        create_calibration_asyncllm({"system_id": "CONTINUUM_OFFICIAL"})


def test_official_dependency_identity_accepts_frozen_versions(monkeypatch) -> None:
    versions = {
        "vllm": "0.1.dev9+g316a58794.cu124",
        "transformers": "4.55.2",
        "tokenizers": "0.21.4",
    }
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.importlib.metadata.version",
        versions.__getitem__,
    )
    assert validate_official_dependency_identity() == versions


def test_official_dependency_identity_rejects_transformers_5(monkeypatch) -> None:
    versions = {
        "vllm": "0.1.dev9+g316a58794.cu124",
        "transformers": "5.24.1",
        "tokenizers": "0.23.3",
    }
    monkeypatch.setattr(
        "kvopt.workload.phase5_calibration_runner.importlib.metadata.version",
        versions.__getitem__,
    )
    with pytest.raises(CalibrationRunnerError, match="transformers=5.24.1"):
        validate_official_dependency_identity()


def test_official_tokenizer_compatibility_requires_consumed_api(monkeypatch) -> None:
    transformers = ModuleType("transformers")

    class AutoTokenizer:
        @staticmethod
        def from_pretrained(*_args, **_kwargs):
            return SimpleNamespace(all_special_tokens_extended=[])

    transformers.AutoTokenizer = AutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    assert validate_official_tokenizer_compatibility()[
        "all_special_tokens_extended"
    ] is True


def test_official_tokenizer_compatibility_rejects_missing_api(monkeypatch) -> None:
    transformers = ModuleType("transformers")

    class AutoTokenizer:
        @staticmethod
        def from_pretrained(*_args, **_kwargs):
            return SimpleNamespace()

    transformers.AutoTokenizer = AutoTokenizer
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    with pytest.raises(CalibrationRunnerError, match="tokenizer API"):
        validate_official_tokenizer_compatibility()


def _run_contract(system_id: str) -> dict[str, object]:
    requests = [
        {
            "request_id": "program-1:turn:1",
            "program_id": "program-1",
            "session_id": "session-1",
            "token_ids": [1, 2, 3],
        },
        {
            "request_id": "program-1:turn:2",
            "program_id": "program-1",
            "session_id": "session-1",
            "token_ids": [1, 2, 3, 4],
        },
        {
            "request_id": "program-2:turn:1",
            "program_id": "program-2",
            "session_id": "session-2",
            "token_ids": [5, 6],
        },
    ]
    return {
        "system_id": system_id,
        "request_inputs": requests,
        "expected_native_enqueue_order": [
            row["request_id"] for row in requests
        ],
        "logical_arrival_seconds_by_request": {
            row["request_id"]: float(index)
            for index, row in enumerate(requests)
        },
        "controller_timers": [{
            "predecessor_request_id": "program-1:turn:1",
            "successor_request_id": "program-1:turn:2",
        }],
    }


def test_official_request_inputs_bind_stable_program_job_id() -> None:
    class Sampling:
        extra_args = None

        def clone(self):
            return Sampling()

    original = Sampling()
    requests = build_calibration_request_inputs(
        run_contract=_run_contract("CONTINUUM_OFFICIAL"),
        sampling_params=original,
    )
    assert original.extra_args is None
    assert requests["program-1:turn:1"].sampling_params.extra_args == {
        "job_id": "program-1"
    }
    assert requests["program-1:turn:2"].sampling_params.extra_args == {
        "job_id": "program-1"
    }
    assert requests["program-2:turn:1"].sampling_params.extra_args == {
        "job_id": "program-2"
    }
    assert len({id(row.sampling_params) for row in requests.values()}) == 3


def test_project_request_inputs_do_not_inject_official_job_id() -> None:
    sampling = object()
    requests = build_calibration_request_inputs(
        run_contract=_run_contract("NATIVE"),
        sampling_params=sampling,
    )
    assert all(row.sampling_params is sampling for row in requests.values())
