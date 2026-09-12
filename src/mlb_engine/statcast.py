"""Admitted, bounded Baseball Savant MLB pitch-tracking ingestion."""

from __future__ import annotations

import json
import hashlib
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

import pyarrow.parquet as pq

from baseball_core.storage import ImmutableRawStore, WriterLock
from baseball_core.tracking import (
    StatcastBatch,
    TruncatedStatcastPayload,
    merge_statcast_batches,
    normalize_statcast_csv,
    reconcile_tracking_with_canonical,
    write_tracking_snapshot,
)
from baseball_core.transport import (
    HttpStatusError,
    PolicyTransport,
    ResponseTooLargeError,
    SourcePolicies,
)


SOURCE_ID = "baseball_savant_mlb"
ENDPOINT_ID = "statcast_csv"
# This is an application safety bound, not a claim about Savant's provider cap.
# A response at or above it is split so a valid, row-delimited cap cannot be
# silently mistaken for complete data. Canonical expected totals remain the
# stronger completeness proof when supplied.
LOCAL_CONSERVATIVE_RESPONSE_ROWS = 40_000


@dataclass(frozen=True)
class StatcastFetch:
    batch: StatcastBatch
    raw_partition: dict[str, Any]


class SavantMlbClient:
    """Policy-constrained Savant client with exact-request offline replay."""

    def __init__(self, transport: PolicyTransport, *, refresh: bool = False):
        self.transport = transport
        self.refresh = refresh
        self._latest_by_url: dict[str, Any] = {}
        raw_root = transport.store.root / "raw" / SOURCE_ID
        if raw_root.is_dir():
            for path in raw_root.rglob("*.json"):
                try:
                    artifact = transport.store.load(path.relative_to(transport.store.root))
                except Exception:
                    continue
                prior = self._latest_by_url.get(artifact.request_url)
                if prior is None or artifact.retrieved_at > prior.retrieved_at:
                    self._latest_by_url[artifact.request_url] = artifact

    @classmethod
    def create(
        cls, *, root: Path, source_registry: Path, offline: bool = False, refresh: bool = False
    ) -> "SavantMlbClient":
        if offline and refresh:
            raise ValueError("offline refresh requires online mode")
        return cls(
            PolicyTransport(
                SourcePolicies.from_file(source_registry), ImmutableRawStore(root), offline=offline
            ),
            refresh=refresh,
        )

    def fetch(self, *, start: date, end: date, team_code: str | None = None):
        parameters: dict[str, Any] = {
            "all": "true",
            "type": "details",
            "player_type": "pitcher",
            "game_date_gt": start.isoformat(),
            "game_date_lt": end.isoformat(),
            "hfGT": "R|",
            "hfSea": f"{start.year}|" if start.year == end.year else "",
            "min_pitches": 0,
            "min_results": 0,
            "group_by": "name",
        }
        if team_code is not None:
            parameters["team"] = team_code
        url = f"https://baseballsavant.mlb.com/statcast_search/csv?{urlencode(parameters)}"
        cached = self._latest_by_url.get(url)
        result = self.transport.fetch(
            SOURCE_ID,
            ENDPOINT_ID,
            url,
            cache_metadata=None if self.refresh or cached is None else cached.metadata_path,
        )
        self._latest_by_url[url] = result.artifact
        return result


