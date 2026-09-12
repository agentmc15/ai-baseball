"""Immutable, separately manifested feature and label datasets."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from baseball_core.contracts import require_utc
from baseball_core.paths import contained_path
from .chronology import ChronologyContractBinding


def _bytes(rows: Iterable[BaseModel]) -> bytes:
    values = [row.model_dump(mode="json") for row in rows]
    return (json.dumps(values, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _immutable(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() != payload:
        raise FileExistsError(f"immutable training artifact differs: {path}")
    path.write_bytes(payload)


def materialize_dataset(root: Path, *, kind: str, dataset_id: str,
                        rows: Iterable[BaseModel], preregistration_sha256: str,
                        source_snapshot_sha256s: Iterable[str], cutoff: str,
                        row_grain: str = "person-cutoff", supersedes: str | None = None) -> dict[str, Any]:
    root = root.resolve()
    if kind not in {"features", "labels"}: raise ValueError("dataset kind must be features or labels")
    typed_rows=tuple(rows)
    expected={"features":"PointInTimeFeature","labels":"CalendarOutcomeLabel"}[kind]
    if any(type(row).__name__ != expected for row in typed_rows):
        raise TypeError(f"{kind} materialization requires typed {expected} rows")
    payload = _bytes(typed_rows)
    digest = hashlib.sha256(payload).hexdigest()
    relative = Path("training") / kind / dataset_id / f"{kind}.json"
    target = contained_path(root, relative); _immutable(target, payload)
    manifest = {"schema_version":"1.0.0", "dataset_id":dataset_id, "kind":kind,
        "preregistration_sha256":preregistration_sha256, "cutoff":cutoff,
        "row_count":len(json.loads(payload)), "data_path":str(relative), "data_sha256":digest,
        "row_grain":row_grain, "supersedes":supersedes,
        "source_snapshot_sha256s":sorted(set(source_snapshot_sha256s)),
        "contains_observed_targets":kind == "labels"}
    manifest_bytes = (json.dumps(manifest,sort_keys=True,separators=(",",":"))+"\n").encode()
    manifest_path = target.parent / "manifest.json"; _immutable(manifest_path,manifest_bytes)
    return {**manifest,"manifest_path":str(manifest_path.relative_to(root)),
            "manifest_sha256":hashlib.sha256(manifest_bytes).hexdigest()}


class PopulationEvidenceRow(BaseModel):
    """Issue-dated eligibility fact derived from a verified canonical snapshot."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    person_id: str
    organization_id: str
    eligible_at: datetime
    evidence_kind: Literal["prior_player_game", "dated_population"]
    source_lane: Literal["mlb", "milb"]
    target_stat_kind: Literal["batting", "pitching"]
    source_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def dated_before_use(self) -> "PopulationEvidenceRow":
        require_utc(self.eligible_at)
        return self


class CohortInputRow(BaseModel):
    """Normalized public build input persisted so semantic replay has no hidden caller state."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    row_id: str
    person_id: str
    organization_id: str
    partition: Literal["train", "evaluation"]
    feature_cutoff: datetime
    target_start: datetime
    target_end: datetime
    target_stat_kind: Literal["batting", "pitching"]

    @field_validator("feature_cutoff", "target_start", "target_end")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return require_utc(value)


class DatasetContractManifest(BaseModel):
    """Hash-bound inputs consumed by the frozen T17 evaluation interfaces."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0.0", "1.1.0"] = "1.0.0"
    dataset_id: str
    spec_id: str
    fold_id: str
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    feature_manifest_path: str
    feature_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    label_manifest_path: str
    label_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    train_rows_path: str
    train_rows_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evaluation_rows_path: str
    evaluation_rows_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    training_follow_up_path: str
    training_follow_up_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    population_evidence_path: str
    population_evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    cohort_inputs_path: str
    cohort_inputs_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    preprocessor_path: str
    preprocessor_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_manifests: dict[str, str]
    identity_manifests: dict[str, str]
    chronology_binding: ChronologyContractBinding | None = None

    @model_validator(mode="after")
    def source_inputs_exist(self) -> "DatasetContractManifest":
        if not self.source_manifests or not self.identity_manifests:
            raise ValueError("dataset contract requires verified source manifests")
        if any(len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
               for value in (*self.source_manifests.values(), *self.identity_manifests.values())):
            raise ValueError("source manifest hashes must be SHA-256 digests")
        if (self.schema_version == "1.1.0") != (self.chronology_binding is not None):
            raise ValueError("dataset contract schema and chronology binding disagree")
        return self


