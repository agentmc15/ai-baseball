"""Verified, snapshot-pinned reads over the Phase 02 publication."""

from __future__ import annotations
import csv, hashlib, io, json, math, re
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping
import duckdb
from baseball_core.analysis import SplitSpec
from baseball_core.descriptive import CanonicalAnalysisService
from baseball_core.metrics import batting_rates, pitching_rates
from baseball_core.paths import contained_path
from baseball_core.publication import PublicationError, ReleasePublisher
from baseball_core.storage import CorruptArtifactError

_RID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$")
_KINDS = {
    "identity_manifest",
    "mlb_manifest",
    "milb_manifest",
    "historical_manifest",
    "tracking_manifest",
}
_METRICS = {
    "plate_appearances",
    "at_bats",
    "runs",
    "hits",
    "doubles",
    "triples",
    "home_runs",
    "rbi",
    "base_on_balls",
    "strike_outs",
    "stolen_bases",
    "caught_stealing",
    "total_bases",
}
_PITCH_METRICS = {
    "outs",
    "batters_faced",
    "hits",
    "runs",
    "earned_runs",
    "base_on_balls",
    "strike_outs",
    "home_runs",
}
_RATE_DIRECTIONS = {
    "avg": "desc",
    "obp": "desc",
    "slg": "desc",
    "strikeout_rate": "asc",
    "walk_rate": "desc",
    "era": "asc",
    "home_run_rate": "asc",
    "stolen_base_success_rate": "desc",
}
_BATTING_RATES = {
    "avg",
    "obp",
    "slg",
    "strikeout_rate",
    "walk_rate",
    "stolen_base_success_rate",
}
_PITCHING_RATES = {"era", "strikeout_rate", "walk_rate", "home_run_rate"}


class _TeamAnalysisService(CanonicalAnalysisService):
    def __init__(self, directory: Path, level: str, team_id: str | None):
        super().__init__([directory], default_level=level)
        self.team_id = team_id

    def _rows(self, table: str):
        rows = super()._rows(table)
        if self.team_id and table.startswith("player_game_"):
            return [row for row in rows if row.get("team_id") == self.team_id]
        return rows

    def _pa_rows(self, person_id: str):
        rows = super()._pa_rows(person_id)
        if not self.team_id:
            return rows
        games = {row["game_id"]: row for row in super()._rows("game")}
        selected = []
        for row in rows:
            game = games.get(row.get("game_id"), {})
            side = row.get("home_away")
            batting_team = game.get(
                "home_team_id" if side == "home" else "away_team_id"
            )
            if batting_team == self.team_id:
                selected.append(row)
        return selected


class QueryError(ValueError):
    pass


class SnapshotUnavailable(QueryError):
    def __init__(self, requested: str, available: Iterable[Mapping[str, object]] = ()):
        self.requested, self.available = requested, tuple(available)
        super().__init__(f"published snapshot is unavailable: {requested}")


def _sha(p: Path):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1048576), b""):
            h.update(b)
    return h.hexdigest()


def _jsonable(v: Any):
    if is_dataclass(v):
        return _jsonable(asdict(v))
    if isinstance(v, Mapping):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


