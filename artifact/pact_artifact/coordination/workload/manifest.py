"""Versioned episode manifest: the frozen input every method consumes unchanged.

Field list from ``docs/PLAN.md`` section 6.1, with the Decision D1 additions of section
3.1.1: each task's immutable demand, its candidate placement set with the generator and
parameters that produced it, and the episode's routable conflict share.

Validation is not optional and not advisory.  :meth:`EpisodeManifest.validate` runs the
equivalence predicate over every candidate of every task, which is closure condition (2)
of D1; a manifest that fails it cannot be loaded, so no downstream stage can consume an
episode whose candidates are not placements of one fixed demand.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .demand import TaskDemand
from .placement import CandidateGeneration, Placement, generate_candidates
from .projection import assert_equivalent, validate_candidate_set
from .routable import AbstractInteraction, RoutableConflictReport, routable_conflict

#: Bumped whenever the manifest field set or semantics change.
MANIFEST_SCHEMA_VERSION = "1.1.0"


def resolve_manifest_path(
    raw_path: str | Path, *, base_dir: str | Path | None = None
) -> Path:
    """Resolve repository-root and list-relative manifest references safely.

    Candidate-v3 runlists contain repository-root paths, while pilot bundles use
    paths relative to the shard file.  Accept either convention, but fail when
    both candidates exist so a checkout cannot silently bind a different input.
    """

    path = Path(raw_path)
    if path.is_absolute():
        if not path.is_file():
            raise FileNotFoundError(f"manifest path does not exist: {path}")
        return path.resolve()

    candidates = [path]
    if base_dir is not None:
        candidates.append(Path(base_dir) / path)
    existing = list(
        dict.fromkeys(candidate.resolve() for candidate in candidates if candidate.is_file())
    )
    if len(existing) > 1:
        raise ValueError(f"ambiguous manifest path {raw_path!r}: {existing}")
    if existing:
        return existing[0]
    raise FileNotFoundError(f"manifest path does not exist: {raw_path}")


@dataclass(frozen=True)
class TaskEntry:
    """One task: its immutable demand and the placements generated for it.

    Candidates are stored compactly as ``(workspace_id, worker_id)`` pairs, which the
    frozen generator produces and which satisfy ``pi_i(a) = D_i`` structurally.  That
    compactness is deliberate but it makes the equivalence predicate *vacuous for
    generated candidates*: expanding a placement reads the demand, so both sides of the
    comparison move together.

    ``materialized`` is where the predicate does real work.  A candidate set that came
    from anywhere other than the frozen generator — an upstream benchmark, a legacy
    footprint file, a hand-edited manifest — is carried as explicit concrete resource
    lists, and validation then checks two independent things: that each list projects
    back onto ``D_i``, and that it equals what the declared topology would have
    produced.  Use :meth:`from_materialized` for any external source.
    """

    demand: TaskDemand
    placements: tuple[Placement, ...]
    materialized: tuple[tuple[str, ...], ...] | None = None

    def validate(self) -> None:
        validate_candidate_set(self.demand, self.placements)
        if self.materialized is None:
            return
        if len(self.materialized) != len(self.placements):
            raise ValueError(
                f"task {self.demand.task_id}: {len(self.materialized)} materialized "
                f"candidates for {len(self.placements)} placements"
            )
        for placement, resources in zip(self.placements, self.materialized, strict=True):
            # Independent check 1: the explicit resource list is a placement of D_i.
            assert_equivalent(resources, self.demand)
            # Independent check 2: it is the placement the topology declares.
            expected = placement.resources(self.demand)
            if tuple(resources) != expected:
                raise ValueError(
                    f"task {self.demand.task_id}: materialized candidate "
                    f"{tuple(resources)} does not match the declared placement "
                    f"{placement.to_json()} -> {expected}"
                )

    @classmethod
    def from_materialized(
        cls, demand: TaskDemand, candidates: Sequence[Sequence[str]]
    ) -> TaskEntry:
        """Build an entry from explicit resource lists supplied by an external source.

        Each list is projected under ``pi_i``; a list that adds, drops or substitutes a
        repository resource, scatters one task across workspaces, or selects other than
        exactly one validation worker raises before the entry exists.
        """

        projections = [assert_equivalent(resources, demand) for resources in candidates]
        placements = tuple(
            Placement(workspace_id=projection.workspace_id, worker_id=projection.worker_id)
            for projection in projections
        )
        order = sorted(range(len(placements)), key=lambda index: placements[index].sort_key)
        entry = cls(
            demand=demand,
            placements=tuple(placements[index] for index in order),
            materialized=tuple(tuple(candidates[index]) for index in order),
        )
        entry.validate()
        return entry

    def to_json(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "task_demand": self.demand.to_json(),
            "candidates": [placement.to_json() for placement in self.placements],
        }
        if self.materialized is not None:
            payload["materialized_candidates"] = [
                list(resources) for resources in self.materialized
            ]
        return payload

    @classmethod
    def from_json(cls, payload: Mapping[str, object]) -> TaskEntry:
        materialized = payload.get("materialized_candidates")
        return cls(
            demand=TaskDemand.from_json(payload["task_demand"]),  # type: ignore[arg-type]
            placements=tuple(
                Placement.from_json(entry)  # type: ignore[arg-type]
                for entry in payload["candidates"]  # type: ignore[union-attr]
            ),
            materialized=(
                None
                if materialized is None
                else tuple(tuple(entry) for entry in materialized)  # type: ignore[union-attr]
            ),
        )


@dataclass(frozen=True)
class EpisodeManifest:
    """A frozen episode.  Construct through :func:`build_manifest` for new episodes."""

    schema_version: str
    episode_id: str
    repository: str
    revision: str
    tasks: tuple[TaskEntry, ...]
    candidate_generation: CandidateGeneration
    interaction: AbstractInteraction
    interaction_provenance: str
    seed: int
    activation_order: tuple[str, ...]
    routable: RoutableConflictReport
    parameters_file_checksum: str | None = None
    notes: Mapping[str, object] = field(default_factory=dict)

    # -- validation ------------------------------------------------------------

    def validate(self) -> None:
        """Run every structural and D1 check.  Raises on the first violation."""

        if self.schema_version != MANIFEST_SCHEMA_VERSION:
            raise ValueError(
                f"manifest schema {self.schema_version} is not the supported "
                f"{MANIFEST_SCHEMA_VERSION}"
            )
        if not self.tasks:
            raise ValueError("an episode must contain at least one task")

        task_ids = [entry.demand.task_id for entry in self.tasks]
        if len(set(task_ids)) != len(task_ids):
            raise ValueError("task identifiers must be unique within an episode")
        if sorted(self.activation_order) != sorted(task_ids):
            raise ValueError("activation order must be a permutation of the task ids")

        granularities = {entry.demand.granularity for entry in self.tasks}
        if len(granularities) != 1:
            raise ValueError(
                "every demand in an episode must use one frozen granularity, found "
                f"{sorted(granularities)}"
            )

        self.candidate_generation.topology.validate_size()
        expected_workers = self.candidate_generation.topology.validation_workers
        expected_workspaces = self.candidate_generation.topology.workspace_replicas

        for entry in self.tasks:
            # Closure condition (2): pi_i(a) = D_i for every candidate.  Structural for
            # generated placements; a real check for materialized candidate sets.
            entry.validate()
            for placement in entry.placements:
                if placement.workspace_id >= expected_workspaces:
                    raise ValueError(
                        f"task {entry.demand.task_id}: workspace {placement.workspace_id} "
                        f"is outside the declared topology"
                    )
                if placement.worker_id >= expected_workers:
                    raise ValueError(
                        f"task {entry.demand.task_id}: worker {placement.worker_id} "
                        f"is outside the declared topology"
                    )

        recomputed = routable_conflict(self.demands(), self.candidates(), self.interaction)
        if not _close(recomputed.share, self.routable.share):
            raise ValueError(
                "recorded routable conflict share does not match the manifest content: "
                f"{self.routable.share} vs recomputed {recomputed.share}"
            )

    # -- accessors -------------------------------------------------------------

    def demands(self) -> dict[str, TaskDemand]:
        return {entry.demand.task_id: entry.demand for entry in self.tasks}

    def candidates(self) -> dict[str, tuple[Placement, ...]]:
        return {entry.demand.task_id: entry.placements for entry in self.tasks}

    @property
    def task_count(self) -> int:
        return len(self.tasks)

    def multi_candidate_tasks(self) -> tuple[str, ...]:
        """Tasks admitting at least two placements: closure condition (4)'s numerator."""

        return tuple(
            entry.demand.task_id for entry in self.tasks if len(entry.placements) >= 2
        )

    # -- serialization ---------------------------------------------------------

    def to_json(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "episode_id": self.episode_id,
            "repository": self.repository,
            "revision": self.revision,
            "tasks": [entry.to_json() for entry in self.tasks],
            "candidate_generation": self.candidate_generation.to_json(),
            "interaction": self.interaction.to_json(),
            "interaction_provenance": self.interaction_provenance,
            "seed": self.seed,
            "activation_order": list(self.activation_order),
            "routable_conflict": self.routable.to_json(),
            "parameters_file_checksum": self.parameters_file_checksum,
            "notes": dict(self.notes),
        }

    @classmethod
    def from_json(
        cls, payload: Mapping[str, object], *, validate: bool = True
    ) -> "EpisodeManifest":
        routable_payload = payload["routable_conflict"]  # type: ignore[index]
        manifest = cls(
            schema_version=payload["schema_version"],  # type: ignore[arg-type]
            episode_id=payload["episode_id"],  # type: ignore[arg-type]
            repository=payload["repository"],  # type: ignore[arg-type]
            revision=payload["revision"],  # type: ignore[arg-type]
            tasks=tuple(
                TaskEntry.from_json(entry) for entry in payload["tasks"]  # type: ignore[union-attr]
            ),
            candidate_generation=CandidateGeneration.from_json(
                payload["candidate_generation"]  # type: ignore[arg-type]
            ),
            interaction=AbstractInteraction.from_json(payload["interaction"]),  # type: ignore[arg-type]
            interaction_provenance=payload["interaction_provenance"],  # type: ignore[arg-type]
            seed=payload["seed"],  # type: ignore[arg-type]
            activation_order=tuple(payload["activation_order"]),  # type: ignore[arg-type]
            routable=RoutableConflictReport(
                x_min=routable_payload["x_min"],  # type: ignore[index]
                x_max=routable_payload["x_max"],  # type: ignore[index]
                share=routable_payload["routable_conflict_share"],  # type: ignore[index]
                pair_count=routable_payload["pair_count"],  # type: ignore[index]
                routable_pairs=routable_payload["routable_pairs"],  # type: ignore[index]
                constant_pairs=routable_payload["constant_pairs"],  # type: ignore[index]
            ),
            parameters_file_checksum=payload.get(
                "parameters_file_checksum"
            ),  # type: ignore[arg-type]
            notes=payload.get("notes", {}),  # type: ignore[arg-type]
        )
        if validate:
            manifest.validate()
        return manifest

    def to_path(self, path: str | Path) -> Path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        serialized = self.serialize().encode("utf-8")
        if destination.suffix == ".gz":
            destination.write_bytes(gzip.compress(serialized, mtime=0))
        else:
            destination.write_bytes(serialized)
        return destination

    @classmethod
    def from_path(cls, path: str | Path) -> EpisodeManifest:
        source = resolve_manifest_path(path)
        payload = source.read_bytes()
        if source.suffix == ".gz":
            payload = gzip.decompress(payload)
        return cls.from_json(json.loads(payload.decode("utf-8")))

    def serialize(self) -> str:
        """Canonical JSON: sorted keys and fixed separators, so checksums are stable."""

        return json.dumps(self.to_json(), sort_keys=True, indent=2) + "\n"

    def checksum(self) -> str:
        return hashlib.sha256(self.serialize().encode("utf-8")).hexdigest()

    @property
    def evidence_class(self) -> str:
        """What this manifest may be used to claim; unlabelled manifests claim nothing."""

        return str(self.notes.get("evidence_class", "unlabelled"))

    @property
    def legacy_construction_seed(self) -> int:
        """Schema-v2 compatibility alias; never a runtime control in the new path."""

        return self.seed

    @property
    def legacy_canonical_order(self) -> tuple[str, ...]:
        """Schema-v2 compatibility alias for the construction-time task ordering."""

        return self.activation_order

    @property
    def legacy_construction_seed(self) -> int:
        """Schema-v2 compatibility alias; never a runtime control in the new path."""

        return self.seed

    @property
    def legacy_canonical_order(self) -> tuple[str, ...]:
        """Schema-v2 compatibility alias for the construction-time task ordering."""

        return self.activation_order

    def require_parameters_binding(self, parameters_file_checksum: str) -> None:
        """Enforce the manifest-to-parameters binding required of confirmatory runs.

        **The binding is to the parameter *file*, not to an effective parameter set.**
        A sweep point overrides gamma without changing a byte of ``parameters.yaml``,
        and the sweep grid is declared inside that file, so a manifest frozen against
        the file is frozen against every sweep point the protocol pre-registered.
        Binding to the effective set instead would force one re-frozen manifest per
        gamma -- three copies differing in one hex string, and an invitation to
        regenerate manifests mid-run, which is worse for integrity than what it buys.
        Runs at different gammas stay distinguishable because the trace carries the
        *effective* ``parameters_checksum`` in its run identity.

        Builder-smoke manifests are exempt because they are built before parameters are
        chosen and may never be quoted as results.  The exemption is by declared
        ``evidence_class``, never by silence: an unlabelled manifest is treated as
        confirmatory and must carry the binding.
        """

        if self.parameters_file_checksum is None:
            if self.evidence_class == "builder_smoke":
                return
            raise ValueError(
                f"episode {self.episode_id} declares evidence_class "
                f"{self.evidence_class!r} but names no parameters_file_checksum; only "
                "builder_smoke manifests may run unbound"
            )
        if self.parameters_file_checksum != parameters_file_checksum:
            raise ValueError(
                f"episode {self.episode_id} was frozen against parameter file "
                f"{self.parameters_file_checksum[:12]}... but the run loaded "
                f"{parameters_file_checksum[:12]}...; a frozen workload may not be "
                "paired with a different parameter file"
            )


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= 1e-9 * max(1.0, abs(left), abs(right))


