"""One validated public path from canonical snapshots to T18 datasets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
from typing import Literal

import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, field_validator

from baseball_core.contracts import AvailabilityProvenance, require_utc
from .datasets import (CohortInputRow, PopulationEvidenceRow, load_dataset_contract, materialize_dataset,
                       materialize_dataset_contract)
from .evaluation import Preregistration, preregistration_sha256
from .features import (FeatureObservation, FeaturePopulationMember, FoldPreprocessor,
                       PointInTimeFeature, build_asof_features)
from .chronology import (ChronologyContractBinding, MiLBFeatureChronology,
                         resolve_milb_feature_chronology)
from .labels import CalendarOutcomeLabel, OutcomeObservation, PopulationMember, build_calendar_labels
from .scores import TrainingFollowUp
from .splits import EvaluationRow, validate_fold_rows
from .snapshot_inputs import load_player_game_observations


class CohortExample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    person_id: str
    organization_id: str
    partition: Literal["train", "evaluation"]
    feature_cutoff: datetime
    target_start: datetime
    target_end: datetime
    target_stat_kind: Literal["batting", "pitching"]
    prior_history_observed: bool | None = None
    workload_follow_up_complete: bool | None = None
    follow_up_complete_through: datetime | None = None
    arrival_observed_through: datetime | None = None
    veteran_mlb_debut: bool | None
    birth_date: datetime | None = None
    level_id: str | None = None
    role: str | None = None

    @field_validator("feature_cutoff", "target_start", "target_end", "follow_up_complete_through",
                     "arrival_observed_through", "birth_date")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)


class DatasetBuildResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spec_id: str
    fold_id: str
    preregistration_sha256: str
    feature_manifest: dict
    label_manifest: dict
    preprocessor: FoldPreprocessor
    feature_rows: tuple[PointInTimeFeature, ...]
    label_rows: tuple[CalendarOutcomeLabel, ...]
    contract_manifest: dict


@dataclass(frozen=True)
class _PopulationFact:
    person_id: str
    organization_id: str
    observed_at: datetime
    evidence_kind: Literal["prior_player_game", "dated_population"]
    mlb_debut: bool | None
    source_lane: Literal["mlb", "milb"]
    source_snapshot_sha256: str


@dataclass(frozen=True)
class _SourceState:
    snapshots: tuple[Path, ...]
    snapshot_hashes: tuple[str, ...]
    coverage: dict[str, tuple[tuple[date, date], ...]]
    coverage_proofs: dict[str, tuple[tuple[date, date, datetime], ...]]
    retrieved_through: dict[str, datetime]
    facts: tuple[_PopulationFact, ...]
    observations: tuple[FeatureObservation, ...]
    outcomes: tuple[OutcomeObservation, ...]
    identity_manifests: dict[str, str]
    chronology: MiLBFeatureChronology | None


@dataclass(frozen=True)
class _Affiliation:
    team_id: str
    organization_id: str
    valid_from: date
    valid_through: date


def _resolve_artifact(snapshot_dir: Path, value: str) -> Path | None:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate if candidate.exists() else None
    return next((parent / candidate for parent in (snapshot_dir, *snapshot_dir.parents)
                 if (parent / candidate).exists()), None)


def verify_snapshot(snapshot_dir: Path) -> str:
    manifest_path = snapshot_dir / "manifest.json"
    payload = manifest_path.read_bytes()
    manifest = json.loads(payload)
    if manifest.get("provenance") != "real":
        raise ValueError("canonical training snapshot must have real provenance")
    artifacts = manifest.get("artifacts", ())
    if not artifacts:
        raise ValueError("canonical training snapshot lacks materialized artifacts")
    for artifact in artifacts:
        path = _resolve_artifact(snapshot_dir, artifact["path"])
        if path is None:
            raise ValueError(f"snapshot artifact missing: {artifact['path']}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != artifact["sha256"]:
            raise ValueError(f"snapshot artifact hash mismatch: {artifact['path']}")
        if path.suffix == ".parquet" and artifact.get("row_count") is not None:
            if pq.read_table(path).num_rows != artifact["row_count"]:
                raise ValueError(f"snapshot artifact row count mismatch: {artifact['path']}")
    if (manifest.get("incomplete_count", manifest.get("incomplete_game_count", 0))
            or manifest.get("mismatch_count", 0)):
        raise ValueError("partial or mismatched snapshot cannot build a training dataset")
    if manifest.get("source_vintage") != "retrospective_archived_retrieval":
        raise ValueError("canonical training snapshot must declare retrospective archived retrieval")
    return hashlib.sha256(payload).hexdigest()


def _snapshot_lane(snapshot_dir: Path) -> Literal["mlb", "milb"]:
    if snapshot_dir.parent.name != "snapshots" or snapshot_dir.parent.parent.name not in {"mlb", "milb"}:
        raise ValueError("training snapshot path does not identify an MLB or MiLB lane")
    return snapshot_dir.parent.parent.name  # type: ignore[return-value]


def _when(value: object) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("canonical source timestamps must include a UTC offset")
    return require_utc(parsed)


def _debut_status(value: object, observed_day: date) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token in {"true", "1", "yes"}:
        return True
    if token in {"false", "0", "no"}:
        return False
    try:
        return date.fromisoformat(token[:10]) <= observed_day
    except ValueError as exc:
        raise ValueError("canonical population has an invalid MLB debut value") from exc


def _identity_contract(snapshots: tuple[Path, ...], explicit: tuple[Path, ...]) -> tuple[
        tuple[_Affiliation, ...], tuple[_PopulationFact, ...], dict[str, str]]:
    bindings: dict[str, str] = {}
    for path in explicit:
        resolved = path.resolve()
        bindings[str(resolved)] = hashlib.sha256(resolved.read_bytes()).hexdigest()
    for snapshot in snapshots:
        source = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
        declared = tuple(source.get("identity_inputs", ())) + tuple(
            source.get("request_scope", {}).get("identity_inputs", ()))
        for row in declared:
            value = row.get("manifest_path") or row.get("path")
            if value is None:
                raise ValueError("source identity binding lacks a manifest path")
            resolved = _resolve_artifact(snapshot, str(value))
            if resolved is None:
                raise ValueError("source identity manifest is missing")
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
            if digest != row.get("sha256"):
                raise ValueError("source identity manifest hash differs")
            bindings[str(resolved.resolve())] = digest
    affiliations: list[_Affiliation] = []
    facts: list[_PopulationFact] = []
    for value, digest in sorted(bindings.items()):
        path = Path(value)
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError("bound identity manifest hash differs")
        manifest = json.loads(payload)
        if manifest.get("provenance") != "real":
            raise ValueError("bound identity snapshot must have real provenance")
        affiliation_path = None
        people_path = None
        intervals_path = None
        for artifact in manifest.get("artifacts", ()):
            artifact_path = _resolve_artifact(path.parent, artifact["path"])
            if (artifact_path is None
                    or hashlib.sha256(artifact_path.read_bytes()).hexdigest() != artifact["sha256"]):
                raise ValueError("bound identity artifact hash differs")
            if str(artifact["path"]).endswith("affiliations.json"):
                affiliation_path = artifact_path
            elif str(artifact["path"]).endswith("people.json"):
                people_path = artifact_path
            elif str(artifact["path"]).endswith("roster_intervals.json"):
                intervals_path = artifact_path
        if affiliation_path is None:
            raise ValueError("bound identity snapshot lacks dated affiliations")
        for row in json.loads(affiliation_path.read_text(encoding="utf-8")):
            if not all(row.get(key) for key in ("team_id", "organization_id", "valid_from", "valid_through")):
                continue
            affiliations.append(_Affiliation(team_id=str(row["team_id"]),
                organization_id=str(row["organization_id"]),
                valid_from=date.fromisoformat(str(row["valid_from"])[:10]),
                valid_through=date.fromisoformat(str(row["valid_through"])[:10])))
        people = ({str(row["person_id"]): row.get("mlb_debut")
                   for row in json.loads(people_path.read_text(encoding="utf-8"))}
                  if people_path is not None else {})
        if intervals_path is not None:
            for row in json.loads(intervals_path.read_text(encoding="utf-8")):
                if not all(row.get(key) for key in ("person_id", "organization_id", "valid_from")):
                    continue
                observed = _when(row["valid_from"])
                level = str(row.get("level_id") or "")
                facts.append(_PopulationFact(person_id=str(row["person_id"]),
                    organization_id=str(row["organization_id"]), observed_at=observed,
                    evidence_kind="dated_population",
                    mlb_debut=_debut_status(people.get(str(row["person_id"])), observed.date()),
                    source_lane="mlb" if level == "MLB" else "milb",
                    source_snapshot_sha256=digest))
    return tuple(affiliations), tuple(facts), bindings


def _organization_at(affiliations: tuple[_Affiliation, ...], team_id: object,
                     observed_day: date) -> str | None:
    matches = {row.organization_id for row in affiliations
               if row.team_id == str(team_id) and row.valid_from <= observed_day <= row.valid_through}
    if len(matches) > 1:
        raise ValueError("dated identity affiliations conflict for a canonical team")
    return next(iter(matches), None)


def _snapshot_contract(snapshot_dir: Path, digest: str, affiliations: tuple[_Affiliation, ...],
                       chronology: MiLBFeatureChronology | None = None) -> tuple[
        Literal["mlb", "milb"], tuple[tuple[date, date], ...], tuple[_PopulationFact, ...], datetime]:
    """Return lane-specific coverage and canonical, issue-dated population facts."""
    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    lane = _snapshot_lane(snapshot_dir)
    windows = tuple((date.fromisoformat(row["start_date"]), date.fromisoformat(row["end_date"]))
                    for row in manifest.get("schedule_windows", ()))
    if not windows:
        raise ValueError("training snapshot lacks dated schedule coverage")
    retrievals = tuple(_when(row["retrieved_at"])
                       for row in manifest.get("source_lineages", ()) if row.get("retrieved_at"))
    if not retrievals:
        raise ValueError("training snapshot lacks retrieval provenance")
    tzinfo = retrievals[0].tzinfo
    games_path = snapshot_dir / "game.parquet"
    game_rows = (pq.read_table(games_path).to_pylist()
                 if games_path.exists() and "_empty" not in pq.read_schema(games_path).names else ())
    games: dict[str, tuple[datetime, date]] = {}
    for row in game_rows:
        if row.get("game_type", "R") != "R":
            continue
        if lane == "milb" and chronology is not None:
            boundary = chronology.for_game(row["game_id"])
            when, identity_day = boundary.eligibility_at, boundary.official_date
        else:
            when = (_when(row["completion_at"]) if row.get("completion_at") else
                    datetime.combine(date.fromisoformat(str(row["official_date"])[:10]),
                                     datetime.max.time(), tzinfo=tzinfo))
            identity_day = when.date()
        games[str(row["game_id"])] = (when, identity_day)
    facts: list[_PopulationFact] = []
    for kind in ("batting", "pitching"):
        path = snapshot_dir / f"player_game_{kind}.parquet"
        if not path.exists() or "_empty" in pq.read_schema(path).names:
            continue
        for row in pq.read_table(path).to_pylist():
            game_timing = games.get(str(row["game_id"]))
            if game_timing is None:
                continue
            observed, identity_day = game_timing
            organization = _organization_at(affiliations, row.get("team_id"), identity_day)
            if organization is None:
                raise ValueError("regular player-game row lacks dated canonical organization evidence")
            facts.append(_PopulationFact(person_id=str(row["person_id"]), organization_id=organization,
                observed_at=observed, evidence_kind="prior_player_game",
                mlb_debut=True if lane == "mlb" else None, source_lane=lane,
                source_snapshot_sha256=digest))
    population_path = snapshot_dir / "population.parquet"
    if population_path.exists() and "_empty" not in pq.read_schema(population_path).names:
        for row in pq.read_table(population_path).to_pylist():
            if lane == "milb" and chronology is not None:
                # A unioned population row can contain both roster and game-result
                # evidence.  Only the independently dated non-game observations
                # are eligible here; game participation already uses the same
                # chronology boundary as its player-game primitives above.
                evidence = tuple(item for item in row.get("eligibility_evidence", ())
                                 if item.get("population_source") != "game_result")
                for item in evidence:
                    if item.get("observation_date") is None:
                        continue
                    observed_day = date.fromisoformat(str(item["observation_date"])[:10])
                    organization = _organization_at(affiliations, row.get("team_id"), observed_day)
                    declared_organization = item.get("organization_id", row.get("organization_id"))
                    if (declared_organization is not None and organization is not None
                            and str(declared_organization) != organization):
                        raise ValueError("canonical population organization conflicts with dated identity")
                    if organization is None:
                        continue
                    observed = datetime.combine(observed_day, datetime.max.time(), tzinfo=tzinfo)
                    facts.append(_PopulationFact(person_id=str(row["person_id"]),
                        organization_id=str(organization), observed_at=observed,
                        evidence_kind="dated_population",
                        mlb_debut=_debut_status(item.get("mlb_debut"), observed_day),
                        source_lane=lane, source_snapshot_sha256=digest))
                continue
            if row.get("observation_date") is None:
                continue
            observed_day = date.fromisoformat(str(row["observation_date"])[:10])
            organization = _organization_at(affiliations, row.get("team_id"), observed_day)
            if (row.get("organization_id") is not None and organization is not None
                    and str(row["organization_id"]) != organization):
                raise ValueError("canonical population organization conflicts with dated identity")
            if organization is None:
                continue
            observed = datetime.combine(observed_day, datetime.max.time(), tzinfo=tzinfo)
            facts.append(_PopulationFact(person_id=str(row["person_id"]), organization_id=str(organization),
                observed_at=observed, evidence_kind="dated_population",
                mlb_debut=_debut_status(row.get("mlb_debut"), observed_day), source_lane=lane,
                source_snapshot_sha256=digest))
    return lane, windows, tuple(facts), max(retrievals)


def _covers(windows: tuple[tuple[date, date], ...], start: date, end: date) -> bool:
    cursor = start
    for left, right in sorted(windows):
        if right < cursor:
            continue
        if left > cursor:
            return False
        cursor = max(cursor, right + timedelta(days=1))
        if cursor > end:
            return True
    return cursor > end


def _canonical_sources(
    snapshots: tuple[Path, ...],
    identity_manifests: tuple[Path, ...] = (),
    chronology_sources: tuple[tuple[Path, str], ...] = (),
) -> _SourceState:
    if not snapshots:
        raise ValueError("training datasets require canonical snapshots")
    hashes = tuple(verify_snapshot(path) for path in snapshots)
    affiliations, identity_facts, identity_bindings = _identity_contract(snapshots, identity_manifests)
    milb_snapshots = tuple(path for path in snapshots if _snapshot_lane(path) == "milb")
    if chronology_sources and not milb_snapshots:
        raise ValueError("chronology sources were supplied without a MiLB snapshot")
    chronology = (resolve_milb_feature_chronology(
        milb_snapshots, source_indexes=chronology_sources) if milb_snapshots else None)
    coverage: dict[str, list[tuple[date, date]]] = {"mlb": [], "milb": []}
    coverage_proofs: dict[str, list[tuple[date, date, datetime]]] = {"mlb": [], "milb": []}
    retrieved: dict[str, list[datetime]] = {"mlb": [], "milb": []}
    facts: list[_PopulationFact] = list(identity_facts)
    for path, digest in zip(snapshots, hashes, strict=True):
        lane, windows, snapshot_facts, clock = _snapshot_contract(
            path, digest, affiliations, chronology=chronology)
        coverage[lane].extend(windows)
        coverage_proofs[lane].extend((left, right, clock) for left, right in windows)
        retrieved[lane].append(clock)
        facts.extend(snapshot_facts)
    observations = tuple(row for path in snapshots for kind in ("batting", "pitching")
                         for row in load_player_game_observations(
                             path, kind=kind, chronology=chronology))
    if {row.source_snapshot_sha256 for row in observations} - set(hashes):
        raise ValueError("observation references an unverified source snapshot")
    outcomes = tuple(OutcomeObservation(person_id=row.person_id, event_at=row.event_at,
        exposure=int(row.values.get("plate_appearances", row.values.get("batters_faced", 0))),
        successes=int(row.values.get("hits", row.values.get("strike_outs", 0))),
        level_id=row.level_id or "unknown", game_type=row.game_type,
        stat_kind=row.stat_kind or "batting", observation_id=row.observation_id,
        source_snapshot_sha256=row.source_snapshot_sha256) for row in observations)
    return _SourceState(snapshots=snapshots, snapshot_hashes=hashes,
        coverage={key: tuple(value) for key, value in coverage.items()},
        coverage_proofs={key: tuple(value) for key, value in coverage_proofs.items()},
        retrieved_through={key: max(value) for key, value in retrieved.items() if value},
        facts=tuple(facts), observations=observations, outcomes=outcomes,
        identity_manifests=identity_bindings, chronology=chronology)


def _same_window_shape(row: EvaluationRow, spec, fold, partition: str) -> None:
    window = spec.target_windows[0]
    shape = lambda value: (value.month, value.day, value.hour, value.minute, value.second, value.microsecond)
    if (shape(row.target_start) != shape(window.target_start)
            or shape(row.target_end) != shape(window.target_end)
            or row.target_end.year - row.target_start.year != window.target_end.year - window.target_start.year):
        raise ValueError("example does not match the frozen target-window shape")
    if row.target_start - row.feature_cutoff != window.target_start - window.issue_cutoff:
        raise ValueError("example feature cutoff does not match frozen issue semantics")
    bounds = ((fold.train_start, fold.train_end) if partition == "train"
              else (fold.validation_start, fold.validation_end))
    if not bounds[0] <= row.target_start <= row.target_end <= bounds[1]:
        raise ValueError("example target is outside the frozen fold partition")
    if fold.final_holdout and partition == "evaluation" and (
            row.target_start != window.target_start or row.target_end != window.target_end):
        raise ValueError("final evaluation example must use the exact frozen target window")


def _evidence_for(state: _SourceState, *, row: EvaluationRow,
                  target_stat_kind: Literal["batting", "pitching"]) -> tuple[PopulationEvidenceRow, bool | None]:
    prior = tuple(fact for fact in state.facts
                  if fact.person_id == row.person_id and fact.observed_at <= row.feature_cutoff)
    matching = tuple(fact for fact in prior if fact.organization_id == row.organization_id)
    if not matching:
        raise ValueError("example lacks verified issue-dated population and canonical organization evidence")
    selected = max(matching, key=lambda fact: (
        fact.observed_at, fact.evidence_kind == "dated_population", fact.source_snapshot_sha256))
    played_mlb = any(fact.source_lane == "mlb" and fact.evidence_kind == "prior_player_game"
                     for fact in prior)
    known = sorted((fact for fact in prior if fact.mlb_debut is not None),
                   key=lambda fact: fact.observed_at)
    if any(left.mlb_debut is True and right.mlb_debut is False
           for left, right in zip(known, known[1:])):
        raise ValueError("population evidence reverses a dated prior MLB debut")
    if played_mlb and any(fact.mlb_debut is False and fact.observed_at >=
                           min(row.observed_at for row in prior
                               if row.source_lane == "mlb" and row.evidence_kind == "prior_player_game")
                           for fact in known):
        raise ValueError("population evidence conflicts with a dated MLB game")
    debut = True if played_mlb else known[-1].mlb_debut if known else None
    return PopulationEvidenceRow(row_id=row.row_id, person_id=row.person_id,
        organization_id=row.organization_id, eligible_at=selected.observed_at,
        evidence_kind=selected.evidence_kind, source_lane=selected.source_lane,
        target_stat_kind=target_stat_kind,
        source_snapshot_sha256=selected.source_snapshot_sha256), debut


def _model_rows_sha(rows: tuple[BaseModel, ...]) -> str:
    payload = json.dumps([row.model_dump(mode="json") for row in rows], sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _derive_semantics(*, spec, fold, state: _SourceState,
                      cohort_rows: tuple[tuple[EvaluationRow, Literal["train", "evaluation"],
                                               Literal["batting", "pitching"]], ...],
                      preregistration_sha256_value: str) -> dict[str, tuple | FoldPreprocessor]:
    if spec.vintage.value != "retrospective":
        raise ValueError("retrospective archived snapshots cannot backdate strict as-issued availability")
    if not cohort_rows:
        raise ValueError("dataset contract has no cohort rows")
    features: list[PointInTimeFeature] = []
    labels: list[CalendarOutcomeLabel] = []
    population: list[PopulationEvidenceRow] = []
    train: list[EvaluationRow] = []
    evaluate: list[EvaluationRow] = []
    follow_up_labels: dict[str, CalendarOutcomeLabel] = {}
    window = spec.target_windows[0]
    maturity_delta = window.mature_at - window.target_end
    if maturity_delta <= timedelta(0):
        raise ValueError("frozen target maturity must follow the inclusive target end")
    for supplied, partition, target_stat_kind in cohort_rows:
        _same_window_shape(supplied, spec, fold, partition)
        if state.chronology is not None:
            state.chronology.require_supported_cutoff(
                supplied.feature_cutoff,
                lookback_start=supplied.feature_cutoff - timedelta(days=1095),
            )
        completed_windows = tuple((left, right) for left, right, retrieved_at
                                  in state.coverage_proofs.get("mlb", ())
                                  if retrieved_at > supplied.target_end)
        if not _covers(completed_windows, supplied.target_start.date(), supplied.target_end.date()):
            raise ValueError("verified MLB snapshots do not cover the complete target window")
        evidence, veteran_mlb_debut = _evidence_for(
            state, row=supplied, target_stat_kind=target_stat_kind)
        population.append(evidence)
        built_features = build_asof_features(state.observations, cutoff=supplied.feature_cutoff,
            prohibited_columns=(), population=(FeaturePopulationMember(person_id=supplied.person_id,
                eligible_at_issue=True, population_evidence_sha256=evidence.source_snapshot_sha256),))
        if len(built_features) != 1:
            raise ValueError("each eligible example must produce one feature row")
        features.append(built_features[0].model_copy(update={"row_id": supplied.row_id}))
        mature_through = supplied.target_end + maturity_delta
        if partition == "train" and mature_through > fold.fit_cutoff:
            raise ValueError("exclusive training follow-up endpoint exceeds the frozen fit cutoff")
        built_labels = build_calendar_labels((PopulationMember(person_id=supplied.person_id,
            eligible_at_issue=True, prior_history_observed=True, follow_up_complete=True,
            follow_up_complete_through=mature_through,
            arrival_observed_through=supplied.target_end,
            veteran_mlb_debut=veteran_mlb_debut),), state.outcomes,
            target_start=supplied.target_start, target_end=supplied.target_end,
            target_stat_kind=target_stat_kind)
        if len(built_labels) != 1:
            raise ValueError("eligible example lacks a label row")
        label = built_labels[0].model_copy(update={"person_id": supplied.person_id,
                                                   "row_id": supplied.row_id})
        labels.append(label)
        expected = EvaluationRow(row_id=supplied.row_id, person_id=supplied.person_id,
            organization_id=supplied.organization_id, feature_cutoff=supplied.feature_cutoff,
            target_start=supplied.target_start, target_end=supplied.target_end,
            follow_up_complete_through=mature_through, available_at=None,
            availability_provenance=AvailabilityProvenance.RETROSPECTIVE)
        (train if partition == "train" else evaluate).append(expected)
        if partition == "train":
            follow_up_labels[supplied.row_id] = label
    validate_fold_rows(train, evaluate, fold=fold, vintage=spec.vintage, regime=spec.regime)
    training_features = tuple(feature for feature, (_, partition, _) in zip(features, cohort_rows, strict=True)
                              if partition == "train")
    population_tuple = tuple(population)
    preprocessor = FoldPreprocessor.fit(training_features,
        preregistration_sha256=preregistration_sha256_value, fold_id=fold.fold_id,
        fit_cutoff=fold.fit_cutoff, population_sha256=_model_rows_sha(population_tuple),
        source_snapshot_sha256s=state.snapshot_hashes)
    follow_up = tuple(TrainingFollowUp(row_id=row.row_id, origin=row.target_start,
        observed_end=(follow_up_labels[row.row_id].arrival_at
                      if follow_up_labels[row.row_id].arrived is True
                      and follow_up_labels[row.row_id].arrival_at is not None
                      else row.follow_up_complete_through),
        event_observed=follow_up_labels[row.row_id].arrived is True) for row in train)
    return {"features": tuple(features), "labels": tuple(labels), "train": tuple(train),
            "evaluation": tuple(evaluate), "follow_up": follow_up,
            "population": population_tuple, "preprocessor": preprocessor}


def validate_semantic_replay(*, spec, fold, source_manifest_paths: tuple[Path, ...],
                             identity_manifest_paths: tuple[Path, ...],
                             chronology_binding: ChronologyContractBinding | None,
                             features: tuple[PointInTimeFeature, ...],
                             labels: tuple[CalendarOutcomeLabel, ...],
                             train_rows: tuple[EvaluationRow, ...],
                             evaluation_rows: tuple[EvaluationRow, ...],
                             training_follow_up: tuple[TrainingFollowUp, ...],
                             population_evidence: tuple[PopulationEvidenceRow, ...],
                             cohort_inputs: tuple[CohortInputRow, ...],
                             preprocessor: FoldPreprocessor,
                             preregistration_sha256_value: str) -> None:
    """Recompute every public contract value from its bound canonical source bytes."""
    snapshots = tuple(path.resolve().parent for path in source_manifest_paths)
    chronology_sources = (tuple((Path(path), digest)
                                for path, digest in chronology_binding.source_indexes.items())
                          if chronology_binding is not None else ())
    state = _canonical_sources(snapshots, identity_manifest_paths, chronology_sources)
    if (chronology_binding is not None
            and (state.chronology.binding if state.chronology is not None else None)
            != chronology_binding):
        raise ValueError("dataset contract chronology differs from raw semantic replay")
    partition = {row.row_id: "train" for row in train_rows}
    partition.update({row.row_id: "evaluation" for row in evaluation_rows})
    rows = {row.row_id: row for row in train_rows + evaluation_rows}
    if len(rows) != len(train_rows) + len(evaluation_rows):
        raise ValueError("semantic replay cohort IDs are not unique")
    evidence_by_id = {row.row_id: row for row in population_evidence}
    cohort = []
    for value in cohort_inputs:
        row = rows.get(value.row_id)
        evidence = evidence_by_id.get(value.row_id)
        if row is None or evidence is None:
            continue
        if (partition[value.row_id] != value.partition
                or evidence.target_stat_kind != value.target_stat_kind
                or (row.person_id, row.organization_id, row.feature_cutoff, row.target_start, row.target_end)
                != (value.person_id, value.organization_id, value.feature_cutoff,
                    value.target_start, value.target_end)):
            raise ValueError("persisted cohort input differs from its evaluation row")
        cohort.append((row, value.partition, value.target_stat_kind))
    if len(cohort) != len(rows) or len(cohort_inputs) != len(rows):
        raise ValueError("semantic replay population does not cover the cohort")
    replay = _derive_semantics(spec=spec, fold=fold, state=state, cohort_rows=tuple(cohort),
                               preregistration_sha256_value=preregistration_sha256_value)
    expected = {"features": features, "labels": labels, "train": train_rows,
                "evaluation": evaluation_rows, "follow_up": training_follow_up,
                "population": population_evidence, "preprocessor": preprocessor}
    for name, value in expected.items():
        if replay[name] != value:
            raise ValueError(f"dataset contract {name} differs from canonical semantic replay")


def build_training_datasets(*, root: Path, preregistration_path: Path, spec_id: str, fold_id: str,
                            snapshots: tuple[Path, ...], observations: tuple[FeatureObservation, ...] | None = None,
                            outcomes: tuple[OutcomeObservation, ...] | None = None,
                            examples: tuple[CohortExample, ...], prohibited_columns: tuple[str, ...],
                            identity_manifests: tuple[Path, ...] = (),
                            chronology_sources: tuple[tuple[Path, str], ...] = ()) -> DatasetBuildResult:
    """Derive folds, cutoffs, populations, preprocessing and separate artifacts internally."""
    prereg = Preregistration.model_validate_json(preregistration_path.read_text())
    prereg_sha = preregistration_sha256(prereg)
    spec = next((row for row in prereg.specs if row.spec_id == spec_id), None)
    if spec is None:
        raise ValueError("unknown frozen spec")
    fold = next((row for row in spec.folds if row.fold_id == fold_id), None)
    if fold is None:
        raise ValueError("unknown frozen fold")
    if observations is not None or outcomes is not None:
        raise ValueError("training observations and outcomes must be derived from verified snapshots")
    if not any(_snapshot_lane(path) == "mlb" for path in snapshots):
        raise ValueError("verified MLB snapshots do not cover the complete target window")
    state = _canonical_sources(snapshots, identity_manifests, chronology_sources)
    if prohibited_columns:
        poisoned = set(prohibited_columns) & {key for row in state.observations for key in row.values}
        if poisoned:
            raise ValueError(f"prohibited feature columns: {sorted(poisoned)}")
    supplied_rows: list[tuple[EvaluationRow, Literal["train", "evaluation"], Literal["batting", "pitching"]]] = []
    cohort_inputs: list[CohortInputRow] = []
    for example in examples:
        if any(value is not None for value in (example.birth_date, example.level_id, example.role)):
            raise ValueError("age, level, and role require bound dated canonical source fields")
        provisional = EvaluationRow(row_id=example.row_id, person_id=example.person_id,
            organization_id=example.organization_id, feature_cutoff=example.feature_cutoff,
            target_start=example.target_start, target_end=example.target_end,
            follow_up_complete_through=example.target_end, available_at=None,
            availability_provenance=AvailabilityProvenance.RETROSPECTIVE)
        supplied_rows.append((provisional, example.partition, example.target_stat_kind))
        cohort_inputs.append(CohortInputRow(row_id=example.row_id, person_id=example.person_id,
            organization_id=example.organization_id, partition=example.partition,
            feature_cutoff=example.feature_cutoff, target_start=example.target_start,
            target_end=example.target_end, target_stat_kind=example.target_stat_kind))
    semantics = _derive_semantics(spec=spec, fold=fold, state=state,
        cohort_rows=tuple(supplied_rows), preregistration_sha256_value=prereg_sha)
    features = semantics["features"]
    labels = semantics["labels"]
    train_rows = semantics["train"]
    evaluation_rows = semantics["evaluation"]
    follow_up = semantics["follow_up"]
    population = semantics["population"]
    preprocessor = semantics["preprocessor"]
    assert isinstance(preprocessor, FoldPreprocessor)
    labels_by_id = {row.row_id: row for row in labels}
    for example in examples:
        if example.veteran_mlb_debut is None:
            continue
        expected_path = "veteran_return" if example.veteran_mlb_debut else "prospect_first_arrival"
        if labels_by_id[example.row_id].population_path != expected_path:
            raise ValueError("caller MLB debut status differs from canonical dated evidence")
    fold_label = fold_id.removeprefix(f"{spec_id}-")
    artifact_version = "v5" if state.chronology is not None else "v4"
    feature_manifest = materialize_dataset(root, kind="features",
        dataset_id=f"{spec_id}-{fold_label}-features-{artifact_version}", rows=features,
        preregistration_sha256=prereg_sha, source_snapshot_sha256s=state.snapshot_hashes,
        cutoff=fold.fit_cutoff.isoformat())
    label_manifest = materialize_dataset(root, kind="labels",
        dataset_id=f"{spec_id}-{fold_label}-labels-{artifact_version}", rows=labels,
        preregistration_sha256=prereg_sha, source_snapshot_sha256s=state.snapshot_hashes,
        cutoff=spec.target_windows[0].target_end.isoformat(),
        row_grain="preregistered-person-target-window")
    source_manifests = {str((path / "manifest.json").resolve()): digest
                        for path, digest in zip(snapshots, state.snapshot_hashes, strict=True)}
    contract_manifest = materialize_dataset_contract(root,
        dataset_id=f"{spec_id}-{fold_label}-contract-{artifact_version}", spec_id=spec_id,
        fold_id=fold_id, preregistration_sha256=prereg_sha,
        feature_manifest=feature_manifest, label_manifest=label_manifest,
        train_rows=train_rows, evaluation_rows=evaluation_rows, training_follow_up=follow_up,
        population_evidence=population, cohort_inputs=cohort_inputs, preprocessor=preprocessor,
        source_manifests=source_manifests, identity_manifests=state.identity_manifests,
        chronology_binding=(state.chronology.binding if state.chronology is not None else None))
    load_dataset_contract(root, contract_manifest["manifest_path"],
                          preregistration_path=preregistration_path)
    return DatasetBuildResult(spec_id=spec_id, fold_id=fold_id,
        preregistration_sha256=prereg_sha, feature_manifest=feature_manifest,
        label_manifest=label_manifest, preprocessor=preprocessor,
        feature_rows=features, label_rows=labels, contract_manifest=contract_manifest)
