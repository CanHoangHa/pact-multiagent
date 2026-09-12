from __future__ import annotations

import random
from typing import Iterable

from . import DESIGN_VERSION
from .models import ExperimentCell, PilotDesign, WorkloadSpec


DEFAULT_K_LEVELS = (1, 2, 4, 8)
DEFAULT_SEED = 20260911


def _validate_levels(k_levels: Iterable[int], capacities: Iterable[int], repetitions: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    ks = tuple(int(value) for value in k_levels)
    caps = tuple(int(value) for value in capacities)
    if not ks or any(value <= 0 for value in ks) or len(set(ks)) != len(ks):
        raise ValueError("k_levels must contain unique positive integers")
    if not caps or any(value <= 0 for value in caps) or len(set(caps)) != len(caps):
        raise ValueError("capacities must contain unique positive literal slots")
    if repetitions <= 0:
        raise ValueError("repetitions must be positive")
    return ks, caps


def _build_design(
    workloads: list[WorkloadSpec],
    *,
    phase: str,
    capacities: Iterable[int],
    k_levels: Iterable[int],
    repetitions: int,
    seed: int,
) -> PilotDesign:
    ks, caps = _validate_levels(k_levels, capacities, repetitions)
    expected = 2 if phase == "micro" else 8
    if len(workloads) != expected:
        raise ValueError(f"{phase} design requires exactly {expected} workloads")
    calibration = {workload.workload_id for workload in workloads if workload.fold == "calibration"}
    held_out = {workload.workload_id for workload in workloads if workload.fold == "held_out"}
    if phase == "main" and (len(calibration) != 6 or len(held_out) != 2):
        raise ValueError("main design requires six calibration and two held_out workloads")
    cells: list[ExperimentCell] = []
    for workload in workloads:
        for capacity in caps:
            block: list[ExperimentCell] = []
            for repetition in range(1, repetitions + 1):
                for k_requested in ks:
                    identity = f"{phase}:{workload.workload_id}:c{capacity}:k{k_requested}:r{repetition}"
                    block.append(ExperimentCell(
                        cell_id=identity,
                        batch_id=identity,
                        phase=phase,
                        workload_id=workload.workload_id,
                        repository_id=workload.repository_id,
                        repository_commit=workload.repository_commit,
                        k_requested=k_requested,
                        capacity_slots=capacity,
                        repetition=repetition,
                        fold=workload.fold,
                        seed=seed,
                        request_indices=tuple(range(1, k_requested + 1)),
                    ))
            random.Random(f"{seed}:{workload.workload_id}:{capacity}").shuffle(block)
            cells.extend(block)
    return PilotDesign(phase, seed, ks, caps, repetitions, tuple(cells), tuple(workload.workload_id for workload in workloads))


def build_micro_design(
    workloads: Iterable[WorkloadSpec],
    capacities: Iterable[int] = (1,),
    k_levels: Iterable[int] = DEFAULT_K_LEVELS,
    repetitions: int = 2,
    seed: int = DEFAULT_SEED,
) -> PilotDesign:
    return _build_design(list(workloads), phase="micro", capacities=capacities, k_levels=k_levels, repetitions=repetitions, seed=seed)


def build_main_design(
    workloads: Iterable[WorkloadSpec],
    capacities: Iterable[int] = (1, 2),
    k_levels: Iterable[int] = DEFAULT_K_LEVELS,
    repetitions: int = 3,
    seed: int = DEFAULT_SEED,
) -> PilotDesign:
    return _build_design(list(workloads), phase="main", capacities=capacities, k_levels=k_levels, repetitions=repetitions, seed=seed)


def randomized_execution_order(design: PilotDesign) -> list[ExperimentCell]:
    return list(design.cells)

