"""Typed, local-only verification for evidence gates."""

from __future__ import annotations
import hashlib, json, math
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any
from pydantic import BaseModel, ConfigDict, Field, model_validator
from baseball_core.paths import contained_path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class EvidenceError(RuntimeError):
    pass


class Provenance(StrEnum):
    SYNTHETIC = "synthetic"
    REAL = "real"
    MIXED = "mixed"


class Verdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    INSUFFICIENT_EVIDENCE = "insufficient-evidence"


class ArtifactScope(StrEnum):
    REPOSITORY = "repository"
    PLATFORM = "platform"


class LineageRole(StrEnum):
    DATA = "data"
    NEUTRAL = "neutral"


class RequirementKind(StrEnum):
    METRIC = "metric"
    COUNT = "count"


class CountRole(StrEnum):
    OBSERVED = "observed"
    EVALUATED_ROWS = "evaluated_rows"


class Comparison(StrEnum):
    EQ = "eq"
    NE = "ne"
    GE = "ge"
    GT = "gt"
    LE = "le"
    LT = "lt"


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class MemberManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    json_pointer: str = Field(pattern=r"^/")
    path_field: str = Field(min_length=1)
    sha256_field: str = Field(min_length=1)
    scope: ArtifactScope
    path_prefix: str = ""


class ArtifactReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact_id: Identifier
    path: str = Field(min_length=1)
    sha256: Digest
    scope: ArtifactScope
    media_type: str = Field(min_length=1)
    provenance: Provenance
    lineage_role: LineageRole
    dataset_ids: list[Identifier] = Field(min_length=1)
    provenance_json_pointer: str | None = Field(default=None, pattern=r"^/")
    members: MemberManifest | None = None

    @model_validator(mode="after")
    def valid(self):
        if Path(self.path).is_absolute():
            raise ValueError("artifact path must be relative to its declared scope")
        if len(self.dataset_ids) != len(set(self.dataset_ids)):
            raise ValueError("artifact dataset ids must be unique")
        return self


class ExecutionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    command: str = Field(min_length=1)
    exit_code: int
    evidence_artifact_id: Identifier
    result_json_pointer: str = Field(pattern=r"^/")


class EvidenceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    requirement_id: Identifier
    kind: RequirementKind
    artifact_id: Identifier
    json_pointer: str = Field(pattern=r"^/")
    comparison: Comparison
    expected: int | float | str | bool
    count_role: CountRole | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.kind is RequirementKind.COUNT:
            if isinstance(self.expected, bool) or not isinstance(self.expected, int):
                raise ValueError("count requirements need an integer expectation")
            if self.count_role is None:
                raise ValueError("count requirements need an explicit count_role")
        elif self.count_role is not None:
            raise ValueError("metric requirements cannot declare count_role")
        return self


class EvidenceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Annotated[str, Field(pattern=r"^1\.1\.0$")]
    evidence_id: Identifier
    gate: Identifier
    provenance: Provenance
    dataset_ids: list[Identifier]
    model_ids: list[Identifier]
    execution: list[ExecutionRecord] = Field(min_length=1)
    artifacts: list[ArtifactReference] = Field(min_length=1)
    requirements: list[EvidenceRequirement] = Field(min_length=1)
    declared_verdict: Verdict | None = None

    @model_validator(mode="after")
    def valid(self):
        aids = [x.artifact_id for x in self.artifacts]
        rids = [x.requirement_id for x in self.requirements]
        if len(aids) != len(set(aids)):
            raise ValueError("artifact ids must be unique")
        if len(rids) != len(set(rids)):
            raise ValueError("requirement ids must be unique")
        refs = {x.artifact_id for x in self.requirements} | {
            x.evidence_artifact_id for x in self.execution
        }
        unknown = sorted(refs - set(aids))
        if unknown:
            raise ValueError(f"unknown evidence artifact ids: {', '.join(unknown)}")
        if len(self.dataset_ids) != len(set(self.dataset_ids)):
            raise ValueError("dataset ids must be unique")
        if len(self.model_ids) != len(set(self.model_ids)):
            raise ValueError("model ids must be unique")
        for artifact in self.artifacts:
            if not set(artifact.dataset_ids) <= set(self.dataset_ids):
                raise ValueError(
                    f"{artifact.artifact_id}: lineage dataset is absent from manifest"
                )
        return self


@dataclass(frozen=True)
class RequirementResult:
    requirement_id: str
    actual: Any
    expected: Any
    comparison: str
    passed: bool


