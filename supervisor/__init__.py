"""Neuro-Symbolic Supervisor Microkernel and Ephemeral Child Workers."""

from supervisor.kernel import (
    ConflictRecord,
    LLMCallMetrics,
    LocalMLXClient,
    ParsedIntent,
    SupervisorKernel,
    SupervisorTrace,
)
from supervisor.presets import (
    SCENARIO_PRESETS,
    ScenarioPreset,
    get_preset,
    list_presets,
    list_presets_as_dicts,
)
from supervisor.workers import (
    DEPARTMENT_SERVER_MAP,
    EphemeralWorker,
    WorkerResult,
    WorkerTask,
    run_scoped_worker,
    run_workers_parallel,
)

__all__ = [
    "ConflictRecord",
    "DEPARTMENT_SERVER_MAP",
    "EphemeralWorker",
    "LLMCallMetrics",
    "LocalMLXClient",
    "ParsedIntent",
    "SCENARIO_PRESETS",
    "ScenarioPreset",
    "SupervisorKernel",
    "SupervisorTrace",
    "WorkerResult",
    "WorkerTask",
    "get_preset",
    "list_presets",
    "list_presets_as_dicts",
    "run_scoped_worker",
    "run_workers_parallel",
]
