"""M1-approved Full-system A0 foundation for the Phase 5 diagnostic only."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from kvopt.continuum.clock import Clock
from kvopt.continuum.events import (
    BlockEvicted,
    BlocksObserved,
    RequestAdmitted,
    RequestArrived,
    TurnFinished,
)
from kvopt.continuum.runtime import RuntimeCoordinator, build_runtime
from kvopt.continuum.scheduler import ContinuumSchedulingPolicy
from kvopt.continuum.snapshots import EvictedRequestQueueDelayRecord, SchedulingCandidate
from kvopt.continuum.types import (
    BlockIdentity,
    InputProvenance,
    InputSource,
    PrefillContextTokenCountRecord,
    PrefixIdentity,
    ProgramIdentity,
    RequestIdentity,
)
from kvopt.profiling.experiment_events import ExperimentEventSink

CONTRACT_PATH = Path(__file__).parents[3] / (
    "configs/phase5/phase5-a0-full-system-diagnostic-v1.json"
)
CONTRACT_SCHEMA = "phase5.a0_full_system_diagnostic.v1"
PROJECT_SYSTEMS = frozenset({"CONTINUUM_ADAPTED", "A3_SUFFIX"})


class Phase5A0FoundationError(RuntimeError):
    """The diagnostic contract cannot be installed without semantic drift."""


def load_diagnostic_contract(path: Path = CONTRACT_PATH) -> Mapping[str, object]:
    raw = path.read_bytes()
    value = json.loads(raw)
    if not isinstance(value, Mapping):
        raise Phase5A0FoundationError("diagnostic contract must be an object")
    if value.get("schema_version") != CONTRACT_SCHEMA or value.get("status") != "M1_APPROVED":
        raise Phase5A0FoundationError("diagnostic contract is not M1-approved v1")
    return {**value, "file_sha256": hashlib.sha256(raw).hexdigest()}


class Phase5ApproximatePrefillReloadProvider:
    """Explicit provider for the approved 0.01-second diagnostic approximation."""

    def __init__(
        self,
        *,
        event_sink: ExperimentEventSink,
        clock: Clock,
        estimate_seconds: float = 0.01,
    ) -> None:
        if not callable(getattr(event_sink, "emit", None)):
            raise TypeError("event_sink must provide emit")
        if estimate_seconds != 0.01:
            raise Phase5A0FoundationError("diagnostic PrefillReload must be 0.01 seconds")
        self._event_sink = event_sink
        self._clock = clock
        self._estimate_seconds = estimate_seconds
        self.call_count = 0

    def estimate(self, token_count: int) -> tuple[float, InputProvenance]:
        if isinstance(token_count, bool) or not isinstance(token_count, int) or token_count <= 0:
            raise Phase5A0FoundationError(
                "observed positive context token count is required"
            )
        self.call_count += 1
        provenance = InputProvenance(
            InputSource.APPROXIMATED,
            "M1-approved Phase 5 diagnostic constant; no CUDA profile measurement",
        )
        from kvopt.profiling.experiment_events import ExperimentEvent

        self._event_sink.emit(
            ExperimentEvent.create(
                event_type="PREFILL_RELOAD_PROVIDER_QUERIED",
                timestamp=self._clock.now(),
                clock_domain="continuum_lifecycle",
                source="phase5.a0_diagnostic.prefill_reload_provider",
                payload={
                    "provider_id": "PHASE5_DIAGNOSTIC_APPROXIMATED_CONSTANT_0P01_V1",
                    "context_token_count": token_count,
                    "estimate_seconds": self._estimate_seconds,
                    "provenance": "APPROXIMATED",
                    "cuda_profile_measured": False,
                    "call_index": self.call_count,
                },
            )
        )
        return self._estimate_seconds, provenance


@dataclass(frozen=True, slots=True)
class TerminalDecision:
    prefix_id: PrefixIdentity
    entry: object | None
    terminal_program: bool


class Phase5A0FullSystemFoundation:
    """Connect existing Continuum mechanisms to one EngineCore runtime state."""

    def __init__(self, *, clock: Clock, event_sink: ExperimentEventSink) -> None:
        contract = load_diagnostic_contract()
        history = contract["history"]
        cold_start = contract["cold_start"]
        if not isinstance(history, Mapping) or not isinstance(cold_start, Mapping):
            raise Phase5A0FoundationError("diagnostic contract sections are malformed")
        self.contract = contract
        self._event_sink = event_sink
        self.provider = Phase5ApproximatePrefillReloadProvider(
            event_sink=event_sink,
            clock=clock,
        )
        self.runtime: RuntimeCoordinator = build_runtime(
            clock=clock,
            prefill_reload_provider=self.provider,
            default_ttl_seconds=float(cold_start["default_ttl_seconds"]),
            duration_history_threshold=int(history["duration_history_threshold"]),
            queue_delay_window_size=int(history["queue_delay_window_size"]),
            experiment_event_sink=event_sink,
            history_observation_enabled=True,
        )
        self.scheduler_policy = ContinuumSchedulingPolicy()
        self._clock = clock
        self._program_by_request: dict[str, ProgramIdentity] = {}
        self._terminal_request_ids: set[str] = set()
        self._arrived: set[str] = set()
        self._admitted: set[str] = set()
        self._arrival_timestamp: dict[str, float] = {}
        self._next_request_by_request: dict[str, str] = {}
        self._evicted_prefixes_by_followup: dict[
            str, dict[PrefixIdentity, set[BlockIdentity]]
        ] = {}
        self._predecessor_by_followup_prefix: dict[
            tuple[str, PrefixIdentity], str
        ] = {}
        self._scheduler_call_count = 0

    @property
    def retention(self):
        return self.runtime.retention

    def configure(
        self,
        *,
        ordered_request_ids: Sequence[str],
        program_by_request: Mapping[str, ProgramIdentity],
    ) -> None:
        if set(ordered_request_ids) != set(program_by_request):
            raise Phase5A0FoundationError("request order and Program map differ")
        self._program_by_request = dict(program_by_request)
        requests_by_program: dict[ProgramIdentity, list[str]] = {}
        for request_id in ordered_request_ids:
            requests_by_program.setdefault(program_by_request[request_id], []).append(
                request_id
            )
        self._next_request_by_request = {
            current: following
            for requests in requests_by_program.values()
            for current, following in pairwise(requests)
        }
        self._terminal_request_ids = {
            requests[-1] for requests in requests_by_program.values()
        }

    def request_arrived(self, logical_request_id: str) -> None:
        program = self._program(logical_request_id)
        if logical_request_id in self._arrived:
            raise Phase5A0FoundationError("request arrival is duplicated")
        timestamp = self._clock.now()
        self.runtime.handle(
            RequestArrived(program, RequestIdentity(logical_request_id), timestamp)
        )
        self._arrival_timestamp[logical_request_id] = timestamp
        self._arrived.add(logical_request_id)

    def request_admitted(self, logical_request_id: str) -> None:
        program = self._program(logical_request_id)
        if logical_request_id not in self._arrived:
            raise Phase5A0FoundationError("admission precedes request arrival")
        if logical_request_id in self._admitted:
            return
        timestamp = self._clock.now()
        self.runtime.record_native_queue_observation(
            program_id=program,
            request_id=RequestIdentity(logical_request_id),
            queued_timestamp=self._arrival_timestamp[logical_request_id],
            scheduled_timestamp=timestamp,
            clock_domain="continuum_lifecycle",
        )
        self.runtime.handle(
            RequestAdmitted(program, RequestIdentity(logical_request_id), timestamp)
        )
        evicted_prefixes = self._evicted_prefixes_by_followup.pop(
            logical_request_id, {}
        )
        if evicted_prefixes:
            self.runtime.record_queue_delay(
                EvictedRequestQueueDelayRecord(
                    program_id=program,
                    request_id=RequestIdentity(logical_request_id),
                    arrival_timestamp=self._arrival_timestamp[logical_request_id],
                    admission_timestamp=timestamp,
                )
            )
            from kvopt.profiling.experiment_events import ExperimentEvent

            self._event_sink.emit(
                ExperimentEvent.create(
                    event_type="EVICTED_PREFIX_FOLLOWUP_QUEUE_DELAY_BOUND",
                    timestamp=timestamp,
                    clock_domain="continuum_lifecycle",
                    source="phase5.a0_diagnostic.queue_delay_eligibility",
                    program_id=program,
                    request_id=RequestIdentity(logical_request_id),
                    payload={
                        "followup_request_id": logical_request_id,
                        "eligible_prefixes": [
                            {
                                "prefix_id": prefix.canonical_value,
                                "predecessor_request_id": (
                                    self._predecessor_by_followup_prefix.pop(
                                        (logical_request_id, prefix)
                                    )
                                ),
                                "evicted_block_ids": [
                                    block.block_id for block in sorted(
                                        blocks, key=lambda value: value.block_id
                                    )
                                ],
                            }
                            for prefix, blocks in sorted(
                                evicted_prefixes.items(),
                                key=lambda item: item[0].canonical_value,
                            )
                        ],
                        "eligibility": (
                            "FROZEN_SUCCESSOR_OF_REQUEST_WITH_OBSERVED_"
                            "REUSABLE_PREFIX_BLOCK_EVICTION"
                        ),
                    },
                )
            )
        self._admitted.add(logical_request_id)

    def scheduler_candidates(
        self, logical_request_ids: tuple[str, ...]
    ) -> tuple[SchedulingCandidate, ...]:
        self._scheduler_call_count += 1
        return self.runtime.scheduler_candidates(
            tuple(RequestIdentity(value) for value in logical_request_ids)
        )

    def terminal(
        self,
        *,
        logical_request_id: str,
        prefix_id: PrefixIdentity,
        block_ids: tuple[BlockIdentity, ...],
        context_token_count: int,
        observed_at: float,
    ) -> TerminalDecision:
        program = self._program(logical_request_id)
        request = RequestIdentity(logical_request_id)
        self.runtime.handle(
            BlocksObserved(program, request, prefix_id, block_ids, observed_at)
        )
        self.runtime.record_prefill_context_token_count(
            PrefillContextTokenCountRecord(
                program_id=program,
                request_id=request,
                prefix_id=prefix_id,
                token_count=context_token_count,
                provenance=InputProvenance(InputSource.NATIVE),
            )
        )
        terminal_program = logical_request_id in self._terminal_request_ids
        self.runtime.handle(
            TurnFinished(
                program_id=program,
                request_id=request,
                finish_timestamp=observed_at,
                is_terminal=terminal_program,
                next_tool_type=None,
            )
        )
        entry = next(
            (
                value
                for value in self.retention.planning_snapshots()
                if value.program_id == program and value.prefix_id == prefix_id
            ),
            None,
        )
        if not terminal_program and entry is None:
            raise Phase5A0FoundationError("dynamic TTL decision did not enter retention")
        return TerminalDecision(prefix_id, entry, terminal_program)

    def block_evicted(self, block_id: BlockIdentity) -> None:
        affected_entries = tuple(
            entry
            for entry in self.retention.planning_snapshots()
            if block_id in entry.block_ids
        )
        self.runtime.handle(BlockEvicted(block_id, self._clock.now()))
        for entry in affected_entries:
            predecessor = entry.ttl_decision.request_id.value
            followup = self._next_request_by_request.get(predecessor)
            if followup is None:
                continue
            by_prefix = self._evicted_prefixes_by_followup.setdefault(followup, {})
            by_prefix.setdefault(entry.prefix_id, set()).add(block_id)
            self._predecessor_by_followup_prefix[(followup, entry.prefix_id)] = (
                predecessor
            )

    def report(self) -> Mapping[str, object]:
        return {
            "contract_id": self.contract["contract_id"],
            "contract_file_sha256": self.contract["file_sha256"],
            "dynamic_ttl_call_path": "RUNTIME_COORDINATOR_TO_ESTIMATE_TTL",
            "cold_start_fallback_seconds": 30.0,
            "empirical_history_branch": "NOT_PROVEN_UNTIL_RUNTIME_EVENT",
            "prefill_provider_id": "PHASE5_DIAGNOSTIC_APPROXIMATED_CONSTANT_0P01_V1",
            "prefill_provider_call_count": self.provider.call_count,
            "scheduler_mode": "CONTROLLED",
            "scheduler_policy": type(self.scheduler_policy).__name__,
            "scheduler_call_count": self._scheduler_call_count,
        }

    def _program(self, logical_request_id: str) -> ProgramIdentity:
        try:
            return self._program_by_request[logical_request_id]
        except KeyError as error:
            raise Phase5A0FoundationError(
                "request lacks workload-supplied Program identity"
            ) from error


__all__ = [
    "CONTRACT_PATH",
    "PROJECT_SYSTEMS",
    "Phase5A0FoundationError",
    "Phase5A0FullSystemFoundation",
    "Phase5ApproximatePrefillReloadProvider",
    "load_diagnostic_contract",
]
