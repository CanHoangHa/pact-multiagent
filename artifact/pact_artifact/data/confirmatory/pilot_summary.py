"""Create the preregistered method-blinded pilot design summary.

This module is deliberately narrower than the paper analysis.  It reads sealed pilot
episode rows, validates the complete primary-method pairing, and emits only the two
design quantities allowed to cross the blinding boundary: power under the registered
SESOI and Monte Carlo error relative to between-repository variation.  It never emits
an observed effect, method ranking, winner, or method-labelled statistic.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import NormalDist, mean, stdev
from typing import Any

from ...coordination import PRIMARY_METHODS
from ...coordination.protocol import (
    RuntimeProtocol,
    iter_protocol_cells,
    load_runtime_protocol,
)
from ...coordination.workload import EpisodeManifest
from ..common import write_json
from .pilot_gate import DECISION_SCHEMA, SUMMARY_SCHEMA

REGISTERED_PAIR = ("pact", "independent_choice")
REGISTERED_STOCHASTIC_METHOD = "pact"
DEFAULT_BOOTSTRAP_SAMPLES = 10_000
DEFAULT_BOOTSTRAP_SEED = 20260917


class PilotSummaryError(ValueError):
    """Pilot rows cannot produce the frozen method-blinded design summary."""


def _sample_sd(values: Sequence[float]) -> float:
    return stdev(values) if len(values) >= 2 else 0.0


def _quantile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise PilotSummaryError("cannot take a quantile of an empty bootstrap")
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _two_sided_normal_power(effect: float, standard_deviation: float, n: int, alpha: float) -> float:
    if n < 2:
        raise PilotSummaryError("power calculation requires at least two repositories")
    if standard_deviation <= 0:
        return 1.0
    normal = NormalDist()
    critical = normal.inv_cdf(1.0 - alpha / 2.0)
    noncentrality = abs(effect) * math.sqrt(n) / standard_deviation
    return normal.cdf(-critical - noncentrality) + 1.0 - normal.cdf(
        critical - noncentrality
    )


def _canonical_source_checksum(rows: Sequence[Mapping[str, str]]) -> str:
    canonical = json.dumps(
        sorted(
            (dict(row) for row in rows),
            key=lambda row: json.dumps(
                row, ensure_ascii=True, separators=(",", ":"), sort_keys=True
            ),
        ),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _cell_key(manifest: EpisodeManifest) -> tuple[Any, ...]:
    """Identify repetitions that differ only in activation seed/order."""

    topology = manifest.candidate_generation.topology
    return (
        manifest.repository,
        manifest.revision,
        tuple(sorted(manifest.demands())),
        topology.workspace_replicas,
        topology.validation_workers,
    )


def summarize_pilot(
    rows: Sequence[Mapping[str, str]],
    manifests: Mapping[str, EpisodeManifest],
    decision: Mapping[str, Any],
    *,
    runtime_protocol: RuntimeProtocol | None = None,
    bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Return a summary whose schema cannot carry method-comparison outcomes."""

    if decision.get("schema") != DECISION_SCHEMA:
        raise PilotSummaryError("unexpected decision-record schema")
    if bootstrap_samples < 1:
        raise PilotSummaryError("bootstrap_samples must be positive")
    if not rows:
        raise PilotSummaryError("pilot input contains no episode rows")

    by_cell: dict[tuple[Any, ...], dict[str, Mapping[str, str]]] = defaultdict(dict)
    cells_by_episode: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
    for row in rows:
        if row.get("evidence_class") != "pilot":
            raise PilotSummaryError("every input row must have evidence_class=pilot")
        episode_id = row.get("episode_id", "")
        method = row.get("method", "")
        if method not in PRIMARY_METHODS:
            raise PilotSummaryError(f"unexpected pilot method {method!r}")
        if runtime_protocol is None:
            runtime_identity: tuple[Any, ...] = ("legacy",)
        else:
            if row.get("protocol_checksum") != runtime_protocol.checksum:
                raise PilotSummaryError(
                    f"episode {episode_id} is not bound to the frozen runtime protocol"
                )
            try:
                gamma = float(row["gamma"])
                seed_slot = int(row["seed_slot"])
                repetition_index = int(row["repetition_index"])
            except (KeyError, TypeError, ValueError) as exc:
                raise PilotSummaryError(
                    f"episode {episode_id} has an invalid runtime cell identity"
                ) from exc
            if gamma != runtime_protocol.primary_gamma:
                raise PilotSummaryError("pilot summary accepts only the primary gamma")
            runtime_protocol._validate_slot(seed_slot)
            runtime_protocol._validate_repetition(repetition_index)
            runtime_identity = (gamma, seed_slot, repetition_index)
        cell = (episode_id, *runtime_identity)
        if method in by_cell[cell]:
            raise PilotSummaryError(f"duplicate ({cell}, {method}) pilot row")
        by_cell[cell][method] = row
        cells_by_episode[episode_id].add(runtime_identity)

    if runtime_protocol is None:
        expected_methods = set(PRIMARY_METHODS)
        for cell, methods in by_cell.items():
            if set(methods) != expected_methods:
                raise PilotSummaryError(
                    f"runtime cell {cell} does not contain exactly the frozen primary methods"
                )
    else:
        episode_ids = sorted(cells_by_episode)
        for episode_id in episode_ids:
            expected_by_runtime_cell: dict[tuple[Any, ...], set[str]] = defaultdict(set)
            for protocol_cell in iter_protocol_cells(runtime_protocol, episode_id):
                if (
                    protocol_cell.method_id in PRIMARY_METHODS
                    and protocol_cell.gamma == runtime_protocol.primary_gamma
                ):
                    expected_by_runtime_cell[
                        (
                            protocol_cell.gamma,
                            protocol_cell.seed_slot,
                            protocol_cell.repetition_index,
                        )
                    ].add(protocol_cell.method_id)

            expected_runtime_cells = set(expected_by_runtime_cell)
            if cells_by_episode[episode_id] != expected_runtime_cells:
                raise PilotSummaryError(
                    f"episode {episode_id} does not contain the complete frozen runtime grid"
                )
            for runtime_identity, expected_methods in expected_by_runtime_cell.items():
                cell = (episode_id, *runtime_identity)
                actual_methods = set(by_cell[cell])
                if actual_methods != expected_methods:
                    raise PilotSummaryError(
                        f"runtime cell {cell} does not match the frozen method cell plan"
                    )

    repository_differences: dict[str, list[float]] = defaultdict(list)
    stochastic_cells: dict[tuple[Any, ...], list[float]] = defaultdict(list)
    stochastic_repository_cells: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    construction_manifests: dict[tuple[Any, ...], set[str]] = defaultdict(set)
    seen_cells: set[tuple[Any, ...]] = set()

    # A single preregistered global swap blinds the orientation while preserving the
    # paired variance.  No observed mean or oriented difference leaves this function.
    orientation = -1.0 if hashlib.sha256(str(bootstrap_seed).encode()).digest()[0] & 1 else 1.0
    for cell_identity, methods in by_cell.items():
        episode_id = str(cell_identity[0])
        checksum = methods[REGISTERED_PAIR[0]].get("manifest_checksum", "")
        if any(row.get("manifest_checksum", "") != checksum for row in methods.values()):
            raise PilotSummaryError(f"episode {episode_id} mixes manifest checksums")
        manifest = manifests.get(checksum)
        if manifest is None or manifest.episode_id != episode_id:
            raise PilotSummaryError(f"episode {episode_id} has no matching bound manifest")

        try:
            left = float(methods[REGISTERED_PAIR[0]]["modeled_social_cost"])
            right = float(methods[REGISTERED_PAIR[1]]["modeled_social_cost"])
            stochastic = float(
                methods[REGISTERED_STOCHASTIC_METHOD]["modeled_social_cost"]
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PilotSummaryError(f"episode {episode_id} has an invalid cost") from exc
        if min(left, right, stochastic) <= 0 or not all(
            math.isfinite(value) for value in (left, right, stochastic)
        ):
            raise PilotSummaryError(f"episode {episode_id} costs must be finite and positive")

        repository_differences[manifest.repository].append(
            orientation * (math.log(left) - math.log(right))
        )
        cell = _cell_key(manifest)
        stochastic_cells[cell].append(math.log(stochastic))
        construction_manifests[cell].add(checksum)
        if cell not in seen_cells:
            stochastic_repository_cells[manifest.repository].append(cell)
            seen_cells.add(cell)

    pilot_repositories = int(decision["repository_protocol"]["pilot_repositories"])
    if len(repository_differences) != pilot_repositories:
        raise PilotSummaryError(
            f"pilot has {len(repository_differences)} repositories; expected {pilot_repositories}"
        )
    repository_effects = [
        mean(repository_differences[repository])
        for repository in sorted(repository_differences)
    ]
    point_sd = _sample_sd(repository_effects)
    rng = random.Random(bootstrap_seed)
    bootstrapped_sd = [
        _sample_sd([rng.choice(repository_effects) for _ in repository_effects])
        for _ in range(bootstrap_samples)
    ]
    lower_sd = _quantile(bootstrapped_sd, 0.025)
    upper_sd = _quantile(bootstrapped_sd, 0.975)
    unstable = upper_sd > 0 and (lower_sd <= 0 or upper_sd / lower_sd > 2.0)
    design_sd = upper_sd if unstable else point_sd

    protocol = decision["power_protocol"]
    sesoi = float(protocol["sesoi_relative_cost_reduction"])
    if not 0 < sesoi < 1:
        raise PilotSummaryError("registered SESOI must be between zero and one")
    estimated_power = _two_sided_normal_power(
        abs(math.log1p(-sesoi)),
        design_sd,
        int(decision["repository_protocol"]["initial_confirmatory_repositories"]),
        float(protocol["alpha"]),
    )

    expected_seeds = len(decision["episode_protocol"]["activation_seeds"])
    runtime_repetitions = (
        1
        if runtime_protocol is None
        else len(runtime_protocol.seed_slots) * runtime_protocol.repetitions
    )
    repository_mc_variances: list[float] = []
    repository_stochastic_means: list[float] = []
    for repository in sorted(stochastic_repository_cells):
        cells = stochastic_repository_cells[repository]
        cell_means: list[float] = []
        cell_mean_variances: list[float] = []
        for cell in cells:
            values = stochastic_cells[cell]
            if len(construction_manifests[cell]) != expected_seeds:
                raise PilotSummaryError(
                    f"a construction cell in {repository} has "
                    f"{len(construction_manifests[cell])} manifests; "
                    f"expected {expected_seeds}"
                )
            expected_values = expected_seeds * runtime_repetitions
            if len(values) != expected_values:
                raise PilotSummaryError(
                    f"a stochastic cell in {repository} has {len(values)} seeds; "
                    f"expected {expected_values} construction/runtime observations"
                )
            cell_means.append(mean(values))
            cell_mean_variances.append(_sample_sd(values) ** 2 / len(values))
        repository_stochastic_means.append(mean(cell_means))
        repository_mc_variances.append(
            sum(cell_mean_variances) / (len(cell_mean_variances) ** 2)
        )
    between_repository_sd = _sample_sd(repository_stochastic_means)
    pooled_mc_se = math.sqrt(mean(repository_mc_variances))
    monte_carlo_ratio = (
        math.inf if between_repository_sd == 0 and pooled_mc_se > 0
        else 0.0 if between_repository_sd == 0
        else pooled_mc_se / between_repository_sd
    )
    if not math.isfinite(monte_carlo_ratio):
        raise PilotSummaryError(
            "Monte Carlo ratio is undefined because between-repository variation is zero"
        )

    stability = "upper-bootstrap-sd-used" if unstable else "point-sd-used"
    summary = {
        "schema": SUMMARY_SCHEMA,
        "method_blinded": True,
        "pilot_repository_count": pilot_repositories,
        "estimated_power_at_initial_repositories": estimated_power,
        "monte_carlo_error_to_between_repository_variation": monte_carlo_ratio,
        "variance_estimator": (
            "global-label-swap paired-log-cost; repository-equal-weight SD; "
            f"percentile-bootstrap-95; {stability}; stochastic log-cost cell-mean SE"
        ),
        "source_report_sha256": _canonical_source_checksum(rows),
    }
    if runtime_protocol is not None:
        summary["runtime_protocol_checksum"] = runtime_protocol.checksum
        summary["runtime_cells_per_episode"] = runtime_repetitions
    return summary


def _load_rows(paths: Sequence[Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows.extend(dict(row) for row in csv.DictReader(stream))
    return rows


def _load_manifests(index_path: Path) -> dict[str, EpisodeManifest]:
    manifests: dict[str, EpisodeManifest] = {}
    for line in index_path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        manifest_path = index_path.parent / row["manifest_path"]
        manifest = EpisodeManifest.from_path(manifest_path)
        checksum = manifest.checksum()
        if checksum != row["manifest_checksum"]:
            raise PilotSummaryError(f"manifest index checksum mismatch for {manifest_path}")
        manifests[checksum] = manifest
    return manifests


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", action="append", type=Path, required=True)
    parser.add_argument("--manifest-index", type=Path, required=True)
    parser.add_argument("--decision-record", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-samples", type=int, default=DEFAULT_BOOTSTRAP_SAMPLES)
    parser.add_argument("--bootstrap-seed", type=int, default=DEFAULT_BOOTSTRAP_SEED)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise FileExistsError(f"refusing to overwrite blinded pilot summary: {args.output}")
    summary = summarize_pilot(
        _load_rows(args.input),
        _load_manifests(args.manifest_index),
        json.loads(args.decision_record.read_text(encoding="utf-8-sig")),
        runtime_protocol=load_runtime_protocol(args.protocol),
        bootstrap_samples=args.bootstrap_samples,
        bootstrap_seed=args.bootstrap_seed,
    )
    write_json(args.output, summary)
    print(f"method-blinded pilot summary written: {args.output}")
    print(f"source report sha256: {summary['source_report_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
