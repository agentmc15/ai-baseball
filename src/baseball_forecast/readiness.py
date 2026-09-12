"""T18 cohort readiness accounting, separate from frozen T17 policy."""

from __future__ import annotations

import json
import hashlib
from calendar import monthrange
from datetime import timezone
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from baseball_core.contracts import require_utc
from .evaluation import (CohortReadinessManifest, Preregistration, canonical_json,
                         preregistration_sha256)
from .datasets import DatasetContractManifest, PopulationEvidenceRow, load_dataset_contract
from .features import FoldPreprocessor, PointInTimeFeature
from .labels import CalendarOutcomeLabel
from .scores import TrainingFollowUp
from .splits import EvaluationRow, validate_fold_rows
from .annual_rollup import _organization_at, _typed_monthly_pending, _verified_identity

import pyarrow.parquet as pq


class AnnualCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset: Literal["mlb", "milb"]
    season: int = Field(ge=2010, le=2025)
    requested_months: tuple[int, ...] = tuple(range(1, 13))
    observed_months: tuple[int, ...]
    regular_season_rows: int = Field(ge=0)
    organization_count: int = Field(ge=0, le=30)
    source_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    complete_through: datetime | None
    state: Literal["observed", "structurally_unavailable", "unavailable"]
    reason: str | None = None

    @field_validator("complete_through")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else require_utc(value)

    @model_validator(mode="after")
    def coherent(self) -> "AnnualCoverage":
        if self.requested_months != tuple(range(1,13)):
            raise ValueError("annual coverage always requires all twelve calendar months")
        if self.state == "observed" and (self.observed_months != self.requested_months or self.regular_season_rows == 0):
            raise ValueError("observed annual coverage needs every requested month and nonempty regular-season rows")
        if self.state == "observed" and self.organization_count != 30:
            raise ValueError("universal annual coverage requires all 30 organizations")
        if self.state != "observed" and not self.reason:
            raise ValueError("unavailable coverage needs a reason")
        return self


class SpecReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spec_id: str
    owner_task: str
    state: Literal["ready", "incomplete", "unsupported", "deferred_other_task"]
    observed_row_count: int = Field(ge=0)
    requested_windows: tuple[str, ...]
    observed_windows: tuple[str, ...]
    gaps: tuple[str, ...]


class TrainingReadinessManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["1.0.0"] = "1.0.0"
    task_id: Literal["T18"] = "T18"
    preregistration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    frozen_t17_handoff_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    generated_at: datetime
    provenance: Literal["real"] = "real"
    specs: tuple[SpecReadiness, ...]
    annual_coverage: tuple[AnnualCoverage, ...]
    annual_manifest_sha256: dict[str, str] = Field(default_factory=dict)
    feature_manifest_sha256: dict[str, str] = Field(default_factory=dict)
    label_manifest_sha256: dict[str, str] = Field(default_factory=dict)
    contract_manifest_sha256: dict[str, str] = Field(default_factory=dict)
    compatible_payload_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("generated_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime: return require_utc(value)

    @model_validator(mode="after")
    def accounts_for_unique_specs(self) -> "TrainingReadinessManifest":
        ids = [row.spec_id for row in self.specs]
        if len(ids) != len(set(ids)): raise ValueError("readiness specs must be unique")
        for bindings in (self.annual_manifest_sha256, self.feature_manifest_sha256,
                         self.label_manifest_sha256, self.contract_manifest_sha256):
            if any(len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest)
                   for digest in bindings.values()):
                raise ValueError("readiness evidence bindings must be SHA-256 digests")
        return self