def _write_typed(root: Path, relative: Path, rows: Iterable[BaseModel]) -> tuple[str, str]:
    payload = json.dumps([row.model_dump(mode="json") for row in rows], sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    target = contained_path(root, relative)
    _immutable(target, payload)
    return str(relative), hashlib.sha256(payload).hexdigest()


def materialize_dataset_contract(root: Path, *, dataset_id: str, spec_id: str, fold_id: str,
                                 preregistration_sha256: str, feature_manifest: dict[str, Any],
                                 label_manifest: dict[str, Any], train_rows: Iterable[BaseModel],
                                 evaluation_rows: Iterable[BaseModel], training_follow_up: Iterable[BaseModel],
                                 population_evidence: Iterable[PopulationEvidenceRow],
                                 cohort_inputs: Iterable[CohortInputRow],
                                 preprocessor: BaseModel, source_manifests: dict[str, str],
                                 identity_manifests: dict[str, str],
                                 chronology_binding: ChronologyContractBinding | None = None) -> dict[str, Any]:
    """Persist one complete build contract only after every typed input validates."""
    root = root.resolve()
    from .features import FoldPreprocessor
    from .scores import TrainingFollowUp
    from .splits import EvaluationRow
    train, evaluate, follow_up, population = (tuple(train_rows), tuple(evaluation_rows),
                                               tuple(training_follow_up), tuple(population_evidence))
    inputs = tuple(cohort_inputs)
    if not train or not evaluate or not population:
        raise ValueError("dataset contract requires train, evaluation, and population evidence")
    if any(type(row) is not EvaluationRow for row in train + evaluate):
        raise TypeError("dataset contract requires typed EvaluationRow lists")
    if any(type(row) is not TrainingFollowUp for row in follow_up) or not follow_up:
        raise TypeError("dataset contract requires a nonempty typed TrainingFollowUp list")
    if type(preprocessor) is not FoldPreprocessor:
        raise TypeError("dataset contract requires a typed FoldPreprocessor")
    if {row.row_id for row in population} != {row.row_id for row in train + evaluate}:
        raise ValueError("population evidence must cover every and only evaluation row")
    if {row.row_id for row in inputs} != {row.row_id for row in train + evaluate}:
        raise ValueError("cohort inputs must cover every and only evaluation row")
    base = Path("training/contracts") / dataset_id
    train_path, train_sha = _write_typed(root, base / "train_rows.json", train)
    eval_path, eval_sha = _write_typed(root, base / "evaluation_rows.json", evaluate)
    follow_path, follow_sha = _write_typed(root, base / "training_follow_up.json", follow_up)
    population_path, population_sha = _write_typed(root, base / "population_evidence.json", population)
    inputs_path, inputs_sha = _write_typed(root, base / "cohort_inputs.json", inputs)
    preprocessor_payload = (json.dumps(preprocessor.model_dump(mode="json"), sort_keys=True,
                                       separators=(",", ":")) + "\n").encode()
    preprocessor_path = base / "preprocessor.json"
    _immutable(contained_path(root, preprocessor_path), preprocessor_payload)
    manifest = DatasetContractManifest(
        schema_version="1.1.0" if chronology_binding is not None else "1.0.0",
        dataset_id=dataset_id, spec_id=spec_id, fold_id=fold_id,
        preregistration_sha256=preregistration_sha256,
        feature_manifest_path=feature_manifest["manifest_path"],
        feature_manifest_sha256=feature_manifest["manifest_sha256"],
        label_manifest_path=label_manifest["manifest_path"], label_manifest_sha256=label_manifest["manifest_sha256"],
        train_rows_path=train_path, train_rows_sha256=train_sha,
        evaluation_rows_path=eval_path, evaluation_rows_sha256=eval_sha,
        training_follow_up_path=follow_path, training_follow_up_sha256=follow_sha,
        population_evidence_path=population_path, population_evidence_sha256=population_sha,
        cohort_inputs_path=inputs_path, cohort_inputs_sha256=inputs_sha,
        preprocessor_path=str(preprocessor_path),
        preprocessor_sha256=hashlib.sha256(preprocessor_payload).hexdigest(),
        source_manifests=source_manifests, identity_manifests=identity_manifests,
        chronology_binding=chronology_binding)
    manifest_value = manifest.model_dump(mode="json", exclude_none=True)
    payload = (json.dumps(manifest_value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    target = contained_path(root, base / "manifest.json")
    _immutable(target, payload)
    return {**manifest_value, "manifest_path": str(target.relative_to(root)),
            "manifest_sha256": hashlib.sha256(payload).hexdigest()}


def load_dataset_contract(root: Path, manifest_path: str | Path, *, preregistration_path: Path | None = None,
                          preregistration: Any | None = None) -> dict[str, Any]:
    """Reload and revalidate every byte and frozen T17 input in a persisted T18 build."""
    from .evaluation import Preregistration, preregistration_sha256
    from .features import FoldPreprocessor, PointInTimeFeature
    from .labels import CalendarOutcomeLabel
    from .scores import TrainingFollowUp
    from .splits import EvaluationRow, validate_fold_rows
    root = root.resolve()
    target = contained_path(root, manifest_path)
    manifest = DatasetContractManifest.model_validate_json(target.read_text(encoding="utf-8"))
    if (preregistration_path is None) == (preregistration is None):
        raise ValueError("supply exactly one preregistration source")
    prereg = (Preregistration.model_validate(preregistration) if preregistration is not None else
              Preregistration.model_validate_json(preregistration_path.read_text(encoding="utf-8")))
    if manifest.preregistration_sha256 != preregistration_sha256(prereg):
        raise ValueError("dataset contract differs from frozen preregistration")
    spec = next((row for row in prereg.specs if row.spec_id == manifest.spec_id), None)
    fold = next((row for row in spec.folds if row.fold_id == manifest.fold_id), None) if spec else None
    if spec is None or fold is None:
        raise ValueError("dataset contract references an unknown frozen spec or fold")
    def verified(path: str, digest: str) -> bytes:
        candidate = Path(path)
        resolved = candidate.resolve() if candidate.is_absolute() else contained_path(root, candidate)
        payload = resolved.read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError(f"dataset contract input hash differs: {path}")
        return payload
    for path, digest in manifest.source_manifests.items():
        source_payload = verified(path, digest)
        source = json.loads(source_payload)
        if (source.get("provenance") != "real"
                or source.get("incomplete_count", source.get("incomplete_game_count", 0))
                or source.get("mismatch_count", 0)):
            raise ValueError("dataset contract source snapshot is not complete real evidence")
        source_path = Path(path).resolve()
        for artifact in source.get("artifacts", ()):
            artifact_path = Path(artifact["path"])
            if not artifact_path.is_absolute():
                artifact_path = next((parent / artifact_path for parent in source_path.parents
                                      if (parent / artifact_path).exists()), artifact_path)
            if not artifact_path.exists() or hashlib.sha256(artifact_path.read_bytes()).hexdigest() != artifact["sha256"]:
                raise ValueError("dataset contract source artifact hash differs")
    for path, digest in manifest.identity_manifests.items():
        identity_payload = verified(path, digest)
        identity = json.loads(identity_payload)
        if identity.get("provenance") != "real":
            raise ValueError("dataset contract identity snapshot is not real evidence")
        identity_path = Path(path).resolve()
        for artifact in identity.get("artifacts", ()):
            artifact_path = Path(artifact["path"])
            if not artifact_path.is_absolute():
                artifact_path = next((parent / artifact_path for parent in identity_path.parents
                                      if (parent / artifact_path).exists()), artifact_path)
            if (not artifact_path.exists()
                    or hashlib.sha256(artifact_path.read_bytes()).hexdigest() != artifact["sha256"]):
                raise ValueError("dataset contract identity artifact hash differs")
    feature_manifest = json.loads(verified(manifest.feature_manifest_path, manifest.feature_manifest_sha256))
    label_manifest = json.loads(verified(manifest.label_manifest_path, manifest.label_manifest_sha256))
    for row, kind in ((feature_manifest, "features"), (label_manifest, "labels")):
        if row.get("kind") != kind or row.get("preregistration_sha256") != manifest.preregistration_sha256:
            raise ValueError("dataset manifest kind or preregistration differs")
        verified(row["data_path"], row["data_sha256"])
        if set(row.get("source_snapshot_sha256s", ())) != set(manifest.source_manifests.values()):
            raise ValueError("dataset manifest source snapshots differ from the build contract")
    features = tuple(PointInTimeFeature.model_validate(x) for x in json.loads(
        verified(feature_manifest["data_path"], feature_manifest["data_sha256"])))
    labels = tuple(CalendarOutcomeLabel.model_validate(x) for x in json.loads(
        verified(label_manifest["data_path"], label_manifest["data_sha256"])))
    train = tuple(EvaluationRow.model_validate(x) for x in json.loads(
        verified(manifest.train_rows_path, manifest.train_rows_sha256)))
    evaluate = tuple(EvaluationRow.model_validate(x) for x in json.loads(
        verified(manifest.evaluation_rows_path, manifest.evaluation_rows_sha256)))
    follow_up = tuple(TrainingFollowUp.model_validate(x) for x in json.loads(
        verified(manifest.training_follow_up_path, manifest.training_follow_up_sha256)))
    population = tuple(PopulationEvidenceRow.model_validate(x) for x in json.loads(
        verified(manifest.population_evidence_path, manifest.population_evidence_sha256)))
    cohort_inputs = tuple(CohortInputRow.model_validate(x) for x in json.loads(
        verified(manifest.cohort_inputs_path, manifest.cohort_inputs_sha256)))
    preprocessor = FoldPreprocessor.model_validate_json(
        verified(manifest.preprocessor_path, manifest.preprocessor_sha256))
    source_hashes=set(manifest.source_manifests.values()) | set(manifest.identity_manifests.values())
    if (not set(preprocessor.source_snapshot_sha256s) <= source_hashes
            or any(not set(row.source_snapshot_sha256s) <= source_hashes for row in features)
            or any(row.source_snapshot_sha256 not in source_hashes for row in population)):
        raise ValueError("typed dataset rows reference an unverified source snapshot")
    validate_fold_rows(train, evaluate, fold=fold, vintage=spec.vintage, regime=spec.regime)
    window = spec.target_windows[0]
    if spec.target_family.value != "game":
        shape = lambda value: (value.month, value.day, value.hour, value.minute, value.second, value.microsecond)
        span = window.target_end.year - window.target_start.year
        if any(shape(row.target_start) != shape(window.target_start)
               or shape(row.target_end) != shape(window.target_end)
               or row.target_end.year - row.target_start.year != span for row in train + evaluate):
            raise ValueError("reloaded rows do not match the frozen target-window shape")
        if fold.final_holdout and any(row.target_start != window.target_start
                or row.target_end != window.target_end or row.feature_cutoff > window.issue_cutoff
                or row.follow_up_complete_through is None or row.follow_up_complete_through < window.mature_at
                for row in evaluate):
            raise ValueError("reloaded final rows do not match the frozen target and maturity")
    ids = [row.row_id for row in labels]
    if ids != [row.row_id for row in features] or set(ids) != {row.row_id for row in train + evaluate}:
        raise ValueError("reloaded feature, label, and evaluation populations differ")
    if preprocessor.fitted_row_ids != tuple(row.row_id for row in train):
        raise ValueError("preprocessor was not fitted on exactly the training partition")
    if {row.row_id for row in population} != set(ids):
        raise ValueError("reloaded population evidence does not cover the cohort")
    if {row.row_id for row in cohort_inputs} != set(ids):
        raise ValueError("reloaded cohort inputs do not cover the cohort")
    if {row.row_id for row in follow_up} != {row.row_id for row in train}:
        raise ValueError("training follow-up does not cover exactly the training partition")
    from .pipeline import validate_semantic_replay
    validate_semantic_replay(
        spec=spec,
        fold=fold,
        source_manifest_paths=tuple(Path(path) for path in manifest.source_manifests),
        identity_manifest_paths=tuple(Path(path) for path in manifest.identity_manifests),
        chronology_binding=manifest.chronology_binding,
        features=features,
        labels=labels,
        train_rows=train,
        evaluation_rows=evaluate,
        training_follow_up=follow_up,
        population_evidence=population,
        cohort_inputs=cohort_inputs,
        preprocessor=preprocessor,
        preregistration_sha256_value=manifest.preregistration_sha256,
    )
    return {"manifest": manifest, "features": features, "labels": labels, "train_rows": train,
            "evaluation_rows": evaluate, "training_follow_up": follow_up,
            "population_evidence": population, "cohort_inputs": cohort_inputs,
            "preprocessor": preprocessor}