def build_manifest(
    *,
    episode_id: str,
    repository: str,
    revision: str,
    demands: Sequence[TaskDemand],
    generation: CandidateGeneration,
    interaction: AbstractInteraction,
    interaction_provenance: str,
    seed: int,
    activation_order: Sequence[str] | None = None,
    parameters_file_checksum: str | None = None,
    notes: Mapping[str, object] | None = None,
) -> EpisodeManifest:
    """Generate candidates, compute routable conflict and return a validated manifest."""

    entries = tuple(
        TaskEntry(demand=demand, placements=generate_candidates(demand, generation))
        for demand in demands
    )
    demand_map = {entry.demand.task_id: entry.demand for entry in entries}
    candidate_map = {entry.demand.task_id: entry.placements for entry in entries}
    report = routable_conflict(demand_map, candidate_map, interaction)

    order = tuple(activation_order) if activation_order is not None else tuple(sorted(demand_map))
    manifest = EpisodeManifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        episode_id=episode_id,
        repository=repository,
        revision=revision,
        tasks=entries,
        candidate_generation=generation,
        interaction=interaction,
        interaction_provenance=interaction_provenance,
        seed=seed,
        activation_order=order,
        routable=report,
        parameters_file_checksum=parameters_file_checksum,
        notes=dict(notes or {}),
    )
    manifest.validate()
    return manifest
