"""Pinned same-core runtime installation for Phase 5E Part A.

This module deliberately does not construct synthetic A3 state.  The caller
must supply the reviewed retention integration populated from live request
lifecycle evidence.  Installation fails closed before touching vLLM when the
pinned source identity or EngineCore ownership differs from the reviewed
contract.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import threading
from collections.abc import Mapping, Sequence
from functools import wraps
from pathlib import Path

from kvopt.continuum.clock import Clock
from kvopt.continuum.config import RetentionMode, SchedulerMode
from kvopt.continuum.scheduler import ContinuumSchedulingPolicy
from kvopt.continuum.types import ProgramIdentity, RequestIdentity
from kvopt.profiling.experiment_events import ExperimentEvent
from kvopt.runtime.vllm.continuum_observation import (
    ObservationAvailability,
    snapshot_request_blocks,
)
from kvopt.runtime.vllm.observer import install_retention_hook, install_scheduler_hook

from .phase5_dva_native_provider import (
    install_production_provider,
    production_provider_status,
)

PINNED_VLLM_SOURCE_SHA256 = {
    "vllm.v1.core.block_pool": ("51cad2fd425128a0ff433ca4685acfc022e40659153ea5d7180fc586e1eebb6c"),
    "vllm.v1.core.kv_cache_manager": (
        "70f7f608c0963af155540630a5633483e5c19c0c0280dfd621760d5db2a419a6"
    ),
    "vllm.v1.core.sched.scheduler": (
        "c67bda2886b52865ddafabaae7d797c359e930752f374421a33e537d94a5f45a"
    ),
}


class Phase5ENativeRuntimeError(RuntimeError):
    """The live runtime cannot satisfy the reviewed same-core contract."""


def validate_pinned_vllm_source_identity() -> dict[str, str]:
    """Hash the three reviewed vLLM modules from their installed locations."""

    observed: dict[str, str] = {}
    for module_name, expected_sha256 in PINNED_VLLM_SOURCE_SHA256.items():
        module = importlib.import_module(module_name)
        source_path_value = getattr(module, "__file__", None)
        if not isinstance(source_path_value, str) or not source_path_value:
            raise Phase5ENativeRuntimeError(
                f"pinned vLLM source path is unavailable: {module_name}"
            )
        source_path = Path(source_path_value)
        if not source_path.is_file():
            raise Phase5ENativeRuntimeError(
                f"pinned vLLM source file is unavailable: {module_name}"
            )
        observed_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
        if observed_sha256 != expected_sha256:
            raise Phase5ENativeRuntimeError(f"pinned vLLM source identity mismatch: {module_name}")
        observed[module_name] = observed_sha256
    return observed


class Phase5ERuntimeEventSource:
    """Thread-safe append-only evidence source owned by one EngineCore."""

    def __init__(self) -> None:
        self._rows: list[dict[str, object]] = []
        self._lock = threading.Lock()
        self._installation_report: dict[str, object] | None = None
        self._runtime_integration: object | None = None

    def emit(self, event: ExperimentEvent | Mapping[str, object]) -> None:
        """Append one immutable event and assign its stable stream index."""

        if isinstance(event, ExperimentEvent):
            row: dict[str, object] = {
                "event_type": event.event_type,
                "timestamp": event.timestamp,
                "clock_domain": event.clock_domain,
                "source": event.source,
                "native_request_id": event.native_request_id,
                "program_id": (None if event.program_id is None else event.program_id.value),
                "request_id": (None if event.request_id is None else event.request_id.value),
                "prefix_id": (None if event.prefix_id is None else event.prefix_id.canonical_value),
                "payload": event.payload.to_dict(),
            }
        elif isinstance(event, Mapping):
            row = dict(event)
            if "event_index" in row:
                raise Phase5ENativeRuntimeError("runtime event producer cannot assign event_index")
            if not isinstance(row.get("event_type"), str):
                raise Phase5ENativeRuntimeError("runtime event_type is missing")
            if not isinstance(row.get("payload"), Mapping):
                raise Phase5ENativeRuntimeError("runtime event payload is missing")
        else:
            raise TypeError("runtime event must be ExperimentEvent or Mapping")
        with self._lock:
            row["event_index"] = len(self._rows)
            self._rows.append(row)

    def snapshot(self) -> Sequence[Mapping[str, object]]:
        """Return a detached complete prefix for fail-closed evaluation."""

        with self._lock:
            return tuple(dict(row) for row in self._rows)

    def installation_report(self) -> Mapping[str, object]:
        """Return the verified installation identity or fail closed."""

        with self._lock:
            if self._installation_report is None:
                raise Phase5ENativeRuntimeError(
                    "runtime event source is not attached to a controlled A3 hook"
                )
            return dict(self._installation_report)

    def runtime_integration(self) -> object:
        with self._lock:
            if self._runtime_integration is None:
                raise Phase5ENativeRuntimeError("runtime integration is not installed")
            return self._runtime_integration

    def _mark_installed(self, report: Mapping[str, object], integration: object) -> None:
        with self._lock:
            if self._installation_report is not None:
                raise Phase5ENativeRuntimeError("runtime event source is already installed")
            self._installation_report = dict(report)
            self._runtime_integration = integration


def _install_terminal_snapshot_hook(
    *, scheduler: object, integration: object, clock: Clock
) -> tuple[type[object], object]:
    """Capture request BlockTable and hashes immediately before Native cleanup."""

    scheduler_class = type(scheduler)
    if getattr(scheduler_class, "_kvopt_phase5_terminal_snapshot_installed", False):
        raise Phase5ENativeRuntimeError("terminal snapshot hook is already installed")
    original = getattr(scheduler_class, "_free_request", None)
    if not callable(original):
        raise Phase5ENativeRuntimeError("Scheduler._free_request is unavailable")
    program_for = getattr(integration, "program_for_internal_request", None)
    observe = getattr(integration, "observe_terminal_request_snapshot", None)
    if not callable(program_for) or not callable(observe):
        raise Phase5ENativeRuntimeError("live A3 integration lacks terminal snapshot callbacks")

    @wraps(original)
    def wrapped(receiver: object, request: object, *args: object, **kwargs: object):
        if receiver is scheduler:
            internal_id = getattr(request, "request_id", None)
            if not isinstance(internal_id, str) or not internal_id:
                raise Phase5ENativeRuntimeError("terminal Native request identity is unavailable")
            program_id = program_for(internal_id)
            if not isinstance(program_id, ProgramIdentity):
                raise Phase5ENativeRuntimeError("terminal Native request lacks Program identity")
            manager = getattr(receiver, "kv_cache_manager", None)
            snapshot = snapshot_request_blocks(
                manager,
                request_id=RequestIdentity(internal_id),
                program_id=program_id,
            )
            if snapshot.availability is not ObservationAvailability.AVAILABLE:
                raise Phase5ENativeRuntimeError(
                    f"terminal BlockTable is unavailable: {snapshot.reason}"
                )
            blocks = tuple(block for group in snapshot.block_groups for block in group)
            if not blocks or any(block.is_null for block in blocks):
                raise Phase5ENativeRuntimeError(
                    "terminal BlockTable is empty or contains the reserved null block"
                )
            observe(
                snapshot,
                observed_at=clock.now(),
                native_hash_process_id=str(os.getpid()),
                native_hash_block_size=_native_block_size(manager),
            )
        return original(receiver, request, *args, **kwargs)

    scheduler_class._free_request = wrapped
    scheduler_class._kvopt_phase5_terminal_snapshot_installed = True
    return scheduler_class, original


def _restore_terminal_snapshot_hook(owner: type[object], original: object) -> None:
    owner._free_request = original
    owner._kvopt_phase5_terminal_snapshot_installed = False


def _native_hashes(request: object) -> list[str]:
    values = getattr(request, "block_hashes", None)
    if not isinstance(values, list):
        raise Phase5ENativeRuntimeError("Native APC hash chain is unavailable")
    result = []
    for value in values:
        if type(value) is not bytes or len(value) != 32:
            raise Phase5ENativeRuntimeError("Native APC block hash is invalid")
        result.append(value.hex())
    return result


def _native_block_size(kv_cache_manager: object) -> int:
    config = getattr(kv_cache_manager, "kv_cache_config", None)
    groups = getattr(config, "kv_cache_groups", None)
    if not isinstance(groups, list) or not groups:
        raise Phase5ENativeRuntimeError("Native KV cache groups are unavailable")
    sizes = {
        getattr(getattr(group, "kv_cache_spec", None), "block_size", None)
        for group in groups
    }
    if (
        len(sizes) != 1
        or any(isinstance(value, bool) or not isinstance(value, int) for value in sizes)
        or next(iter(sizes)) <= 0
    ):
        raise Phase5ENativeRuntimeError("Native KV block size is not uniform")
    return next(iter(sizes))


def _install_native_request_observation_hook(
    *,
    kv_cache_manager: object,
    integration: object,
    event_source: Phase5ERuntimeEventSource,
    clock: Clock,
) -> tuple[type[object], object]:
    """Observe Native APC results without changing cache policy or allocation."""

    manager_class = type(kv_cache_manager)
    marker = "_kvopt_phase5_native_observation_installed"
    if getattr(manager_class, marker, False):
        raise Phase5ENativeRuntimeError(
            "Native request observation hook is already installed"
        )
    original = getattr(manager_class, "get_computed_blocks", None)
    logical_for = getattr(integration, "logical_for_internal_request", None)
    program_for = getattr(integration, "program_for_internal_request", None)
    if (
        not callable(original)
        or not callable(logical_for)
        or not callable(program_for)
    ):
        raise Phase5ENativeRuntimeError("Native request observation seam is unavailable")

    @wraps(original)
    def wrapped(receiver: object, request: object, *args: object, **kwargs: object):
        result = original(receiver, request, *args, **kwargs)
        if receiver is kv_cache_manager:
            if not isinstance(result, tuple) or len(result) != 3:
                raise Phase5ENativeRuntimeError("Native APC observation shape differs")
            cached = result[1]
            shared_prefix_boundary = result[2]
            internal_id = getattr(request, "request_id", None)
            prompt_tokens = getattr(request, "num_tokens", None)
            block_size = _native_block_size(receiver)
            if (
                isinstance(cached, bool)
                or not isinstance(cached, int)
                or cached < 0
                or isinstance(shared_prefix_boundary, bool)
                or not isinstance(shared_prefix_boundary, int)
                or shared_prefix_boundary < 0
                or not isinstance(internal_id, str)
                or not internal_id
                or isinstance(prompt_tokens, bool)
                or not isinstance(prompt_tokens, int)
                or prompt_tokens < 0
            ):
                raise Phase5ENativeRuntimeError("Native APC observation is invalid")
            logical = logical_for(internal_id)
            program = program_for(internal_id)
            event_source.emit(
                {
                    "event_type": "VLLM_NATIVE_REQUEST_OBSERVATION",
                    "timestamp": clock.now(),
                    "clock_domain": "ENGINE_CORE_MONOTONIC",
                    "request_id": logical,
                    "program_id": program.value,
                    "payload": {
                        "native_prompt_tokens": prompt_tokens,
                        "native_cached_prefix_tokens": cached,
                        "native_shared_prefix_boundary": shared_prefix_boundary,
                        "native_apc_block_hashes": _native_hashes(request),
                        "native_hash_block_size": block_size,
                        "native_hash_process_id": str(os.getpid()),
                        "native_hash_function": "SHA256_CBOR_BYTES",
                        "source": "PROJECT_KV_CACHE_MANAGER_GET_COMPUTED_BLOCKS",
                    },
                }
            )
        return result

    manager_class.get_computed_blocks = wrapped
    setattr(manager_class, marker, True)
    return manager_class, original


def _restore_native_request_observation_hook(
    owner: type[object], original: object
) -> None:
    owner.get_computed_blocks = original
    owner._kvopt_phase5_native_observation_installed = False


def install_phase5e_a3_runtime(
    *,
    engine_core: object,
    scheduler: object,
    kv_cache_manager: object,
    block_pool: object,
    integration: object,
    clock: Clock,
    event_source: Phase5ERuntimeEventSource,
) -> dict[str, object]:
    """Install controlled A3 selection on one verified in-process EngineCore.

    ``integration`` must be the reviewed live A3 integration and must emit its
    decision binding, selection plan and physical outcome to ``event_source``.
    This function never supplies an LRU or empty-state fallback.
    """

    if getattr(engine_core, "scheduler", None) is not scheduler:
        raise Phase5ENativeRuntimeError("Scheduler is not owned by the EngineCore")
    if getattr(scheduler, "kv_cache_manager", None) is not kv_cache_manager:
        raise Phase5ENativeRuntimeError("KVCacheManager is not owned by the Scheduler")
    if getattr(kv_cache_manager, "block_pool", None) is not block_pool:
        raise Phase5ENativeRuntimeError("BlockPool is not owned by the KVCacheManager")
    if not callable(getattr(integration, "apply_pressure", None)) or not callable(
        getattr(integration, "observe_native_eviction", None)
    ):
        raise Phase5ENativeRuntimeError("live A3 integration contract is incomplete")
    if not callable(getattr(integration, "a3_retention_input_manifest", None)):
        raise Phase5ENativeRuntimeError(
            "live A3 integration lacks the unified retention input manifest"
        )
    integration_source = getattr(integration, "event_source", None)
    if integration_source is not event_source:
        raise Phase5ENativeRuntimeError(
            "live A3 integration is not bound to the same runtime event source"
        )
    if hasattr(engine_core, "kvopt_phase5_event_source"):
        raise Phase5ENativeRuntimeError("EngineCore runtime event source is already installed")

    source_hashes = validate_pinned_vllm_source_identity()
    engine_core.kvopt_phase5_event_source = event_source
    terminal_owner: type[object] | None = None
    terminal_original: object | None = None
    try:
        install_production_provider(
            integration=integration,
            engine_core=engine_core,
            scheduler=scheduler,
            kv_cache_manager=kv_cache_manager,
            block_pool=block_pool,
        )
        terminal_owner, terminal_original = _install_terminal_snapshot_hook(
            scheduler=scheduler,
            integration=integration,
            clock=clock,
        )
        install_retention_hook(
            mode=RetentionMode.CONTROLLED,
            integration=integration,
            clock=clock,
        )
        if getattr(integration, "foundation_mode", None) == "FULL_SYSTEM_DIAGNOSTIC_V1":
            install_scheduler_hook(
                mode=SchedulerMode.CONTROLLED,
                runtime=integration,
                policy=ContinuumSchedulingPolicy(),
            )
    except BaseException:
        if terminal_owner is not None and terminal_original is not None:
            _restore_terminal_snapshot_hook(terminal_owner, terminal_original)
        del engine_core.kvopt_phase5_event_source
        raise
    report = {
        "status": "PASS",
        "mode": "CONTROLLED_A3",
        "same_engine_core": True,
        "terminal_snapshot_boundary": "Scheduler._free_request:BEFORE_NATIVE_CALL",
        "source_sha256": source_hashes,
        "dva_er_production_provider": production_provider_status(integration),
    }
    event_source._mark_installed(report, integration)
    return report


def install_phase5_calibration_runtime(
    *,
    system_id: str,
    engine_core: object,
    scheduler: object,
    kv_cache_manager: object,
    block_pool: object,
    integration: object,
    clock: Clock,
    event_source: Phase5ERuntimeEventSource,
) -> dict[str, object]:
    """Install one project-side Calibration arm on its real EngineCore.

    Official Continuum has a separately pinned environment and DVA-ER needs its
    controller-timer selector; neither may silently use this project-side path.
    """

    if system_id not in {
        "NATIVE",
        "CONTINUUM_ADAPTED",
        "A1_ORIGINAL",
        "A3_SUFFIX",
        "DVA_ER_V1",
    }:
        raise Phase5ENativeRuntimeError(
            "Calibration system lacks this production runtime implementation"
        )
    if getattr(integration, "system_id", None) != system_id:
        raise Phase5ENativeRuntimeError("Calibration integration system identity mismatch")
    if getattr(engine_core, "scheduler", None) is not scheduler:
        raise Phase5ENativeRuntimeError("Scheduler is not owned by the EngineCore")
    if getattr(scheduler, "kv_cache_manager", None) is not kv_cache_manager:
        raise Phase5ENativeRuntimeError("KVCacheManager is not owned by the Scheduler")
    if getattr(kv_cache_manager, "block_pool", None) is not block_pool:
        raise Phase5ENativeRuntimeError("BlockPool is not owned by the KVCacheManager")
    if hasattr(engine_core, "kvopt_phase5_event_source"):
        raise Phase5ENativeRuntimeError("EngineCore runtime event source is already installed")

    source_hashes = validate_pinned_vllm_source_identity()
    engine_core.kvopt_phase5_event_source = event_source
    terminal_owner: type[object] | None = None
    terminal_original: object | None = None
    allocation_owner: type[object] | None = None
    allocation_original: object | None = None
    observation_owner: type[object] | None = None
    observation_original: object | None = None
    try:
        observation_owner, observation_original = _install_native_request_observation_hook(
            kv_cache_manager=kv_cache_manager,
            integration=integration,
            event_source=event_source,
            clock=clock,
        )
        terminal_owner, terminal_original = _install_terminal_snapshot_hook(
            scheduler=scheduler,
            integration=integration,
            clock=clock,
        )
        if system_id != "NATIVE":
            install_production_provider(
                integration=integration,
                engine_core=engine_core,
                scheduler=scheduler,
                kv_cache_manager=kv_cache_manager,
                block_pool=block_pool,
            )
            if system_id == "DVA_ER_V1":
                allocation_owner = type(kv_cache_manager)
                allocation_original = getattr(allocation_owner, "allocate_slots", None)
                if not callable(allocation_original):
                    raise Phase5ENativeRuntimeError(
                        "KVCacheManager.allocate_slots is unavailable"
                    )

                def allocate_slots(receiver: object, request: object, *args: object, **kwargs: object):
                    bind = getattr(integration, "bind_dva_allocation_request", None)
                    request_id = getattr(request, "request_id", None)
                    if not callable(bind) or not isinstance(request_id, str):
                        raise Phase5ENativeRuntimeError(
                            "DVA allocation lacks request identity binding"
                        )
                    bind(request_id)
                    return allocation_original(receiver, request, *args, **kwargs)

                allocation_owner.allocate_slots = allocate_slots
        install_retention_hook(
            mode=(
                RetentionMode.NATIVE
                if system_id == "NATIVE"
                else RetentionMode.CONTROLLED
            ),
            integration=integration,
            clock=clock,
        )
        if getattr(integration, "foundation_mode", None) == "FULL_SYSTEM_DIAGNOSTIC_V1":
            install_scheduler_hook(
                mode=SchedulerMode.CONTROLLED,
                runtime=integration,
                policy=ContinuumSchedulingPolicy(),
            )
    except BaseException:
        if observation_owner is not None and observation_original is not None:
            _restore_native_request_observation_hook(
                observation_owner, observation_original
            )
        if terminal_owner is not None and terminal_original is not None:
            _restore_terminal_snapshot_hook(terminal_owner, terminal_original)
        if allocation_owner is not None and allocation_original is not None:
            allocation_owner.allocate_slots = allocation_original
        del engine_core.kvopt_phase5_event_source
        raise
    report = {
        "status": "PASS",
        "mode": "PHASE5_SWE_CALIBRATION",
        "system_id": system_id,
        "policy_id": getattr(integration, "policy_id", None),
        "same_engine_core": True,
        "terminal_snapshot_boundary": "Scheduler._free_request:BEFORE_NATIVE_CALL",
        "source_sha256": source_hashes,
        "native_execution_architecture": "ENGINE_CORE_PLUGIN_UTILITY_RPC_V1",
        "native_request_observation": (
            "PROJECT_KV_CACHE_MANAGER_GET_COMPUTED_BLOCKS"
        ),
        "foundation_mode": getattr(integration, "foundation_mode", None),
        "program_aware_scheduler": (
            "CONTROLLED_CONTINUUM_POLICY"
            if getattr(integration, "foundation_mode", None)
            == "FULL_SYSTEM_DIAGNOSTIC_V1"
            else "NOT_INSTALLED"
        ),
        "foundation_report": (
            dict(integration._foundation.report())
            if getattr(integration, "_foundation", None) is not None
            else None
        ),
    }
    event_source._mark_installed(report, integration)
    return report