def assess_readiness(preregistration: Preregistration, coverage: tuple[AnnualCoverage, ...], *,
                     observed_row_counts: dict[str, int], generated_at: datetime,
                     t17_handoff_sha256: str, source_config_sha256: str) -> TrainingReadinessManifest:
    generated_at = require_utc(generated_at)
    coverage_by_key = {(row.dataset, row.season): row for row in coverage}
    results = []
    for spec in preregistration.specs:
        owners = {req.owner_task for req in spec.prerequisites}
        requested = tuple(f"{req.requested_start_season}-{req.requested_end_season}:{req.dataset}" for req in spec.prerequisites)
        if owners != {"T18"}:
            results.append(SpecReadiness(spec_id=spec.spec_id, owner_task=",".join(sorted(owners)),
                state="deferred_other_task", observed_row_count=0, requested_windows=requested,
                observed_windows=(), gaps=("owned by another task",))); continue
        need_milb = any("MiLB" in req.dataset or "entrant" in req.dataset for req in spec.prerequisites)
        required = [("mlb", season) for req in spec.prerequisites for season in range(req.requested_start_season, req.requested_end_season + 1)]
        if need_milb: required += [("milb", season) for req in spec.prerequisites for season in range(req.requested_start_season, req.requested_end_season + 1)]
        missing, observed = [], []
        for key in sorted(set(required)):
            row = coverage_by_key.get(key)
            if row is None: missing.append(f"{key[0]}:{key[1]}:not_acquired")
            elif row.state == "observed":
                target_end = spec.target_windows[0].target_end
                if key[1] == target_end.year and (row.complete_through is None or row.complete_through < target_end):
                    missing.append(f"{key[0]}:{key[1]}:immature_follow_up")
                else: observed.append(f"{key[0]}:{key[1]}")
            elif row.state == "structurally_unavailable" and key == ("milb", 2020): observed.append("milb:2020:structural_gap")
            else: missing.append(f"{key[0]}:{key[1]}:{row.reason}")
        count = observed_row_counts.get(spec.spec_id, 0)
        if generated_at < spec.target_windows[0].mature_at:
            missing.append("target_not_mature")
        if not missing and 0 < count < spec.minimum_support:
            missing.append(f"eligible_rows_below_minimum_support:{count}<{spec.minimum_support}")
        state = "ready" if not missing and count >= spec.minimum_support else "unsupported" if not missing and count == 0 else "incomplete"
        gaps = tuple(missing or (["complete history produced no eligible mature rows"] if count == 0 else []))
        results.append(SpecReadiness(spec_id=spec.spec_id, owner_task="T18", state=state,
            observed_row_count=count, requested_windows=requested, observed_windows=tuple(observed), gaps=gaps))
    return TrainingReadinessManifest(preregistration_sha256=preregistration_sha256(preregistration),
        frozen_t17_handoff_sha256=t17_handoff_sha256, source_config_sha256=source_config_sha256,
        generated_at=generated_at, specs=tuple(results), annual_coverage=coverage)


def compatible_readiness_payload(manifest: TrainingReadinessManifest, *, cohort_manifest_sha256: str,
                                 independently_verified: bool = False) -> bytes:
    """Emit only the frozen T17 ReadinessEvidence fields (extra fields never leak in)."""
    ready = tuple(row for row in manifest.specs if row.state == "ready")
    if not independently_verified:
        raise ValueError("compatible readiness evidence requires independent verification")
    if not ready:
        raise ValueError("compatible readiness evidence requires at least one genuinely ready spec")
    if any(not group for group in (manifest.annual_manifest_sha256,
                                   manifest.feature_manifest_sha256,
                                   manifest.label_manifest_sha256,
                                   manifest.contract_manifest_sha256)):
        raise ValueError("compatible readiness evidence requires replayable verified inputs")
    body = {"schema_version": "1.0.0", "preregistration_sha256": manifest.preregistration_sha256,
        "manifest_sha256": cohort_manifest_sha256, "verified": True,
        "ready_spec_ids": [row.spec_id for row in ready],
        "observed_row_counts": {row.spec_id: row.observed_row_count for row in ready}}
    return (json.dumps(body, sort_keys=True, separators=(",", ":")) + "\n").encode()


