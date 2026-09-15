from __future__ import annotations

from dataclasses import dataclass
from typing import Any


VALID_FOLDS = frozenset({"calibration", "held_out"})
VALID_SIZE_STRATA = frozenset({"small", "medium", "large"})
VALID_RUNTIME_CLASSES = frozenset({"short", "medium", "long"})
VALID_WORKSPACE_MODES = frozenset({"request_directory", "clone_local", "git_worktree"})
VALID_RESOURCE_CLASSES = frozenset({"CPU_ANALYSIS", "TEST_CI", "HEAVY_FILESYSTEM"})


@dataclass(frozen=True)
class WorkloadSpec:
    workload_id: str
    repository_id: str
    repository_path: str
    repository_commit: str
    command: tuple[str, ...]
    timeout_seconds: float
    size_stratum: str
    runtime_class: str
    fold: str
    network_required: bool = False
    environment: tuple[tuple[str, str], ...] = ()
    workspace_mode: str = "request_directory"
    repository_locator: str = ""
    locator_mode: str = "working_tree"
    resource_class: str = "TEST_CI"
    expected_exit_codes: tuple[int, ...] = (0,)
    travis_profile_stratum: str = ""
    travis_runtime_quantile: str = ""

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "WorkloadSpec":
        command = value.get("command")
        environment = value.get("environment", {})
        locator = value.get("repository_locator") or value.get("repository_path") or ""
        return cls(
            workload_id=str(value.get("workload_id", "")),
            repository_id=str(value.get("repository_id", "")),
            repository_path=str(locator),
            repository_commit=str(value.get("repository_commit", "")),
            command=tuple(str(item) for item in command) if isinstance(command, list) else (),
            timeout_seconds=float(value.get("timeout_seconds", 0)),
            size_stratum=str(value.get("size_stratum", "")),
            runtime_class=str(value.get("runtime_class", "")),
            fold=str(value.get("fold", "")),
            network_required=bool(value.get("network_required", False)),
            environment=tuple(sorted((str(key), str(item)) for key, item in environment.items()))
            if isinstance(environment, dict) else (),
            workspace_mode=str(value.get("workspace_mode", "request_directory")),
            repository_locator=str(locator),
            locator_mode=str(value.get("locator_mode", "working_tree")),
            resource_class=str(value.get("resource_class", "TEST_CI")).upper(),
            expected_exit_codes=tuple(
                int(item) for item in value.get("expected_exit_codes", [0])
            ),
            travis_profile_stratum=str(value.get("travis_profile_stratum", "")),
            travis_runtime_quantile=str(value.get("travis_runtime_quantile", "")),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "workload_id": self.workload_id,
            "repository_id": self.repository_id,
            "repository_path": self.repository_path,
            "repository_locator": self.repository_locator or self.repository_path,
            "locator_mode": self.locator_mode,
            "repository_commit": self.repository_commit,
            "command": list(self.command),
            "timeout_seconds": self.timeout_seconds,
            "size_stratum": self.size_stratum,
            "runtime_class": self.runtime_class,
            "fold": self.fold,
            "network_required": self.network_required,
            "environment": dict(self.environment),
            "workspace_mode": self.workspace_mode,
            "resource_class": self.resource_class,
            "expected_exit_codes": list(self.expected_exit_codes),
            "travis_profile_stratum": self.travis_profile_stratum,
            "travis_runtime_quantile": self.travis_runtime_quantile,
        }


@dataclass(frozen=True)
class ExperimentCell:
    cell_id: str
    batch_id: str
    phase: str
    workload_id: str
    repository_id: str
    repository_commit: str
    k_requested: int
    capacity_slots: int
    repetition: int
    fold: str
    seed: int
    request_indices: tuple[int, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "cell_id": self.cell_id,
            "batch_id": self.batch_id,
            "phase": self.phase,
            "workload_id": self.workload_id,
            "repository_id": self.repository_id,
            "repository_commit": self.repository_commit,
            "k_requested": self.k_requested,
            "capacity_slots": self.capacity_slots,
            "repetition": self.repetition,
            "fold": self.fold,
            "seed": self.seed,
            "request_indices": list(self.request_indices),
        }


@dataclass(frozen=True)
class PilotDesign:
    phase: str
    seed: int
    k_levels: tuple[int, ...]
    capacities: tuple[int, ...]
    repetitions: int
    cells: tuple[ExperimentCell, ...]
    workload_ids: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": "pact.delay_calibration.design/v1",
            "phase": self.phase,
            "seed": self.seed,
            "k_levels": list(self.k_levels),
            "capacities": list(self.capacities),
            "repetitions": self.repetitions,
            "workload_ids": list(self.workload_ids),
            "cell_count": len(self.cells),
            "request_row_count": sum(len(cell.request_indices) for cell in self.cells),
            "cells": [cell.as_dict() for cell in self.cells],
        }