@dataclass(frozen=True)
class EvidenceResult:
    gate: str
    evidence_id: str
    verdict: Verdict
    artifact_count: int
    requirement_results: tuple[RequirementResult, ...]
    issues: tuple[str, ...]

    def as_dict(self):
        return {
            "gate": self.gate,
            "evidence_id": self.evidence_id,
            "verdict": self.verdict.value,
            "artifact_count": self.artifact_count,
            "requirements": [x.__dict__ for x in self.requirement_results],
            "issues": list(self.issues),
        }


def load_manifest(path: Path) -> EvidenceManifest:
    try:
        return EvidenceManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvidenceError(f"invalid evidence manifest {path}: {exc}") from exc


def _pointer(doc: Any, pointer: str) -> Any:
    cur = doc
    for raw in pointer[1:].split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        try:
            cur = cur[int(part)] if isinstance(cur, list) else cur[part]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise EvidenceError(f"JSON pointer {pointer!r} does not resolve") from exc
    return cur


def _observed(value: Any, kind: RequirementKind) -> Any:
    if kind is RequirementKind.COUNT and isinstance(value, (list, dict)):
        return len(value)
    if kind is RequirementKind.COUNT and (
        isinstance(value, bool) or not isinstance(value, int) or value < 0
    ):
        raise EvidenceError(
            "count requirement resolved to a nonnegative non-integer value"
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise EvidenceError("requirement resolved to a non-finite number")
    if not isinstance(value, (int, float, str, bool)):
        raise EvidenceError("metric requirement did not resolve to a scalar")
    return value


def _compare(actual: Any, expected: Any, comparison: Comparison) -> bool:
    compatible = (type(actual) is type(expected)) or (
        not isinstance(actual, bool)
        and not isinstance(expected, bool)
        and isinstance(actual, (int, float))
        and isinstance(expected, (int, float))
    )
    if not compatible:
        raise EvidenceError(
            f"incompatible scalar types {type(actual).__name__} and {type(expected).__name__}"
        )
    return bool(
        {
            Comparison.EQ: lambda: actual == expected,
            Comparison.NE: lambda: actual != expected,
            Comparison.GE: lambda: actual >= expected,
            Comparison.GT: lambda: actual > expected,
            Comparison.LE: lambda: actual <= expected,
            Comparison.LT: lambda: actual < expected,
        }[comparison]()
    )


def _members(artifact, doc, roots, issues):
    if artifact.members is None:
        return 0
    members = _pointer(doc, artifact.members.json_pointer)
    if not isinstance(members, list) or not members:
        raise EvidenceError("member manifest must resolve to a nonempty list")
    ok = 0
    for i, member in enumerate(members):
        if not isinstance(member, dict):
            raise EvidenceError(f"member {i} is not an object")
        rel = member.get(artifact.members.path_field)
        digest = member.get(artifact.members.sha256_field)
        if not isinstance(rel, str) or not isinstance(digest, str):
            raise EvidenceError(f"member {i} lacks string path/hash fields")
        try:
            path = contained_path(
                roots[artifact.members.scope],
                str(Path(artifact.members.path_prefix) / rel),
            )
            if not path.is_file():
                raise FileNotFoundError(path)
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except (OSError, TypeError, ValueError):
            issues.append(f"{artifact.artifact_id} member {rel}: missing or unreadable")
            continue
        if actual != digest:
            issues.append(f"{artifact.artifact_id} member {rel}: hash mismatch")
            continue
        ok += 1
    if ok != len(members):
        raise EvidenceError(f"verified {ok} of {len(members)} member artifacts")
    return ok


def verify_manifest(
    manifest: EvidenceManifest,
    *,
    platform_root: Path,
    repository_root: Path = REPOSITORY_ROOT,
    require_real: bool = False,
) -> EvidenceResult:
    roots = {
        ArtifactScope.REPOSITORY: repository_root.resolve(strict=False),
        ArtifactScope.PLATFORM: platform_root.resolve(strict=False),
    }
    docs = {}
    issues = []
    hard = False
    member_count = 0
    for artifact in manifest.artifacts:
        try:
            path = contained_path(roots[artifact.scope], artifact.path)
            if not path.is_file():
                raise FileNotFoundError(path)
            encoded = path.read_bytes()
        except (OSError, TypeError, ValueError):
            issues.append(f"{artifact.artifact_id}: artifact is missing or unreadable")
            hard = True
            continue
        if hashlib.sha256(encoded).hexdigest() != artifact.sha256:
            issues.append(f"{artifact.artifact_id}: artifact hash mismatch")
            hard = True
            continue
        doc = None
        if artifact.media_type == "application/json":
            try:
                doc = json.loads(encoded)
                docs[artifact.artifact_id] = doc
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                issues.append(f"{artifact.artifact_id}: invalid JSON artifact: {exc}")
                hard = True
                continue
        try:
            if artifact.members and doc is None:
                raise EvidenceError("member manifest requires a JSON artifact")
            member_count += _members(artifact, doc, roots, issues)
            if artifact.provenance_json_pointer:
                actual = _pointer(doc, artifact.provenance_json_pointer)
                if actual != artifact.provenance.value:
                    raise EvidenceError(
                        f"embedded provenance {actual!r} contradicts lineage {artifact.provenance.value!r}"
                    )
        except EvidenceError as exc:
            issues.append(f"{artifact.artifact_id}: {exc}")
            hard = True
    insufficient = False
    if require_real:
        nonreal = [
            a.artifact_id
            for a in manifest.artifacts
            if a.lineage_role is LineageRole.DATA
            and a.provenance is not Provenance.REAL
        ]
        unproved = [
            a.artifact_id
            for a in manifest.artifacts
            if a.lineage_role is LineageRole.DATA and a.provenance_json_pointer is None
        ]
        if manifest.provenance is not Provenance.REAL or nonreal or unproved:
            insufficient = True
            details = []
            if manifest.provenance is not Provenance.REAL:
                details.append(f"manifest={manifest.provenance.value}")
            if nonreal:
                details.append("non-real=" + ", ".join(nonreal))
            if unproved:
                details.append("missing lineage proof=" + ", ".join(unproved))
            issues.append(
                "--require-real requires real evidence lineage; " + "; ".join(details)
            )
    for record in manifest.execution:
        doc = docs.get(record.evidence_artifact_id)
        if doc is None:
            issues.append(
                f"execution {record.command!r}: structured result artifact is unavailable or not JSON"
            )
            hard = True
            continue
        try:
            result = _pointer(doc, record.result_json_pointer)
            if (
                not isinstance(result, dict)
                or result.get("command") != record.command
                or result.get("exit_code") != record.exit_code
            ):
                raise EvidenceError(
                    "execution declaration does not match structured result"
                )
            if record.exit_code != 0:
                raise EvidenceError(f"execution exited with status {record.exit_code}")
            identities = result.get("tests")
            if (
                not isinstance(identities, list)
                or not identities
                or not all(isinstance(x, str) and x for x in identities)
            ):
                raise EvidenceError("execution result lacks test/source identities")
        except EvidenceError as exc:
            issues.append(f"execution {record.command!r}: {exc}")
            hard = True
    results = []
    for req in manifest.requirements:
        if req.artifact_id not in docs:
            continue
        try:
            actual = _observed(
                _pointer(docs[req.artifact_id], req.json_pointer), req.kind
            )
            if req.count_role is CountRole.EVALUATED_ROWS and actual <= 0:
                insufficient = True
                passed = False
                issues.append(
                    f"{req.requirement_id}: evaluated-row evidence must be positive"
                )
            else:
                passed = _compare(actual, req.expected, req.comparison)
        except EvidenceError as exc:
            issues.append(f"{req.requirement_id}: {exc}")
            hard = True
            continue
        results.append(
            RequirementResult(
                req.requirement_id, actual, req.expected, req.comparison.value, passed
            )
        )
        if not passed and not (
            req.count_role is CountRole.EVALUATED_ROWS and actual <= 0
        ):
            hard = True
            issues.append(
                f"{req.requirement_id}: recomputed value {actual!r} does not satisfy {req.comparison.value} {req.expected!r}"
            )
    all_pass = len(results) == len(manifest.requirements) and all(
        x.passed for x in results
    )
    verdict = (
        Verdict.FAIL
        if hard or (not all_pass and not insufficient)
        else Verdict.INSUFFICIENT_EVIDENCE
        if insufficient
        else Verdict.PASS
    )
    if manifest.declared_verdict is Verdict.PASS and (hard or not all_pass):
        issues.append("declared pass is contradicted by recomputed evidence")
        verdict = Verdict.FAIL
    return EvidenceResult(
        manifest.gate,
        manifest.evidence_id,
        verdict,
        len(manifest.artifacts) + member_count,
        tuple(results),
        tuple(issues),
    )


def check_gate(
    gate: str,
    *,
    platform_root: Path,
    require_real: bool = False,
    repository_root: Path = REPOSITORY_ROOT,
) -> EvidenceResult:
    if not gate or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in gate):
        raise EvidenceError("gate name must use lowercase letters, digits, and hyphens")
    manifest = load_manifest(
        contained_path(repository_root, Path("config/evidence_gates") / f"{gate}.json")
    )
    if manifest.gate != gate:
        raise EvidenceError(
            f"gate manifest names {manifest.gate!r}, expected requested gate {gate!r}"
        )
    return verify_manifest(
        manifest,
        platform_root=platform_root,
        repository_root=repository_root,
        require_real=require_real,
    )