def build_verified_readiness(*, preregistration: Preregistration, annual_manifests: tuple[Path,...],
                             feature_manifests: tuple[Path,...], label_manifests: tuple[Path,...],
                             contract_manifests: tuple[Path,...] = (),
                             generated_at: datetime, t17_handoff_sha256: str,
                             source_config_sha256: str) -> TrainingReadinessManifest:
    """Derive readiness counts and coverage only from byte-verified materialized artifacts."""
    expected_preregistration_sha = preregistration_sha256(preregistration)
    def bindings(paths: tuple[Path, ...]) -> dict[str, str]:
        return {str(path.resolve()): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    def dataset_key(dataset_id: str, kind: str) -> str:
        marker = f"-{kind}-v"
        if marker not in dataset_id:
            raise ValueError(f"unversioned {kind} dataset identifier")
        return dataset_id.rsplit(marker, 1)[0]
    coverage=[]
    verified_source_manifest_hashes: set[str] = set()
    verified_identity_manifest_hashes: set[str] = set()
    for path in annual_manifests:
        payload=path.read_bytes(); row=json.loads(payload)
        raw_lane=row.get("lane")
        lane={"mlb":"mlb","milb":"milb","mlb_aggregates_events":"mlb",
              "milb_aggregates":"milb"}.get(raw_lane)
        season=int(row["season"])
        months = tuple(row.get("observed_months", ()))
        snapshot_ids = tuple(row.get("monthly_snapshot_ids", ()))
        snapshot_hashes = tuple(row.get("monthly_manifest_sha256s", ()))
        milb_replay = lane == "milb" and row.get("assembly_method") == "milb_full_season_replay_v1"
        if row.get("state") == "structurally_unavailable":
            if (lane != "milb" or season != 2020 or row.get("provenance") != "real"
                    or months or len(snapshot_ids) != 1 or len(snapshot_hashes) != 1
                    or row.get("reason") != "cancelled_affiliated_season"):
                raise ValueError("MiLB 2020 structural gap lacks its verified full-year source")
            source_manifest=next((parent/lane/"snapshots"/snapshot_ids[0]/"manifest.json"
                                  for parent in path.parents
                                  if (parent/lane/"snapshots"/snapshot_ids[0]/"manifest.json").exists()),None)
            if source_manifest is None or hashlib.sha256(source_manifest.read_bytes()).hexdigest()!=snapshot_hashes[0]:
                raise ValueError("MiLB 2020 structural source manifest differs")
            verified_source_manifest_hashes.add(snapshot_hashes[0])
            source=json.loads(source_manifest.read_text(encoding="utf-8"))
            no_play=source.get("no_play_periods",())
            if (source.get("provenance")!="real" or source.get("completeness_status")!="complete"
                    or not any(item.get("season")==2020 and item.get("state")=="structurally_unavailable"
                               and item.get("reason")=="cancelled_affiliated_season"
                               and item.get("evidence_date") and item.get("evidence_url") for item in no_play)):
                raise ValueError("MiLB 2020 structural source lacks full-year coverage")
            coverage_artifact=next((item for item in source.get("artifacts",())
                                    if str(item.get("path","")).endswith("coverage.json")),None)
            coverage_path=(next((parent/coverage_artifact["path"] for parent in source_manifest.parents
                                 if coverage_artifact and (parent/coverage_artifact["path"]).exists()),None)
                           if coverage_artifact else None)
            if (coverage_path is None
                    or hashlib.sha256(coverage_path.read_bytes()).hexdigest()!=coverage_artifact["sha256"]):
                raise ValueError("MiLB 2020 structural coverage artifact differs")
            structural_rows=[item for item in json.loads(coverage_path.read_text(encoding="utf-8"))
                             if item.get("organization_id") is not None]
            structural_orgs={str(item["organization_id"]) for item in structural_rows
                             if item.get("state")=="structurally_unavailable"
                             and item.get("reason")=="cancelled_affiliated_season"
                             and isinstance(item.get("no_play_evidence"),dict)}
            if (len(structural_orgs)!=30 or len(structural_rows)==0
                    or any(item.get("state")!="structurally_unavailable" for item in structural_rows)
                    or row.get("organization_count") != len(structural_orgs)):
                raise ValueError("MiLB 2020 structural proof does not cover the canonical organizations")
            coverage.append(AnnualCoverage(dataset="milb",season=2020,observed_months=(),
                regular_season_rows=0,organization_count=len(structural_orgs),source_snapshot_sha256=hashlib.sha256(payload).hexdigest(),
                complete_through=None,state="structurally_unavailable",reason="cancelled_affiliated_season"))
            continue
        if (row.get("state")!="observed" or row.get("provenance") != "real" or row.get("gaps")
                or months != tuple(range(1, 13)) or len(set(months)) != 12
                or len(snapshot_ids) != 12 or len(set(snapshot_ids)) != 12
                or len(snapshot_hashes) != 12 or any(len(value) != 64 for value in snapshot_hashes)):
            raise ValueError(f"annual rollup is not complete: {path}")
        identity_rows=row.get("identity_manifests",())
        if len(identity_rows)!=1 or lane is None:
            raise ValueError("annual rollup lacks its canonical season identity binding")
        platform_root=next((parent for parent in path.resolve().parents
                            if (parent/lane/"snapshots").exists()),None)
        if platform_root is None:
            raise ValueError("annual rollup platform root cannot be resolved")
        identity_path=Path(str(identity_rows[0].get("manifest_path", "")))
        affiliations, identity_binding=_verified_identity(platform_root,identity_path,season)
        if identity_binding != identity_rows[0]:
            raise ValueError("annual rollup canonical identity binding differs")
        verified_identity_manifest_hashes.add(identity_binding["sha256"])
        expected_pending=[]
        full_schedule_lineages={}
        if milb_replay:
            records=row.get("monthly_acquisition_records",())
            sources=row.get("monthly_source_manifests",())
            if (len(records)!=12 or len(sources)!=12
                    or [item.get("month") for item in records] != list(range(1,13))
                    or [item.get("month") for item in sources] != list(range(1,13))):
                raise ValueError("MiLB annual replay lacks 12 monthly record and source bindings")
            for record in records:
                record_path=platform_root/str(record.get("record_path", ""))
                if (not record_path.exists()
                        or hashlib.sha256(record_path.read_bytes()).hexdigest()!=record.get("record_sha256")):
                    raise ValueError("MiLB annual replay monthly acquisition record differs")
                acquired=json.loads(record_path.read_text(encoding="utf-8"))
                month=int(record["month"])
                if (acquired.get("snapshot_id")!=snapshot_ids[month-1]
                        or acquired.get("manifest_sha256")!=snapshot_hashes[month-1]
                        or acquired.get("outcome")!=record.get("outcome")
                        or acquired.get("source_complete") is not record.get("source_complete")
                        or acquired.get("lifecycle_pending_count",0)!=record.get("lifecycle_pending_count")):
                    raise ValueError("MiLB annual replay monthly acquisition semantics differ")
            full_binding=row.get("full_season_snapshot",{})
            full_path=platform_root/str(full_binding.get("manifest_path", ""))
            if (not full_path.exists()
                    or hashlib.sha256(full_path.read_bytes()).hexdigest()!=full_binding.get("manifest_sha256")):
                raise ValueError("MiLB annual replay authoritative snapshot differs")
            full=json.loads(full_path.read_text(encoding="utf-8"))
            if (full.get("completeness_status")!="complete" or full.get("lifecycle_pending_count",0)
                    or full.get("lifecycle_pending",[]) or full.get("incomplete_count",0)
                    or full.get("mismatch_count",0) or full.get("quarantine_count",0)
                    or full.get("artifacts",()) != row.get("artifacts",())):
                raise ValueError("MiLB annual replay authoritative snapshot is incomplete or differs")
            annual_record_path=platform_root/str(full_binding.get("acquisition_record_path", ""))
            if (not annual_record_path.exists()
                    or hashlib.sha256(annual_record_path.read_bytes()).hexdigest()
                    != full_binding.get("acquisition_record_sha256")):
                raise ValueError("MiLB annual replay full-season acquisition record differs")
            annual_record=json.loads(annual_record_path.read_text(encoding="utf-8"))
            if (annual_record.get("outcome")!="acquired" or annual_record.get("source_complete") is not True
                    or annual_record.get("snapshot_id")!=full_binding.get("snapshot_id")
                    or annual_record.get("manifest_sha256")!=full_binding.get("manifest_sha256")
                    or "--offline" not in annual_record.get("command",())):
                raise ValueError("MiLB annual replay full-season acquisition semantics differ")
            expected_windows={(f"{season}-{month:02d}-01",
                               f"{season}-{month:02d}-{monthrange(season,month)[1]:02d}")
                              for month in range(1,13)}
            full_windows={(item.get("start_date"),item.get("end_date"))
                          for item in full.get("schedule_windows",())}
            if not expected_windows <= full_windows:
                raise ValueError("MiLB annual replay authoritative snapshot lacks 12 source windows")
            full_schedule_lineages={item.get("metadata_path"):item for item in full.get("source_lineages",())
                                   if item.get("kind")=="schedule"}
            repository=Path(__file__).resolve().parents[2]
            mapping=row.get("identity_mapping",{})
            mapping_path=Path(str(mapping.get("path", "")))
            mapping_path=mapping_path if mapping_path.is_absolute() else repository/mapping_path
            if (not mapping_path.exists()
                    or hashlib.sha256(mapping_path.read_bytes()).hexdigest()!=mapping.get("sha256")):
                raise ValueError("MiLB annual replay identity mapping differs")
            for binding in row.get("producing_code",()):
                code_path=Path(str(binding.get("path", "")))
                code_path=code_path if code_path.is_absolute() else repository/code_path
                if (not code_path.exists()
                        or hashlib.sha256(code_path.read_bytes()).hexdigest()!=binding.get("sha256")):
                    raise ValueError("MiLB annual replay producing code differs")
            verified_source_manifest_hashes.add(full_binding["manifest_sha256"])
        retrievals=[]
        for month,(snapshot_id,snapshot_digest) in enumerate(zip(snapshot_ids,snapshot_hashes,strict=True),start=1):
            source_manifest=next((parent/lane/"snapshots"/snapshot_id/"manifest.json" for parent in path.parents
                                  if lane and (parent/lane/"snapshots"/snapshot_id/"manifest.json").exists()),None)
            if source_manifest is None or hashlib.sha256(source_manifest.read_bytes()).hexdigest()!=snapshot_digest:
                raise ValueError("annual rollup monthly source manifest differs")
            verified_source_manifest_hashes.add(snapshot_digest)
            source=json.loads(source_manifest.read_text(encoding="utf-8"))
            pending=_typed_monthly_pending(platform_root,source) if milb_replay else []
            if milb_replay:
                binding=row["monthly_source_manifests"][month-1]
                if (binding.get("manifest_path") != str(source_manifest.relative_to(platform_root))
                        or binding.get("manifest_sha256") != snapshot_digest
                        or binding.get("lifecycle_pending") != pending
                        or source.get("quarantine_count",0)):
                    raise ValueError("MiLB annual replay monthly source binding differs")
                expected_pending.extend((month,item) for item in pending)
                for lineage in source.get("source_lineages",()):
                    if lineage.get("kind")=="schedule" and full_schedule_lineages.get(lineage.get("metadata_path"))!=lineage:
                        raise ValueError("MiLB annual replay omits a monthly schedule lineage")
            expected_start=f"{season}-{month:02d}-01"
            expected_end=f"{season}-{month:02d}-{monthrange(season,month)[1]:02d}"
            windows=source.get("schedule_windows",())
            if (source.get("provenance")!="real" or source.get("source_vintage")!="retrospective_archived_retrieval"
                    or source.get("incomplete_count",source.get("incomplete_game_count",0))
                    or source.get("mismatch_count",0)
                    or not any(item.get("start_date")==expected_start and item.get("end_date")==expected_end
                               for item in windows)):
                raise ValueError("annual rollup monthly source lacks retrospective coverage proof")
            month_retrievals=[datetime.fromisoformat(str(item["retrieved_at"]).replace("Z","+00:00"))
                              for item in source.get("source_lineages",()) if item.get("retrieved_at")]
            month_complete=datetime(season,month,monthrange(season,month)[1],23,59,59,tzinfo=timezone.utc)
            if not month_retrievals or max(month_retrievals) <= month_complete:
                raise ValueError("annual rollup monthly source predates completion of its coverage window")
            retrievals.extend(month_retrievals)
        if not retrievals:
            raise ValueError("annual rollup monthly sources lack retrieval provenance")
        verified_at=max(retrievals)
        if verified_at <= datetime(season,12,31,23,59,59,tzinfo=timezone.utc):
            raise ValueError("annual final totals lack post-season verification evidence")
        artifacts = row.get("artifacts", [])
        if not artifacts:
            raise ValueError("annual rollup has no materialized artifacts")
        table_counts = {}; regular_game_ids=set(); regular_game_dates={}; team_game_rows=[]
        for artifact in artifacts:
            target=next((parent/artifact["path"] for parent in (path.parent,*path.parents)
                         if (parent/artifact["path"]).exists()),None)
            if target is None or hashlib.sha256(target.read_bytes()).hexdigest()!=artifact["sha256"]:
                raise ValueError(f"annual rollup artifact differs: {artifact['path']}")
            actual_rows = (pq.read_table(target).num_rows if target.suffix == ".parquet"
                           else len(json.loads(target.read_text(encoding="utf-8"))))
            if actual_rows != artifact.get("row_count"):
                raise ValueError(f"annual rollup artifact row count differs: {artifact['path']}")
            table=artifact.get("table"); table_counts[table]=actual_rows
            if target.suffix == ".parquet" and table == "game":
                game_rows=pq.read_table(target).to_pylist()
                if any(item.get("is_partial") or not (item.get("is_complete",True)
                       or (milb_replay and item.get("is_no_play"))) for item in game_rows):
                    raise ValueError("annual rollup contains nonterminal game rows")
                regular_game_ids={str(item["game_id"]) for item in game_rows
                                  if item.get("game_type","R")=="R" and item.get("is_complete",True)}
                regular_game_dates={str(item["game_id"]):datetime.fromisoformat(str(item["official_date"])[:10]).date()
                                    for item in game_rows if item.get("game_type","R")=="R"
                                    and item.get("is_complete",True)}
            elif target.suffix == ".parquet" and table == "team_game":
                team_game_rows=pq.read_table(target).to_pylist()
        required = {"game", "player_game_batting", "player_game_pitching"}
        if (lane not in {"mlb", "milb"} or not required <= set(table_counts)
                or any(table_counts[name] <= 0 for name in required)):
            raise ValueError("annual rollup lacks required canonical player-game artifacts")
        actual_orgs={_organization_at(affiliations,item["team_id"],regular_game_dates[str(item["game_id"])])
                     for item in team_game_rows if str(item["game_id"]) in regular_game_ids}
        if (len(regular_game_ids)!=row.get("regular_season_game_count")
                or len(actual_orgs)!=row.get("organization_count")):
            raise ValueError("annual rollup coverage counts do not match canonical artifacts")
        if milb_replay:
            resolutions=row.get("pending_resolution",())
            expected={(month,item["game_pk"],item["reason"],item["expected_successor_at"],
                       json.dumps(item["source_refs"],sort_keys=True,separators=(",",":")))
                      for month,item in expected_pending}
            actual={(item.get("month"),item.get("game_pk"),item.get("reason"),item.get("expected_successor_at"),
                     json.dumps(item.get("source_refs"),sort_keys=True,separators=(",",":")))
                    for item in resolutions}
            game_by_source={str(item.get("source_game_id")):str(item["game_id"]) for item in game_rows}
            if (len(resolutions)!=len(expected) or actual!=expected
                    or any(item.get("resolution",{}).get("state")!="annual_final"
                           or item.get("resolution",{}).get("game_id") != game_by_source.get(str(item.get("game_pk")))
                           for item in resolutions)):
                raise ValueError("MiLB annual replay does not resolve every monthly lifecycle pending game")
        coverage.append(AnnualCoverage(dataset=lane,season=season,observed_months=tuple(range(1,13)),
            regular_season_rows=int(row["regular_season_game_count"]),organization_count=int(row["organization_count"]),
            source_snapshot_sha256=hashlib.sha256(payload).hexdigest(),
            complete_through=datetime(season,12,31,23,59,59,tzinfo=timezone.utc),state="observed"))
    feature_by_id={}
    for path in feature_manifests:
        manifest=json.loads(path.read_text()); data=next((parent/manifest["data_path"] for parent in path.parents
            if (parent/manifest["data_path"]).exists()),None)
        if (manifest.get("kind")!="features" or manifest.get("contains_observed_targets") is not False
                or manifest.get("preregistration_sha256") != expected_preregistration_sha
                or data is None or hashlib.sha256(data.read_bytes()).hexdigest()!=manifest["data_sha256"]):
            raise ValueError("invalid materialized feature manifest")
        rows = [PointInTimeFeature.model_validate(item) for item in json.loads(data.read_text())]
        if manifest.get("row_count") != len(rows): raise ValueError("feature manifest row count differs")
        feature_by_id[dataset_key(manifest["dataset_id"], "features")]=manifest
    labels_by_key={}
    for path in label_manifests:
        manifest=json.loads(path.read_text()); data=next((parent/manifest["data_path"] for parent in path.parents
            if (parent/manifest["data_path"]).exists()),None)
        key=dataset_key(manifest.get("dataset_id", ""), "labels")
        if (manifest.get("kind")!="labels" or manifest.get("contains_observed_targets") is not True
                or manifest.get("preregistration_sha256") != expected_preregistration_sha
                or data is None or hashlib.sha256(data.read_bytes()).hexdigest()!=manifest["data_sha256"]
                or key not in feature_by_id):
            raise ValueError("invalid or unpaired materialized label manifest")
        labels=[CalendarOutcomeLabel.model_validate(item) for item in json.loads(data.read_text())]
        features=[PointInTimeFeature.model_validate(item) for item in json.loads(next((parent/feature_by_id[key]["data_path"] for parent in path.parents if (parent/feature_by_id[key]["data_path"]).exists())).read_text())]
        label_ids=[row.row_id for row in labels]; feature_ids=[row.row_id for row in features]
        if len(label_ids)!=len(set(label_ids)) or label_ids!=feature_ids: raise ValueError("feature/label populations differ")
        labels_by_key[key]=labels
    counts={}
    for path in contract_manifests:
        contract = DatasetContractManifest.model_validate_json(path.read_text(encoding="utf-8"))
        if contract.preregistration_sha256 != expected_preregistration_sha:
            raise ValueError("dataset contract has the wrong preregistration hash")
        contract_root = next((parent for parent in path.resolve().parents
                              if (parent / contract.train_rows_path).exists()
                              and (parent / contract.feature_manifest_path).exists()), None)
        if contract_root is None:
            raise ValueError("dataset contract root cannot be resolved")
        loaded = load_dataset_contract(contract_root, path.resolve().relative_to(contract_root),
                                       preregistration=preregistration)
        if not set(contract.source_manifests.values()) <= verified_source_manifest_hashes:
            raise ValueError("dataset contract sources are not bound to verified annual coverage")
        if not set(contract.identity_manifests.values()) <= verified_identity_manifest_hashes:
            raise ValueError("dataset contract identities are not bound to verified annual coverage")
        feature_path = (contract_root / contract.feature_manifest_path).resolve()
        label_path = (contract_root / contract.label_manifest_path).resolve()
        if (str(feature_path) not in bindings(feature_manifests)
                or str(label_path) not in bindings(label_manifests)):
            raise ValueError("dataset contract is not paired with the supplied feature and label manifests")
        spec=next(row for row in preregistration.specs if row.spec_id==contract.spec_id)
        fold=next(row for row in spec.folds if row.fold_id==contract.fold_id)
        if fold.final_holdout:
            observed={row.row_id for row in loaded["labels"] if row.outcome_state!="unknown"}
            counts[contract.spec_id]=sum(row.row_id in observed for row in loaded["evaluation_rows"])
    result = assess_readiness(preregistration,tuple(coverage),observed_row_counts=counts,generated_at=generated_at,
        t17_handoff_sha256=t17_handoff_sha256,source_config_sha256=source_config_sha256)
    return result.model_copy(update={
        "annual_manifest_sha256": bindings(annual_manifests),
        "feature_manifest_sha256": bindings(feature_manifests),
        "label_manifest_sha256": bindings(label_manifests),
        "contract_manifest_sha256": bindings(contract_manifests),
    })


def write_readiness_artifacts(root: Path, *, manifest: TrainingReadinessManifest,
                              feature_manifests: tuple[Path,...], label_manifests: tuple[Path,...],
                              contract_manifests: tuple[Path,...] = (),
                              independently_verified: bool) -> dict[str,str]:
    """Freeze rich, cohort-compatible, and exact T17 evidence payloads separately."""
    del independently_verified  # Publication is established by replay below, never by a caller assertion.
    binding_groups = (manifest.annual_manifest_sha256, manifest.feature_manifest_sha256,
                      manifest.label_manifest_sha256, manifest.contract_manifest_sha256)
    if any(not group for group in binding_groups):
        raise ValueError("readiness publication requires replayable verified input bindings")
    for group in binding_groups:
        for value, digest in group.items():
            path = Path(value)
            if not path.is_absolute() or not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("readiness publication input binding differs")
    supplied = ({str(path.resolve()) for path in feature_manifests},
                {str(path.resolve()) for path in label_manifests},
                {str(path.resolve()) for path in contract_manifests})
    bound = (set(manifest.feature_manifest_sha256), set(manifest.label_manifest_sha256),
             set(manifest.contract_manifest_sha256))
    if supplied != bound:
        raise ValueError("readiness publication inputs differ from the verified bindings")
    preregistration_path = Path(__file__).resolve().parents[2] / "config/evaluation/forecast_preregistration.v1.json"
    preregistration = Preregistration.model_validate_json(preregistration_path.read_text(encoding="utf-8"))
    if preregistration_sha256(preregistration) != manifest.preregistration_sha256:
        raise ValueError("readiness publication preregistration differs")
    rebuilt = build_verified_readiness(preregistration=preregistration,
        annual_manifests=tuple(Path(path) for path in manifest.annual_manifest_sha256),
        feature_manifests=feature_manifests, label_manifests=label_manifests,
        contract_manifests=contract_manifests, generated_at=manifest.generated_at,
        t17_handoff_sha256=manifest.frozen_t17_handoff_sha256,
        source_config_sha256=manifest.source_config_sha256)
    if rebuilt != manifest.model_copy(update={"compatible_payload_sha256": None}):
        raise ValueError("readiness manifest differs from verified semantic replay")
    root=root.resolve(); ready={row.spec_id:row for row in rebuilt.specs if row.state=="ready"}
    if not ready: raise ValueError("readiness publication requires a genuinely ready cohort")
    contracts={}
    for path in contract_manifests:
        row=DatasetContractManifest.model_validate_json(path.read_text(encoding="utf-8"))
        contracts[(row.spec_id,row.fold_id)]=row
    train_hashes={}; evaluation_hashes={}; followup_hashes={}
    for spec_id in ready:
        candidates=[row for (sid,_),row in contracts.items() if sid==spec_id]
        development=next((row for row in candidates if row.fold_id.endswith("-development")),None)
        final=next((row for row in candidates if row.fold_id.endswith("-final")),None)
        if development is None or final is None:
            raise ValueError(f"ready spec lacks development/final dataset contracts: {spec_id}")
        # The final model fit consumes its own validated training partition and holdout.
        train_hashes[spec_id]=final.train_rows_sha256
        evaluation_hashes[spec_id]=final.evaluation_rows_sha256
        followup_hashes[spec_id]=final.training_follow_up_sha256
    source_digest=hashlib.sha256("\n".join(sorted(row.source_snapshot_sha256 for row in rebuilt.annual_coverage)).encode()).hexdigest()
    cohort=CohortReadinessManifest(schema_version="1.0.0",preregistration_sha256=rebuilt.preregistration_sha256,
        observed_row_counts={key:row.observed_row_count for key,row in ready.items()},training_rows_sha256=train_hashes,
        evaluation_rows_sha256=evaluation_hashes,training_follow_up_sha256=followup_hashes,
        source_snapshot_sha256={key:source_digest for key in ready})
    directory=root/"training/readiness"; directory.mkdir(parents=True,exist_ok=True)
    cohort_bytes=canonical_json(cohort); cohort_path=directory/"cohort_manifest.v1.json"
    if cohort_path.exists() and cohort_path.read_bytes()!=cohort_bytes: raise FileExistsError("cohort readiness manifest differs")
    cohort_path.write_bytes(cohort_bytes); cohort_sha=hashlib.sha256(cohort_bytes).hexdigest()
    compatible=compatible_readiness_payload(rebuilt,cohort_manifest_sha256=cohort_sha,independently_verified=True)
    compatible_path=directory/"readiness_evidence.v1.json"
    if compatible_path.exists() and compatible_path.read_bytes()!=compatible: raise FileExistsError("readiness evidence differs")
    compatible_path.write_bytes(compatible)
    rich=rebuilt.model_copy(update={"compatible_payload_sha256":hashlib.sha256(compatible).hexdigest()})
    rich_bytes=canonical_json(rich); rich_path=directory/"training_readiness_manifest.v1.json"
    if rich_path.exists() and rich_path.read_bytes()!=rich_bytes: raise FileExistsError("rich readiness manifest differs")
    rich_path.write_bytes(rich_bytes)
    return {"rich_path":str(rich_path),"rich_sha256":hashlib.sha256(rich_bytes).hexdigest(),
        "cohort_path":str(cohort_path),"cohort_sha256":cohort_sha,"compatible_path":str(compatible_path),
        "compatible_sha256":hashlib.sha256(compatible).hexdigest()}
