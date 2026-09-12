"""Policy-gated, immutable imports for independently supplied baseball files."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from .paths import contained_path
from .source_registry import load_registry
from .storage import ImmutableRawStore, WriterLock


class LicensedImportError(ValueError):
    """A licensed file lacks provenance, shape, or source admission."""


AS_ISSUED_ARTIFACT = "projection_snapshot"
RETROSPECTIVE_ARTIFACTS = frozenset({"historical_reconstruction", "crosswalk", "historical_summary", "provider_metrics"})
ALL_ARTIFACTS = RETROSPECTIVE_ARTIFACTS | {AS_ISSUED_ARTIFACT}
MANIFEST_FIELDS = frozenset({
    "provider", "source_id", "source_product", "provider_version", "artifact_type",
    "snapshot_at", "issue_at", "issue_time_proof", "permitted_use", "payload_sha256",
    "metric_namespace", "provider_definition", "row_grain", "primary_key",
    "required_columns", "reconstruction_flags",
})

# Source admission is not blanket product admission. FanGraphs currently covers only
# the two established endpoints, not projections or scouting products.
PRODUCT_ARTIFACTS: Mapping[str, Mapping[str, frozenset[str]]] = {
    "retrosheet": {"annual_events": frozenset({"historical_reconstruction"})},
    "chadwick_register": {"pinned_git_revision": frozenset({"crosswalk"})},
    "sabr_lahman": {"official_csv_release": frozenset({"historical_summary"})},
    "fangraphs": {
        "major_league_leaders": frozenset({"provider_metrics"}),
        "guts_constants": frozenset({"provider_metrics"}),
    },
}


def _utc(value: object, field: str, *, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise LicensedImportError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LicensedImportError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise LicensedImportError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _nonempty(value: Mapping[str, Any], field: str) -> str:
    item = value.get(field)
    if not isinstance(item, str) or not item.strip():
        raise LicensedImportError(f"{field} must be a nonempty string")
    return item.strip()


def _digest(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise LicensedImportError(f"{field} must be a SHA-256 hex digest")
    digest = value.lower()
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise LicensedImportError(f"{field} must be a SHA-256 hex digest")
    return digest


@dataclass(frozen=True)
class IssueTimeProof:
    proof_type: str
    evidence_sha256: str
    source_observed_at: str
    verified_at: str

    @classmethod
    def from_mapping(cls, value: object) -> "IssueTimeProof | None":
        if value is None:
            return None
        if not isinstance(value, Mapping):
            raise LicensedImportError("issue_time_proof must be an object")
        unknown = sorted(set(value) - {"proof_type", "evidence_sha256", "source_observed_at", "verified_at"})
        if unknown:
            raise LicensedImportError(f"issue_time_proof has unknown fields: {', '.join(unknown)}")
        proof_type = _nonempty(value, "proof_type")
        if proof_type not in {"archived_provider_release", "signed_provider_manifest"}:
            raise LicensedImportError("issue_time_proof uses an unsupported proof_type")
        return cls(proof_type, _digest(value.get("evidence_sha256"), "issue_time_proof.evidence_sha256"),
                   _utc(value.get("source_observed_at"), "issue_time_proof.source_observed_at") or "",
                   _utc(value.get("verified_at"), "issue_time_proof.verified_at") or "")


@dataclass(frozen=True)
class LicensedFileManifest:
    provider: str
    source_id: str
    source_product: str
    provider_version: str
    artifact_type: str
    snapshot_at: str
    issue_at: str | None
    issue_time_proof: IssueTimeProof | None
    permitted_use: str
    payload_sha256: str
    metric_namespace: str
    provider_definition: str
    row_grain: str
    primary_key: tuple[str, ...]
    required_columns: tuple[str, ...]
    reconstruction_flags: tuple[str, ...]

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "LicensedFileManifest":
        artifact_type = value.get("artifact_type")
        if artifact_type not in ALL_ARTIFACTS:
            raise LicensedImportError(f"unsupported artifact_type {artifact_type!r}")
        keys = value.get("primary_key")
        if not isinstance(keys, list) or not keys or any(not isinstance(key, str) or not key.strip() for key in keys):
            raise LicensedImportError("primary_key must declare one or more row columns")
        if len(set(keys)) != len(keys):
            raise LicensedImportError("primary_key columns must be unique")
        required_columns = value.get("required_columns")
        if not isinstance(required_columns, list) or not required_columns or any(
            not isinstance(column, str) or not column.strip() for column in required_columns
        ):
            raise LicensedImportError("required_columns must declare the non-null observation schema")
        if len(set(required_columns)) != len(required_columns) or not set(keys) <= set(required_columns):
            raise LicensedImportError("required_columns must be unique and include the primary_key")
        flags = value.get("reconstruction_flags", [])
        if not isinstance(flags, list) or any(not isinstance(flag, str) or not flag for flag in flags):
            raise LicensedImportError("reconstruction_flags must be a list of nonempty strings")
        if artifact_type == "historical_reconstruction" and not flags:
            raise LicensedImportError("historical reconstruction must preserve reconstruction_flags")
        snapshot_at = _utc(value.get("snapshot_at"), "snapshot_at") or ""
        issue_at = _utc(value.get("issue_at"), "issue_at", required=False)
        proof = IssueTimeProof.from_mapping(value.get("issue_time_proof"))
        if proof is not None and issue_at is None:
            raise LicensedImportError("issue_time_proof requires a declared issue_at")
        instant = lambda text: datetime.fromisoformat(text.replace("Z", "+00:00"))
        if issue_at is not None and instant(issue_at) > instant(snapshot_at):
            raise LicensedImportError("issue_at cannot follow snapshot_at")
        if proof is not None:
            if issue_at != proof.source_observed_at:
                raise LicensedImportError("declared issue_at does not match the independently observed source time")
            if instant(proof.source_observed_at) > instant(proof.verified_at) or instant(proof.verified_at) > instant(snapshot_at):
                raise LicensedImportError("issue-time proof clocks are not chronological")
        if artifact_type == AS_ISSUED_ARTIFACT and (issue_at is None or proof is None):
            raise LicensedImportError("projection snapshot lacks verified issue-time proof")
        return cls(
            provider=_nonempty(value, "provider"), source_id=_nonempty(value, "source_id"),
            source_product=_nonempty(value, "source_product"), provider_version=_nonempty(value, "provider_version"),
            artifact_type=str(artifact_type), snapshot_at=snapshot_at, issue_at=issue_at,
            issue_time_proof=proof, permitted_use=_nonempty(value, "permitted_use"),
            payload_sha256=_digest(value.get("payload_sha256"), "payload_sha256"),
            metric_namespace=_nonempty(value, "metric_namespace"), provider_definition=_nonempty(value, "provider_definition"),
            row_grain=_nonempty(value, "row_grain"), primary_key=tuple(keys),
            required_columns=tuple(required_columns),
            reconstruction_flags=tuple(sorted(set(flags))),
        )


def load_manifest(path: Path) -> LicensedFileManifest:
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LicensedImportError(f"licensed import manifest contains duplicate key {key!r}")
            result[key] = value
        return result
    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except (OSError, json.JSONDecodeError) as exc:
        raise LicensedImportError(f"cannot read import manifest {path}: {exc}") from exc
    if not isinstance(value, Mapping):
        raise LicensedImportError("licensed import manifest must be an object")
    unknown = sorted(set(value) - MANIFEST_FIELDS)
    if unknown:
        raise LicensedImportError(f"licensed import manifest has unknown fields: {', '.join(unknown)}")
    return LicensedFileManifest.from_mapping(value)


def _admitted_source(registry_path: Path, manifest: LicensedFileManifest) -> Mapping[str, Any]:
    registry = load_registry(registry_path)
    matches = [source for source in registry.get("sources", []) if source.get("id") == manifest.source_id]
    if len(matches) != 1:
        raise LicensedImportError(f"unknown source_id {manifest.source_id!r}")
    source = matches[0]
    decision = source.get("decision", {})
    if decision.get("status") not in {"admitted_baseline", "optional_allowed_import"} or not decision.get("enabled"):
        raise LicensedImportError(f"source {manifest.source_id} is prohibited or disabled by source admission")
    allowed = PRODUCT_ARTIFACTS.get(manifest.source_id, {}).get(manifest.source_product, frozenset())
    endpoint_ids = {endpoint.get("id") for endpoint in source.get("endpoints", [])}
    if manifest.source_product not in endpoint_ids or manifest.artifact_type not in allowed:
        raise LicensedImportError(f"product {manifest.source_id}/{manifest.source_product} is not admitted for {manifest.artifact_type}")
    if manifest.artifact_type == AS_ISSUED_ARTIFACT and not source.get("publication_time", {}).get("issue_time_proof"):
        raise LicensedImportError(f"source {manifest.source_id} has no admitted issue-time proof")
    if manifest.artifact_type == AS_ISSUED_ARTIFACT:
        raise LicensedImportError("projection imports require an unavailable semantic issue-time verifier")
    return source


def _validate_csv_rows(payload: bytes, manifest: LicensedFileManifest) -> int:
    try:
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")), strict=True)
        if not reader.fieldnames or any(not field for field in reader.fieldnames):
            raise LicensedImportError("licensed CSV requires a header")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise LicensedImportError("licensed CSV header contains duplicate columns")
        missing = sorted(set(manifest.required_columns) - set(reader.fieldnames))
        if missing:
            raise LicensedImportError(f"primary_key columns absent from payload: {', '.join(missing)}")
        seen: set[tuple[str, ...]] = set()
        count = 0
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise LicensedImportError(f"CSV row {row_number} has more values than its header")
            empty_required = [column for column in manifest.required_columns if not (row.get(column) or "").strip()]
            if empty_required:
                raise LicensedImportError(f"CSV row {row_number} has empty required columns: {', '.join(empty_required)}")
            key = tuple((row.get(column) or "").strip() for column in manifest.primary_key)
            if any(not part for part in key):
                raise LicensedImportError(f"CSV row {row_number} has an empty primary-key value")
            if key in seen:
                raise LicensedImportError(f"duplicate row identifier at CSV row {row_number}: {key!r}")
            seen.add(key)
            count += 1
    except UnicodeDecodeError as exc:
        raise LicensedImportError("licensed tabular payload must be UTF-8 CSV") from exc
    except csv.Error as exc:
        raise LicensedImportError(f"invalid licensed CSV: {exc}") from exc
    if count == 0:
        raise LicensedImportError("licensed CSV contains no data rows")
    return count


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    encoded = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def import_licensed_file(*, root: Path, source_registry: Path, input_path: Path,
                         manifest_path: Path, validator: Callable[[bytes], Any] | None = None,
                         issue_proof_path: Path | None = None) -> dict[str, Any]:
    """Validate first, then atomically publish an immutable accepted-import envelope."""
    root = root.resolve(strict=False)
    manifest = load_manifest(manifest_path)
    if manifest.artifact_type == AS_ISSUED_ARTIFACT:
        # Hash integrity cannot establish what a proof document semantically says.
        # No currently admitted product has a verifier for that claim.
        raise LicensedImportError("projection imports require an unavailable semantic issue-time verifier")
    source = _admitted_source(source_registry, manifest)
    try:
        payload = input_path.read_bytes()
    except OSError as exc:
        raise LicensedImportError(f"cannot read licensed input {input_path}: {exc}") from exc
    actual_digest = hashlib.sha256(payload).hexdigest()
    if actual_digest != manifest.payload_sha256:
        raise LicensedImportError("licensed input hash does not match manifest")
    if manifest.issue_time_proof is not None:
        if issue_proof_path is None:
            raise LicensedImportError("verified issue-time proof requires its evidence file")
        try:
            proof_digest = hashlib.sha256(issue_proof_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise LicensedImportError(f"cannot read issue-time proof: {exc}") from exc
        if proof_digest != manifest.issue_time_proof.evidence_sha256:
            raise LicensedImportError("issue-time proof hash does not match its evidence file")
    if validator is not None:
        validation_result = validator(payload)
        row_count: int | None = None
    else:
        validation_result = None
        row_count = _validate_csv_rows(payload, manifest)

    identity = {"provider": source["name"], "source_id": manifest.source_id,
                "provider_definition": manifest.provider_definition}
    manifest_value = asdict(manifest)
    import_id = hashlib.sha256(json.dumps({**manifest_value, "payload": actual_digest}, sort_keys=True).encode()).hexdigest()[:20]
    destination = contained_path(root, Path("imports/accepted") / manifest.source_id / import_id)
    registry_path = contained_path(root, "imports/metric_namespaces.json")
    with WriterLock(root, "licensed_imports"):
        try:
            namespaces = json.loads(registry_path.read_text(encoding="utf-8")) if registry_path.exists() else {}
        except (OSError, json.JSONDecodeError) as exc:
            raise LicensedImportError(f"cannot read metric namespace registry: {exc}") from exc
        if not isinstance(namespaces, dict):
            raise LicensedImportError("metric namespace registry must be an object")
        owner = namespaces.get(manifest.metric_namespace)
        if owner is not None and owner != identity:
            raise LicensedImportError(f"metric namespace collision: {manifest.metric_namespace}")
        raw = ImmutableRawStore(root).put(
            source_id=manifest.source_id, payload=payload,
            retrieved_at=datetime.fromisoformat(manifest.snapshot_at.replace("Z", "+00:00")),
            source_revision=manifest.provider_version,
            request_url=f"licensed-file://{manifest.source_id}/{manifest.source_product}",
            content_type="text/csv" if validator is None else "application/octet-stream",
        )
        declared_permitted_use = manifest_value.pop("permitted_use")
        rights = source.get("rights", {})
        record = {**manifest_value, "declared_provider": manifest.provider,
                  "provider": source["name"], "declared_permitted_use": declared_permitted_use,
                  "effective_permitted_use": rights.get("permissible_usage"),
                  "effective_redistribution": rights.get("redistribution"),
                  "required_attribution": rights.get("attribution"),
                  "import_id": import_id, "payload_path": raw.payload_path,
                  "raw_metadata_path": raw.metadata_path, "row_count": row_count,
                  "as_issued_eligible": manifest.artifact_type == AS_ISSUED_ARTIFACT,
                  "availability_provenance": "exact_source_time" if manifest.artifact_type == AS_ISSUED_ARTIFACT else "retrospective",
                  "canonical_replacement": False}
        encoded = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
        # Reserve the namespace first. A crash after this atomic write leaves a
        # retryable reservation for the same canonical owner, never an unreserved
        # accepted envelope that a different provider can race to claim.
        if owner is None:
            namespaces[manifest.metric_namespace] = identity
            _atomic_json(registry_path, namespaces)
        if destination.exists():
            existing = destination / "manifest.json"
            if not existing.exists() or existing.read_bytes() != encoded:
                raise LicensedImportError("immutable licensed import destination differs")
        else:
            candidate = destination.parent / f".{import_id}.{uuid.uuid4().hex}.tmp"
            try:
                candidate.mkdir(parents=True)
                with (candidate / "manifest.json").open("xb") as stream:
                    stream.write(encoded); stream.flush(); os.fsync(stream.fileno())
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.rename(candidate, destination)
            finally:
                if candidate.exists():
                    (candidate / "manifest.json").unlink(missing_ok=True); candidate.rmdir()
    if validator is not None:
        # This exact result derives from the bytes hashed and archived above, avoiding
        # a second read of a mutable caller path by domain importers.
        record["_validation_result"] = validation_result
    return record