def _midpoint(start: date, end: date) -> tuple[tuple[date, date], tuple[date, date]]:
    midpoint = start + timedelta(days=(end - start).days // 2)
    return (start, midpoint), (midpoint + timedelta(days=1), end)


def fetch_statcast_adaptively(
    client: SavantMlbClient,
    *,
    start: date,
    end: date,
    team_code: str | None = None,
) -> list[StatcastFetch]:
    """Bisect oversized or structurally truncated responses down to one-day units."""
    if start > end:
        raise ValueError("Statcast start date cannot follow end date")
    try:
        result = client.fetch(start=start, end=end, team_code=team_code)
        artifact = result.artifact
        batch = normalize_statcast_csv(
            result.payload,
            source_id=SOURCE_ID,
            level="MLB",
            source_revision=artifact.source_revision,
            raw_artifact=artifact.metadata_path,
            expected_start=start,
            expected_end=end,
            expected_season=start.year if start.year == end.year else None,
        )
        if len(batch.pitches) >= LOCAL_CONSERVATIVE_RESPONSE_ROWS:
            raise TruncatedStatcastPayload(
                "Statcast response reached the local conservative row bound; completeness unproved"
            )
        return [StatcastFetch(batch=batch, raw_partition={
            "source_id": SOURCE_ID,
            "season": start.year,
            "level": "MLB",
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            **asdict(artifact),
        })]
    except (TruncatedStatcastPayload, ResponseTooLargeError) as exc:
        split_reason: Exception = exc
    except HttpStatusError as exc:
        if exc.status_code != 413:
            raise
        split_reason = exc
    if start == end:
        raise TruncatedStatcastPayload(
            f"one-day Statcast response is still incomplete for {start}: {split_reason}"
        ) from split_reason
    left, right = _midpoint(start, end)
    return [
        *fetch_statcast_adaptively(client, start=left[0], end=left[1], team_code=team_code),
        *fetch_statcast_adaptively(client, start=right[0], end=right[1], team_code=team_code),
    ]


def _records(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    resolved = path.resolve(strict=True)
    if resolved.suffix == ".parquet":
        return pq.read_table(resolved).to_pylist()
    value = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError(f"canonical input must be a list or Parquet table: {path}")
    return value


def _input_lineage(path: Path | None, *, role: str) -> dict[str, Any] | None:
    if path is None:
        return None
    resolved = path.resolve(strict=True)
    return {
        "role": role,
        "path": str(resolved),
        "sha256": hashlib.sha256(resolved.read_bytes()).hexdigest(),
        "row_count": len(_records(resolved)),
    }


def _canonical_json_lineage(value: Mapping[Any, Any] | Path | None, *, role: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Path):
        resolved = value.resolve(strict=True)
        content = json.loads(resolved.read_text(encoding="utf-8"))
        return {"role": role, "path": str(resolved),
                "sha256": hashlib.sha256(resolved.read_bytes()).hexdigest(),
                "row_count": len(content), "content": content}
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return {"role": role, "path": None, "sha256": hashlib.sha256(payload).hexdigest(),
            "row_count": len(value), "content": json.loads(payload)}


def run_mlb_statcast_ingest(
    *,
    root: Path,
    source_registry: Path,
    seasons: Iterable[int],
    start_date: date,
    end_date: date,
    team_codes: Iterable[str] | None = None,
    canonical_games: Path | None = None,
    canonical_plate_appearances: Path | None = None,
    expected_totals: Mapping[str | int, Mapping[str, int]] | Path | None = None,
    expected_game_ids: Iterable[str | int] | None = None,
    offline: bool = False,
    refresh: bool = False,
    _client: SavantMlbClient | None = None,
) -> dict[str, Any]:
    """Ingest an explicit bounded date range without touching universal tables."""
    seasons = tuple(sorted(set(seasons)))
    teams = tuple(sorted(set(team_codes or ()))) or (None,)
    if not seasons or any(type(value) is not int or not 2015 <= value <= 2026 for value in seasons):
        raise ValueError("Statcast MLB seasons must be an explicit subset of 2015-2026")
    if start_date > end_date or start_date.year not in seasons or end_date.year not in seasons:
        raise ValueError("Statcast dates must be ordered and covered by requested seasons")
    if any(value is not None and (not isinstance(value, str) or not value.isalpha() or
                                  not 2 <= len(value) <= 4 or value != value.upper()) for value in teams):
        raise ValueError("team_codes must contain two-to-four-letter uppercase Savant codes")
    client = _client or SavantMlbClient.create(
        root=root, source_registry=source_registry, offline=offline, refresh=refresh
    )
    fetches: list[StatcastFetch] = []
    with WriterLock(root, "statcast_mlb_ingest"):
        cursor = start_date
        while cursor <= end_date:
            season_end = min(end_date, date(cursor.year, 12, 31))
            for team_id in teams:
                fetches.extend(fetch_statcast_adaptively(
                    client, start=cursor, end=season_end, team_code=team_id
                ))
            cursor = season_end + timedelta(days=1)
        batch = merge_statcast_batches([fetch.batch for fetch in fetches])
        canonical_game_rows = _records(canonical_games)
        canonical_pa_rows = _records(canonical_plate_appearances)
        explicit_expected = tuple(sorted({str(value) for value in (expected_game_ids or ())}))
        if explicit_expected:
            requested_expected_games = explicit_expected
        elif teams == (None,):
            requested_expected_games = tuple(sorted({
                str(row["source_game_id"]) for row in canonical_game_rows
                if row.get("source_game_id") is not None and
                start_date <= date.fromisoformat(str(row.get("official_date"))) <= end_date
            }))
        else:
            # A club-filtered Savant request is a batting/pitching slice. Canonical
            # team-code mapping is not present in the game table, so broad canonical
            # files must not turn unrelated games into false missing-game reports.
            requested_expected_games = ()
        expected_total_values = (json.loads(expected_totals.resolve(strict=True).read_text())
                                 if isinstance(expected_totals, Path) else expected_totals)
        reconciliation, crosswalk = reconcile_tracking_with_canonical(
            batch,
            canonical_games=canonical_game_rows,
            canonical_plate_appearances=canonical_pa_rows,
            expected_totals=expected_total_values,
            expected_game_ids=requested_expected_games,
        )
        incomplete = [row for row in reconciliation if row.get("status") in {
            "count_mismatch", "missing_game", "missing_expected_game", "expected_game_missing",
        }]
        if incomplete:
            raise TruncatedStatcastPayload(
                "Statcast canonical completeness remains unresolved for the requested scope: "
                + json.dumps(incomplete, sort_keys=True)
            )
        input_lineage = [value for value in (
            _input_lineage(canonical_games, role="canonical_games"),
            _input_lineage(canonical_plate_appearances, role="canonical_plate_appearances"),
            _canonical_json_lineage(expected_totals, role="expected_totals"),
        ) if value is not None]
        return write_tracking_snapshot(
            root=root,
            batch=batch,
            source_id=SOURCE_ID,
            request_scope={
                "seasons": list(seasons),
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "team_codes": list(teams),
                "adaptive_request_count": len(fetches),
                "expected_game_ids": list(requested_expected_games),
                "completeness_basis": ("explicit_expected_game_ids" if explicit_expected else
                                       "unfiltered_canonical_date_scope" if teams == (None,) else
                                       "team_filtered_observed_only"),
            },
            raw_partitions=[fetch.raw_partition for fetch in fetches],
            reconciliation=reconciliation,
            pa_crosswalk=crosswalk,
            input_lineage=input_lineage,
        )