class AnalysisReadService:
    def __init__(
        self, root: str | Path, *, publication_root: str = "publications/phase02"
    ):
        self.root = Path(root).resolve(strict=False)
        self.publication_root = contained_path(self.root, publication_root)
        legacy = contained_path(self.root, "publications/analysis")
        if not self.publication_root.exists() and legacy.exists():
            self.publication_root = legacy

    def available_snapshots(self):
        out = []
        quarantined = self._quarantined_ids()
        for d in sorted((self.publication_root / "releases").glob("*")):
            try:
                m = json.loads((d / "manifest.json").read_text())
                audit = json.loads((d / "audit.json").read_text())
                out.append(
                    {
                        "snapshot_id": d.name,
                        "as_of": audit.get("evidence_frozen_at"),
                        "published": audit.get("evidence_frozen_at"),
                        "source": m.get("dataset_ids", []),
                        "status": (
                            "accepted"
                            if d.name not in quarantined
                            and audit.get("declared_verdict") == "pass"
                            and not audit.get("findings")
                            and audit.get("summary", {}).get("hard_findings_open", 0)
                            == 0
                            else "rejected"
                        ),
                    }
                )
            except (OSError, json.JSONDecodeError):
                pass
        return out

    def _quarantined_ids(self) -> set[str]:
        result: set[str] = set()
        for marker in self.publication_root.glob("QUARANTINED-CURRENT-*.json"):
            try:
                release_id = json.loads(marker.read_text()).get("release_id")
                if isinstance(release_id, str) and _RID.fullmatch(release_id):
                    result.add(release_id)
            except (OSError, json.JSONDecodeError):
                continue
        return result

    def _recorded_published_at(self, release_id: str) -> str | None:
        records = [self.publication_root / "CURRENT.json"]
        records.extend(self.publication_root.glob("QUARANTINED-CURRENT-*.json"))
        for record in records:
            try:
                value = json.loads(record.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if value.get("release_id") == release_id:
                published = value.get("published_at")
                return published if isinstance(published, str) and published else None
        return None

    def snapshot_id_for_as_of(self, as_of):
        rows = self.available_snapshots()
        ids = [
            r["snapshot_id"]
            for r in rows
            if r.get("status") == "accepted"
            and as_of in {r.get("as_of"), r.get("published")}
        ]
        if len(ids) != 1:
            raise SnapshotUnavailable(as_of, rows)
        return str(ids[0])

    def _release(self, requested):
        pub = ReleasePublisher(self.publication_root)
        if requested is None:
            try:
                snap = pub.current()
            except (OSError, PublicationError, CorruptArtifactError) as e:
                raise SnapshotUnavailable("current", self.available_snapshots()) from e
        else:
            if not _RID.fullmatch(requested):
                raise SnapshotUnavailable(requested, self.available_snapshots())
            if requested in self._quarantined_ids():
                raise SnapshotUnavailable(requested, self.available_snapshots())
            d = contained_path(self.publication_root, f"releases/{requested}")
            try:
                manifest = pub._verify_manifest(d, d / "manifest.json")
            except (OSError, PublicationError, CorruptArtifactError) as e:
                raise SnapshotUnavailable(requested, self.available_snapshots()) from e
            snap = type("Pinned", (), {})()
            snap.root = d
            snap.manifest = manifest
            snap.pointer = type(
                "Pointer",
                (),
                {
                    "release_id": requested,
                    "published_at": self._recorded_published_at(requested),
                },
            )()
        release_dir = (
            contained_path(
                self.publication_root, str(snap.pointer.manifest_path)
            ).parent
            if hasattr(snap.pointer, "manifest_path")
            else snap.root
        )
        try:
            ap = contained_path(release_dir, "audit.json")
            declared = {
                x["path"]: x["sha256"] for x in snap.manifest.get("artifacts", [])
            }
            if declared.get("audit.json") != _sha(ap):
                raise ValueError("audit checksum")
            audit = json.loads(ap.read_text())
            if (
                audit.get("declared_verdict") != "pass"
                or audit.get("findings")
                or audit.get("summary", {}).get("hard_findings_open", 0) != 0
            ):
                raise ValueError("release audit is not accepted")
            manifests = {}
            for ref in snap.manifest.get("source_snapshot_manifests", []):
                kind = ref.get("kind")
                if kind not in _KINDS:
                    continue
                mp = contained_path(self.root, str(ref.get("path", "")))
                if _sha(mp) != ref.get("sha256"):
                    raise ValueError("source manifest checksum")
                data = json.loads(mp.read_text())
                for art in data.get("artifacts", []):
                    p = contained_path(self.root, str(art["path"]))
                    if _sha(p) != art["sha256"]:
                        raise ValueError("source artifact checksum")
                manifests[kind] = (mp, data)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
            raise SnapshotUnavailable(
                str(snap.pointer.release_id), self.available_snapshots()
            ) from e
        if "identity_manifest" not in manifests:
            raise SnapshotUnavailable(
                str(snap.pointer.release_id), self.available_snapshots()
            )
        return snap, audit, manifests

    @staticmethod
    def _page(limit, offset):
        if not 1 <= limit <= 200 or offset < 0:
            raise QueryError("limit must be 1..200 and offset nonnegative")

    @staticmethod
    def _valid(value, name):
        if not value or not _ID.fullmatch(value):
            raise QueryError(f"invalid {name}")

    def _meta(self, s, a, m, *, units=None, coverage=None, slice_kind="current"):
        return {
            "snapshot": {
                "id": s.pointer.release_id,
                "published_at": s.pointer.published_at,
            },
            "evidence_frozen_at": a.get("evidence_frozen_at"),
            "data_window": a.get("scope", {}),
            "temporal_semantics": "retrospective observed results; publication time is not pregame availability",
            "slice": slice_kind,
            "source": [
                {
                    "kind": k,
                    "path": str(p.relative_to(self.root)),
                    "sha256": _sha(p),
                    "snapshot_id": d.get("snapshot_id"),
                }
                for k, (p, d) in m.items()
            ],
            "coverage": coverage or {"status": "observed", "missing": []},
            "units": units or {},
            "read_only": True,
        }

    def _result(self, rows, s, a, m, limit, offset, **kw):
        self._page(limit, offset)
        total = len(rows)
        return {
            "data": _jsonable(rows[offset : offset + limit]),
            "pagination": {
                "limit": limit,
                "offset": offset,
                "total": total,
                "next_offset": offset + limit if offset + limit < total else None,
            },
            "metadata": self._meta(s, a, m, **kw),
        }

    def _json(self, m, name):
        return json.loads(
            contained_path(m["identity_manifest"][0].parent, name).read_text()
        )

    @staticmethod
    def _effective(rows, day):
        return [
            r
            for r in rows
            if r.get("valid_from", "")[:10] <= day
            and (r.get("valid_through") is None or r["valid_through"][:10] >= day)
        ]

    @staticmethod
    def _target_day(a, season=None, effective_on=None):
        scope = a.get("scope", {})
        target_value = scope.get("target_season")
        window = scope.get("mlb_window")
        if (
            not isinstance(target_value, int)
            or not isinstance(window, list)
            or len(window) != 2
            or not all(isinstance(value, str) for value in window)
        ):
            raise QueryError("identity effective date is unavailable in audit scope")
        target = target_value
        try:
            window_start, window_end = (date.fromisoformat(value) for value in window)
        except ValueError as exc:
            raise QueryError(
                "identity effective date is invalid in audit scope"
            ) from exc
        if (
            window_start > window_end
            or window_start.year != target
            or window_end.year != target
        ):
            raise QueryError("identity effective date is ambiguous in audit scope")
        if season is not None and season != target:
            raise QueryError(
                f"season {season} is unavailable; published identity season is {target}"
            )
        day = effective_on or window_end.isoformat()
        try:
            date.fromisoformat(day)
        except ValueError as e:
            raise QueryError("invalid effective_on date") from e
        if not day.startswith(f"{target}-"):
            raise QueryError("effective_on is outside the published identity season")
        return day

    def organizations(
        self, snapshot_id=None, *, season=None, effective_on=None, limit=50, offset=0
    ):
        s, a, m = self._release(snapshot_id)
        day = self._target_day(a, season, effective_on)
        rows = sorted(
            self._effective(self._json(m, "organizations.json"), day),
            key=lambda x: (x.get("name", "").casefold(), x["organization_id"]),
        )
        return self._result(rows, s, a, m, limit, offset)

    def affiliates(
        self,
        organization_id,
        snapshot_id=None,
        *,
        season=None,
        effective_on=None,
        limit=50,
        offset=0,
    ):
        self._valid(organization_id, "organization_id")
        s, a, m = self._release(snapshot_id)
        day = self._target_day(a, season, effective_on)
        orgs = self._effective(self._json(m, "organizations.json"), day)
        if organization_id not in {x["organization_id"] for x in orgs}:
            raise QueryError("organization_id is not present at effective_on")
        teams = {
            x["team_id"]: x for x in self._effective(self._json(m, "teams.json"), day)
        }
        rows = [
            {**x, "team": teams.get(x["team_id"])}
            for x in self._effective(self._json(m, "affiliations.json"), day)
            if x["organization_id"] == organization_id
        ]
        return self._result(rows, s, a, m, limit, offset)

    def players(
        self,
        query=None,
        snapshot_id=None,
        *,
        team_id=None,
        organization_id=None,
        level=None,
        effective_on=None,
        limit=50,
        offset=0,
    ):
        if query is not None and (not query.strip() or len(query) > 100):
            raise QueryError("query must be nonempty and at most 100 characters")
        s, a, m = self._release(snapshot_id)
        day = self._target_day(a, effective_on=effective_on)
        rosters = self._effective(self._json(m, "roster_intervals.json"), day)
        for name, value in (("team_id", team_id), ("organization_id", organization_id)):
            if value:
                self._valid(value, name)
                rosters = [r for r in rosters if r.get(name) == value]
        if level:
            rosters = [r for r in rosters if r.get("level_id") == level]
        eligible = (
            {r["person_id"] for r in rosters}
            if any((team_id, organization_id, level))
            else None
        )
        q = (query or "").casefold()
        rows = [
            x
            for x in self._json(m, "people.json")
            if q in x.get("display_name", "").casefold()
            and (eligible is None or x["person_id"] in eligible)
        ]
        rows.sort(key=lambda x: (x.get("display_name", "").casefold(), x["person_id"]))
        return self._result(rows, s, a, m, limit, offset)

    def timeline(
        self, person_id, snapshot_id=None, *, effective_on=None, limit=50, offset=0
    ):
        self._valid(person_id, "person_id")
        s, a, m = self._release(snapshot_id)
        if person_id not in {x["person_id"] for x in self._json(m, "people.json")}:
            raise QueryError("person_id is not present in snapshot")
        rows = [
            x
            for x in self._json(m, "roster_intervals.json")
            if x["person_id"] == person_id
        ]
        if effective_on:
            rows = self._effective(rows, self._target_day(a, effective_on=effective_on))
        rows.sort(key=lambda x: x["valid_from"])
        return self._result(rows, s, a, m, limit, offset)

    def _files(self, m, historical=False):
        kind = "historical_manifest" if historical else "mlb_manifest"
        if kind not in m:
            raise QueryError("requested data slice is unavailable")
        d = m[kind][0].parent
        return d / "player_game_batting.parquet", d / "game.parquet"

    def leaderboard(
        self,
        metric,
        snapshot_id=None,
        *,
        season=None,
        level=None,
        team_id=None,
        start_date=None,
        end_date=None,
        historical=False,
        discipline="batting",
        limit=50,
        offset=0,
    ):
        metrics = (
            _METRICS
            if discipline == "batting"
            else _PITCH_METRICS if discipline == "pitching" else set()
        )
        rate_metrics = _BATTING_RATES if discipline == "batting" else _PITCHING_RATES
        if metric not in metrics and metric not in rate_metrics:
            raise QueryError("metric is not covered by this snapshot")
        if team_id:
            self._valid(team_id, "team_id")
        if start_date and end_date and start_date > end_date:
            raise QueryError("start_date cannot follow end_date")
        s, a, m = self._release(snapshot_id)
        if team_id and team_id not in {
            row["team_id"] for row in self._json(m, "teams.json")
        }:
            raise QueryError("team_id is not present in snapshot")
        scope = a.get("scope", {})
        window = scope.get(
            (
                "historical_window"
                if historical
                else ("mlb_window" if level in (None, "MLB") else "milb_window")
            ),
            [],
        )
        expected = 2019 if historical else int(scope.get("target_season", 0))
        if season is not None and season != expected:
            raise QueryError(f"season {season} is outside the published data slice")
        for value, name in ((start_date, "start_date"), (end_date, "end_date")):
            if value:
                try:
                    date.fromisoformat(value)
                except ValueError as e:
                    raise QueryError(f"invalid {name}") from e
                if window and not window[0] <= value <= window[1]:
                    raise QueryError(f"{name} is outside the observed data window")
        if level not in (None, "MLB"):
            if historical:
                raise QueryError("historical MiLB is not part of this publication")
            base = m["milb_manifest"][0].parent
            table = base / f"player_season_{discipline}.parquet"
            clauses = []
            vals = [str(table)]
            for expr, val in [
                ("season=?", season),
                ("level_id=?", level),
                ("team_id=?", team_id),
            ]:
                if val is not None:
                    clauses.append(expr)
                    vals.append(val)
            if start_date or end_date:
                raise QueryError(
                    "date filters are unavailable for MiLB season aggregates"
                )
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            sums = ", ".join(f"sum({c}) AS {c}" for c in sorted(metrics))
            rows = (
                duckdb.connect(":memory:")
                .execute(
                    f"SELECT person_id,{sums},sum(observed_game_count) observed_game_count FROM read_parquet(?){where} GROUP BY person_id",
                    vals,
                )
                .fetchdf()
                .to_dict("records")
            )
            rows = self._rank(rows, metric, discipline)
            return self._result(
                rows,
                s,
                a,
                m,
                limit,
                offset,
                units={
                    metric: (
                        "rate"
                        if metric in rate_metrics
                        else ("outs" if metric == "outs" else "count")
                    )
                },
                slice_kind="current_2025_milb",
            )
        b, g = self._files(m, historical)
        b = b.with_name(f"player_game_{discipline}.parquet")
        clauses = []
        vals = [str(b), str(g)]
        for expr, val in [
            ("g.season=?", str(season) if season else None),
            ("b.team_id=?", team_id),
            ("g.official_date>=?", start_date),
            ("g.official_date<=?", end_date),
        ]:
            if val is not None:
                clauses.append(expr)
                vals.append(val)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        sums = ", ".join(f"sum(b.{c}) AS {c}" for c in sorted(metrics))
        rows = (
            duckdb.connect(":memory:")
            .execute(
                f"SELECT b.person_id,{sums},count(distinct b.game_id) observed_game_count FROM read_parquet(?) b JOIN read_parquet(?) g USING(game_id){where} GROUP BY b.person_id",
                vals,
            )
            .fetchdf()
            .to_dict("records")
        )
        rows = self._rank(rows, metric, discipline)
        return self._result(
            rows,
            s,
            a,
            m,
            limit,
            offset,
            units={
                metric: (
                    "rate"
                    if metric in rate_metrics
                    else ("outs" if metric == "outs" else "count")
                )
            },
            slice_kind="historical_2019" if historical else "current_2025",
        )

    @staticmethod
    def _rank(rows, metric, discipline):
        for row in rows:
            rates = (
                batting_rates(row) if discipline == "batting" else pitching_rates(row)
            )
            row["rates"] = rates
            row["sample"] = {
                "observed_games": row.get("observed_game_count"),
                "plate_appearances": row.get("plate_appearances"),
                "batters_faced": row.get("batters_faced"),
                "outs": row.get("outs"),
            }
            row["metric"] = metric
            row["value"] = (
                rates.get(metric) if metric in _RATE_DIRECTIONS else row.get(metric)
            )
        reverse = _RATE_DIRECTIONS.get(metric, "desc") == "desc"
        rows.sort(
            key=lambda r: (
                r["value"] is not None,
                r["value"] if r["value"] is not None else -math.inf,
                r["person_id"],
            ),
            reverse=reverse,
        )
        if not reverse:
            rows.sort(
                key=lambda r: (
                    r["value"] is None,
                    r["value"] if r["value"] is not None else math.inf,
                    r["person_id"],
                )
            )
        return rows

    def splits(
        self,
        person_id,
        snapshot_id=None,
        *,
        season=None,
        level="MLB",
        team_id=None,
        start_date=None,
        end_date=None,
        home_away=None,
        batter_hand=None,
        pitcher_hand=None,
        discipline="batting",
        limit=50,
        offset=0,
    ):
        self._valid(person_id, "person_id")
        if home_away not in (None, "home", "away"):
            raise QueryError("home_away must be home or away")
        if batter_hand not in (None, "L", "R", "S") or pitcher_hand not in (
            None,
            "L",
            "R",
        ):
            raise QueryError("invalid handedness filter")
        if discipline not in {"batting", "pitching", "running"}:
            raise QueryError("unsupported split discipline")
        try:
            spec = SplitSpec(
                seasons=(season,) if season else (),
                start_date=date.fromisoformat(start_date) if start_date else None,
                end_date=date.fromisoformat(end_date) if end_date else None,
                home_away=home_away,
                batter_hand=batter_hand,
                pitcher_hand=pitcher_hand,
                levels=(level,) if level else (),
            )
        except ValueError as e:
            raise QueryError(f"invalid split filter: {e}") from e
        s, a, m = self._release(snapshot_id)
        scope = a.get("scope", {})
        expected = int(scope.get("target_season", 0))
        window = scope.get(
            "mlb_window" if level in (None, "MLB") else "milb_window", []
        )
        if season is not None and season != expected:
            raise QueryError(f"season {season} is outside the published data slice")
        for value, name in ((start_date, "start_date"), (end_date, "end_date")):
            if value and window and not window[0] <= value <= window[1]:
                raise QueryError(f"{name} is outside the observed data window")
        levels = {r["level_id"] for r in self._json(m, "affiliations.json")}
        if level and level not in levels:
            raise QueryError("level is not present in snapshot")
        people = {x["person_id"] for x in self._json(m, "people.json")}
        if person_id not in people:
            raise QueryError("person_id is not present in snapshot")
        if team_id:
            self._valid(team_id, "team_id")
        kind = "mlb_manifest" if level in (None, "MLB") else "milb_manifest"
        directory = m[kind][0].parent
        teams = {x["team_id"] for x in self._json(m, "teams.json")}
        if team_id and team_id not in teams:
            raise QueryError("team_id is not present in snapshot")
        service = _TeamAnalysisService(directory, level or "MLB", team_id)
        summary = getattr(service, discipline)(person_id, spec)
        row = {
            "person_id": person_id,
            "kind": summary.kind,
            "counts": summary.counts,
            "rates": summary.rates,
            "coverage": summary.coverage,
            "scope": summary.scope,
            "unavailable_families": summary.unavailable_families,
            "disclaimer": summary.disclaimer,
        }
        return self._result(
            [row],
            s,
            a,
            m,
            limit,
            offset,
            units={"counts": "count", "rates": "rate"},
            coverage={
                "status": summary.coverage.status,
                "eligible": summary.coverage.eligible,
                "observed": summary.coverage.observed,
                "reason": summary.coverage.reason,
            },
        )

    def comparisons(
        self,
        person_ids,
        snapshot_id=None,
        *,
        season=None,
        level="MLB",
        team_id=None,
        start_date=None,
        end_date=None,
        home_away=None,
        batter_hand=None,
        pitcher_hand=None,
        discipline="batting",
        limit=50,
        offset=0,
    ):
        ids = tuple(dict.fromkeys(person_ids))
        if not 2 <= len(ids) <= 10:
            raise QueryError("comparisons require 2..10 unique person_ids")
        if snapshot_id is None:
            snapshot_id = self._release(None)[0].pointer.release_id
        rows = []
        result = None
        for pid in ids:
            result = self.splits(
                pid,
                snapshot_id,
                season=season,
                level=level,
                team_id=team_id,
                start_date=start_date,
                end_date=end_date,
                home_away=home_away,
                batter_hand=batter_hand,
                pitcher_hand=pitcher_hand,
                discipline=discipline,
                limit=1,
                offset=0,
            )
            rows.append(result["data"][0])
        result["data"] = rows[offset : offset + limit]
        result["pagination"] = {
            "limit": limit,
            "offset": offset,
            "total": len(rows),
            "next_offset": offset + limit if offset + limit < len(rows) else None,
        }
        result["metadata"][
            "comparison"
        ] = "descriptive side-by-side; finite requested sample"
        return result

    def parks(self, snapshot_id=None, *, limit=50, offset=0):
        s, a, m = self._release(snapshot_id)
        repo = Path(__file__).resolve().parents[2]
        cfg = repo / "config/parks.json"
        handoff = repo / "docs/evidence/t13_park_context_handoff.json"
        expected = {
            x["path"]: x["sha256"]
            for x in json.loads(handoff.read_text()).get("owned_files", [])
        }.get("config/parks.json")
        if not cfg.is_file() or _sha(cfg) != expected:
            raise QueryError("verified T13 park configuration is unavailable")
        raw = json.loads(cfg.read_text())
        rows = raw.get("configurations", raw.get("parks", []))
        return self._result(
            rows,
            s,
            a,
            m,
            limit,
            offset,
            coverage={
                "status": "configuration_only" if rows else "unavailable",
                "missing": ["fitted park results"],
            },
        )

    def data_health(self, snapshot_id=None, *, limit=50, offset=0):
        s, a, m = self._release(snapshot_id)
        rows = []
        for kind, (path, manifest) in m.items():
            gaps = [
                g
                for g in a.get("source_gaps", [])
                if g.get("source_id") == manifest.get("source_id")
            ]
            rows.append(
                {
                    "dataset": kind,
                    "snapshot_id": manifest.get("snapshot_id"),
                    "status": "degraded" if gaps else "available",
                    "artifact_count": len(manifest.get("artifacts", [])),
                    "source_gaps": gaps,
                }
            )
        rows.extend(
            [
                {
                    "dataset": "tracking_reconciliation",
                    "status": "partial",
                    "matched_games": a.get("reconciliation", {}).get(
                        "tracking_matched_games"
                    ),
                    "unmatched_games": a.get("reconciliation", {}).get(
                        "tracking_unmatched_games"
                    ),
                    "reason": "canonical_and_savant_pa_counts_differ_or_are_absent",
                },
                {
                    "dataset": "identity_resolution",
                    "status": "partial",
                    "current_unresolved": a.get("quarantine", {}).get(
                        "current_unresolved_forecast_identities"
                    ),
                    "historical_unresolved": a.get("quarantine", {}).get(
                        "historical_unresolved_forecast_identities"
                    ),
                },
            ]
        )
        return self._result(
            rows,
            s,
            a,
            m,
            limit,
            offset,
            coverage={
                "status": "partial",
                "source_gap_count": len(a.get("source_gaps", [])),
                "tracking_unmatched_games": a.get("reconciliation", {}).get(
                    "tracking_unmatched_games"
                ),
            },
        )

    def resource(self, name, snapshot_id=None, *, limit=50, offset=0):
        if name == "parks":
            return self.parks(snapshot_id, limit=limit, offset=offset)
        if name in {"data-health", "data_health"}:
            return self.data_health(snapshot_id, limit=limit, offset=offset)
        raise QueryError("resource requires its dedicated endpoint")

    def export(
        self, resource, snapshot_id=None, *, fmt="json", limit=200, offset=0, **filters
    ):
        handlers = {
            "organizations": self.organizations,
            "players": self.players,
            "leaderboards": self.leaderboard,
            "splits": self.splits,
            "comparisons": self.comparisons,
            "parks": self.parks,
            "data-health": self.data_health,
        }
        if resource not in handlers or fmt not in {"json", "csv"}:
            raise QueryError("unsupported export resource or format")
        result = handlers[resource](
            snapshot_id=snapshot_id, limit=limit, offset=offset, **filters
        )
        if fmt == "json":
            return "application/json", json.dumps(
                result, default=_jsonable, sort_keys=True
            )
        out = io.StringIO()
        out.write(
            "# metadata="
            + json.dumps(
                {"metadata": result["metadata"], "pagination": result["pagination"]},
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        )
        rows = result["data"]
        fields = sorted({k for r in rows for k in r})
        w = csv.DictWriter(out, fieldnames=fields)
        if rows:
            w.writeheader()
            w.writerows(
                {
                    k: (
                        json.dumps(v, sort_keys=True)
                        if isinstance(v, (dict, list))
                        else v
                    )
                    for k, v in r.items()
                }
                for r in rows
            )
        return "text/csv", out.getvalue()
