"""Validation for the source-admission registry.

The registry is intentionally JSON-compatible YAML.  Keeping the on-disk subset this
small lets the offline CLI validate it without adding a YAML parser to the foundation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from jsonschema import Draft202012Validator, FormatChecker


class SourceRegistryError(ValueError):
    """Raised when a registry cannot be loaded or violates its contract."""


@dataclass(frozen=True)
class ValidationResult:
    source_count: int
    admitted_count: int
    probe_count: int


def _read_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SourceRegistryError(f"cannot read {label} {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SourceRegistryError(
            f"{label} {path} must use JSON-compatible YAML: {exc}"
        ) from exc


def load_registry(path: Path) -> dict[str, Any]:
    value = _read_json(path, "registry")
    if not isinstance(value, dict):
        raise SourceRegistryError("registry root must be an object")
    return value


def _format_schema_error(error: Any) -> str:
    location = ".".join(str(part) for part in error.absolute_path) or "<root>"
    return f"{location}: {error.message}"


def _iter_endpoints(source: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    endpoints = source.get("endpoints", [])
    return endpoints if isinstance(endpoints, list) else []


def _semantic_errors(
    registry: Mapping[str, Any],
    *,
    probes: Mapping[str, Mapping[str, Any]],
    require_probe_evidence: bool,
) -> list[str]:
    errors: list[str] = []
    sources = registry.get("sources", [])
    ids = [source.get("id") for source in sources]
    duplicates = sorted({source_id for source_id in ids if ids.count(source_id) > 1})
    if duplicates:
        errors.append(f"duplicate source ids: {', '.join(duplicates)}")

    planned = set(registry.get("planned_source_families", []))
    missing = sorted(planned - set(ids))
    unexpected = sorted(set(ids) - planned)
    if missing:
        errors.append(f"planned source families missing decisions: {', '.join(missing)}")
    if unexpected:
        errors.append(f"unregistered source families present: {', '.join(unexpected)}")

    required_routes: dict[str, bool] = {route: False for route in registry.get("required_routes", [])}
    for source in sources:
        source_id = source.get("id", "<unknown>")
        status = source.get("decision", {}).get("status")
        enabled = source.get("decision", {}).get("enabled")
        if status in {"deferred_licensing", "excluded"} and enabled:
            errors.append(f"{source_id}: deferred/excluded source cannot be enabled")

        source_probe_ids = source.get("probe_ids", [])
        if require_probe_evidence and source.get("probe_required"):
            if not source_probe_ids:
                errors.append(f"{source_id}: required probe evidence is missing")
            for probe_id in source_probe_ids:
                if probe_id not in probes:
                    errors.append(f"{source_id}: probe {probe_id!r} not found in evidence")
                elif probes[probe_id]["source_id"] != source_id:
                    errors.append(
                        f"{source_id}: probe {probe_id!r} belongs to "
                        f"{probes[probe_id]['source_id']!r}"
                    )
                elif not probes[probe_id]["successful"]:
                    errors.append(f"{source_id}: probe {probe_id!r} was not successful")

        endpoint_ids = {endpoint.get("id") for endpoint in _iter_endpoints(source)}
        for probe_id in source_probe_ids:
            probe = probes.get(probe_id)
            if probe is not None and not set(probe["endpoint_ids"]) <= endpoint_ids:
                errors.append(
                    f"{source_id}: probe {probe_id!r} references an endpoint owned by another source"
                )
        route_evidence = source.get("required_route_evidence", {})
        for route in source.get("provides_required_routes", []):
            claim = route_evidence.get(route, {})
            claim_endpoint_ids = claim.get("endpoint_ids", [])
            claim_probe_ids = claim.get("probe_ids", [])
            endpoints_valid = bool(claim_endpoint_ids) and set(claim_endpoint_ids) <= endpoint_ids
            probes_valid = bool(claim_probe_ids) and all(
                probe_id in probes
                and probes[probe_id]["successful"]
                and probes[probe_id]["source_id"] == source_id
                and route in probes[probe_id]["supports_routes"]
                for probe_id in claim_probe_ids
            )
            if not endpoints_valid:
                errors.append(f"{source_id}: route {route!r} has no valid endpoint evidence")
            if require_probe_evidence and not probes_valid:
                errors.append(f"{source_id}: route {route!r} has no matching successful probe")
            if (
                route in required_routes
                and status == "admitted_baseline"
                and enabled
                and endpoints_valid
                and (probes_valid or not require_probe_evidence)
            ):
                required_routes[route] = True

        publication = source.get("publication_time", {})
        if publication.get("reliability") == "exact_issue_time":
            proof_ids = publication.get("proof_probe_ids", [])
            proof_valid = bool(proof_ids) and all(
                probe_id in probes
                and probes[probe_id]["successful"]
                and probes[probe_id]["source_id"] == source_id
                and probes[probe_id]["proves_exact_issue_time"]
                for probe_id in proof_ids
            )
            if not publication.get("issue_time_proof") or not proof_valid:
                errors.append(f"{source_id}: exact issue time asserted without proof")

        for coverage in source.get("coverage", []):
            if coverage.get("confidence") == "tested_sample" and not source_probe_ids:
                errors.append(
                    f"{source_id}: tested coverage {coverage.get('dataset')!r} has no probe"
                )
            if coverage.get("confidence") == "tested_sample" and require_probe_evidence:
                coverage_probe_ids = coverage.get("probe_ids", [])
                first = coverage.get("earliest_tested_season")
                last = coverage.get("latest_tested_season")
                levels = set(coverage.get("levels", []))
                supported_seasons: set[int] = set()
                supported_levels: set[str] = set()
                for probe_id in coverage_probe_ids:
                    probe = probes.get(probe_id)
                    if probe is None or not probe["successful"] or probe["source_id"] != source_id:
                        continue
                    for claim in probe["coverage_claims"]:
                        if claim["dataset"] == coverage.get("dataset"):
                            supported_seasons.update(claim["seasons"])
                            supported_levels.update(claim["levels"])
                bounds = {season for season in (first, last) if season is not None}
                if (
                    not coverage_probe_ids
                    or not bounds <= supported_seasons
                    or not levels <= supported_levels
                ):
                    errors.append(
                        f"{source_id}: tested coverage {coverage.get('dataset')!r} "
                        "is not supported by matching probe summaries"
                    )
            first = coverage.get("earliest_tested_season")
            last = coverage.get("latest_tested_season")
            if first is not None and last is not None and first > last:
                errors.append(
                    f"{source_id}: unsupported coverage window {first}>{last} for "
                    f"{coverage.get('dataset')!r}"
                )

        for endpoint in _iter_endpoints(source):
            endpoint_id = endpoint.get("id", "<unknown>")
            policy = endpoint.get("policy", {})
            retry = policy.get("retry", {})
            if retry.get("max_attempts") is None or retry.get("max_attempts", 0) > 5:
                errors.append(f"{source_id}/{endpoint_id}: retries must be bounded at five")
            if retry.get("max_elapsed_seconds") is None:
                errors.append(f"{source_id}/{endpoint_id}: retry elapsed time is unbounded")
            throttle = policy.get("throttle", {})
            if not throttle.get("requests_per_second") or not throttle.get("burst"):
                errors.append(f"{source_id}/{endpoint_id}: throttle policy is missing")
            stop_statuses = set(policy.get("stop_on_status", []))
            if not {401, 403, 429} <= stop_statuses:
                errors.append(
                    f"{source_id}/{endpoint_id}: stop_on_status must include 401, 403 and 429"
                )

            url = endpoint.get("url_template", "")
            hostname = urlparse(url).hostname
            allowed_hosts = endpoint.get("allowed_hosts", [])
            if endpoint.get("method") != "FILE_IMPORT" and hostname and hostname not in allowed_hosts:
                errors.append(
                    f"{source_id}/{endpoint_id}: URL host {hostname!r} is not allowlisted"
                )
            redirects = policy.get("redirects", {})
            if redirects.get("mode") == "allowlist" and not redirects.get("allowed_hosts"):
                errors.append(
                    f"{source_id}/{endpoint_id}: redirect allowlist has no allowed hosts"
                )

    absent_routes = sorted(route for route, present in required_routes.items() if not present)
    if absent_routes:
        errors.append(f"required universal routes are not admitted: {', '.join(absent_routes)}")
    return errors


def _load_probes(evidence: Any) -> tuple[dict[str, Mapping[str, Any]], list[str]]:
    """Validate the small saved-probe envelope before using it semantically."""
    errors: list[str] = []
    if not isinstance(evidence, dict):
        return {}, ["probe evidence root must be an object"]
    raw_probes = evidence.get("probes")
    if not isinstance(raw_probes, list):
        return {}, ["probe evidence probes must be an array"]
    probes: dict[str, Mapping[str, Any]] = {}
    for index, probe in enumerate(raw_probes):
        label = f"probe evidence probes[{index}]"
        if not isinstance(probe, dict):
            errors.append(f"{label} must be an object")
            continue
        probe_id = probe.get("id")
        source_id = probe.get("source_id")
        endpoint_ids = probe.get("endpoint_ids")
        supports_routes = probe.get("supports_routes")
        coverage_claims = probe.get("coverage_claims")
        response = probe.get("response")
        if not isinstance(probe_id, str) or not probe_id:
            errors.append(f"{label}.id must be a nonempty string")
            continue
        if probe_id in probes:
            errors.append(f"duplicate probe id: {probe_id}")
            continue
        if not isinstance(source_id, str) or not source_id:
            errors.append(f"probe {probe_id}: source_id must be a nonempty string")
        if not isinstance(endpoint_ids, list) or not endpoint_ids or not all(
            isinstance(value, str) and value for value in endpoint_ids
        ):
            errors.append(f"probe {probe_id}: endpoint_ids must be a nonempty string array")
        if not isinstance(supports_routes, list) or not all(
            isinstance(value, str) for value in supports_routes
        ):
            errors.append(f"probe {probe_id}: supports_routes must be a string array")
        valid_coverage_claims: list[Mapping[str, Any]] = []
        if not isinstance(coverage_claims, list):
            errors.append(f"probe {probe_id}: coverage_claims must be an array")
        else:
            for claim in coverage_claims:
                if (
                    not isinstance(claim, dict)
                    or not isinstance(claim.get("dataset"), str)
                    or not isinstance(claim.get("seasons"), list)
                    or not all(isinstance(value, int) for value in claim.get("seasons", []))
                    or not isinstance(claim.get("levels"), list)
                    or not all(isinstance(value, str) for value in claim.get("levels", []))
                ):
                    errors.append(f"probe {probe_id}: malformed coverage claim")
                else:
                    valid_coverage_claims.append(claim)
        if not isinstance(probe.get("proves_exact_issue_time"), bool):
            errors.append(f"probe {probe_id}: proves_exact_issue_time must be boolean")
        successful_status = False
        digest: Any = None
        if not isinstance(response, dict):
            errors.append(f"probe {probe_id}: response must be an object")
        else:
            successful_status = response.get("status") in {200, 206}
            digest = response.get("sha256")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
                or digest == "0" * 64
            ):
                errors.append(f"probe {probe_id}: invalid response sha256")
        probes[probe_id] = {
            **probe,
            "source_id": source_id,
            "endpoint_ids": endpoint_ids if isinstance(endpoint_ids, list) else [],
            "supports_routes": supports_routes if isinstance(supports_routes, list) else [],
            "coverage_claims": valid_coverage_claims,
            "proves_exact_issue_time": probe.get("proves_exact_issue_time", False),
            "successful": bool(successful_status and isinstance(digest, str) and digest != "0" * 64),
        }
    return probes, errors


def validate_registry(
    registry_path: Path,
    *,
    schema_path: Path | None = None,
    require_probe_evidence: bool = False,
) -> ValidationResult:
    registry_path = registry_path.resolve()
    repository_root = registry_path.parent.parent
    if schema_path is None:
        schema_path = repository_root / "schemas" / "source_registry.json"
    schema = _read_json(schema_path.resolve(), "schema")
    registry = load_registry(registry_path)

    schema_errors = sorted(
        Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(registry),
        key=lambda error: list(error.absolute_path),
    )
    errors = [_format_schema_error(error) for error in schema_errors]
    if errors:
        raise SourceRegistryError("source registry validation failed:\n- " + "\n- ".join(errors))

    probes: dict[str, Mapping[str, Any]] = {}
    evidence_path = registry.get("probe_evidence_file")
    evidence: Mapping[str, Any] = {}
    if evidence_path:
        candidate = (repository_root / evidence_path).resolve()
        try:
            candidate.relative_to(repository_root)
        except ValueError:
            errors.append("probe evidence path escapes repository root")
        else:
            try:
                loaded = _read_json(candidate, "probe evidence")
                if isinstance(loaded, dict):
                    evidence = loaded
                    probes, probe_errors = _load_probes(loaded)
                    errors.extend(probe_errors)
                else:
                    errors.append("probe evidence root must be an object")
            except SourceRegistryError as exc:
                errors.append(str(exc))
    elif require_probe_evidence:
        errors.append("probe_evidence_file is required")

    if require_probe_evidence:
        if not probes:
            errors.append("successful typed probe evidence is required")

    errors.extend(
        _semantic_errors(
            registry,
            probes=probes,
            require_probe_evidence=require_probe_evidence,
        )
    )
    if errors:
        raise SourceRegistryError("source registry validation failed:\n- " + "\n- ".join(errors))

    sources = registry["sources"]
    admitted = sum(
        source["decision"]["status"] in {"admitted_baseline", "optional_allowed_import"}
        and source["decision"]["enabled"]
        for source in sources
    )
    return ValidationResult(len(sources), admitted, len(probes))
