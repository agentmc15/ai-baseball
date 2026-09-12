from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import pytest

from baseball_core.storage import ImmutableRawStore, RawArtifact, sha256_bytes
from baseball_core.transport import HttpResponse
from milb_engine.period_aggregates import (
    HITTING_PRIMITIVES,
    PITCHING_PRIMITIVES,
    PeriodAggregateClient,
    PeriodAggregateError,
    PeriodAggregatePage,
    PeriodAggregateQuery,
    VerifiedTeamEvidence,
    VerifiedTeamRef,
    normalize_period_aggregate_pages,
    persist_period_aggregate_collection,
    verify_team_catalog,
)


OVERLAY = Path("config/sources.t18.period_aggregates.v1.json")
OVERLAY_SHA = sha256_bytes(OVERLAY.read_bytes())


def query(*, group: str = "hitting", limit: int = 500) -> PeriodAggregateQuery:
    return PeriodAggregateQuery(
        team_id=451, sport_id=11, season=2025, group=group,
        start_date=date(2025, 4, 3), end_date=date(2025, 4, 3), page_limit=limit,
    )


def page_url(value: PeriodAggregateQuery, offset: int) -> str:
    parameters = {
        "stats": "byDateRange", "group": value.group, "season": value.season,
        "sportIds": value.sport_id, "teamId": value.team_id, "gameType": "R",
        "playerPool": "ALL", "limit": value.page_limit, "offset": offset,
        "startDate": value.start_date.isoformat(), "endDate": value.end_date.isoformat(),
    }
    return "https://statsapi.mlb.com/api/v1/stats?" + urlencode(parameters)


def artifact(payload: bytes, url: str, *, suffix: str = "page") -> RawArtifact:
    digest = sha256_bytes(payload)
    return RawArtifact(
        source_id="mlb_statsapi", payload_sha256=digest,
        payload_path=f"raw/mlb_statsapi/{digest}.bin.gz",
        metadata_path=f"raw/mlb_statsapi/{digest}.{suffix}.json",
        retrieved_at="2026-09-05T22:44:24Z", source_revision=f"sha256:{digest}",
        byte_count=len(payload), content_type="application/json", request_url=url,
    )


def team_evidence() -> VerifiedTeamEvidence:
    return VerifiedTeamEvidence(
        team_id=451, team_name="Iowa Cubs", sport_id=11, season=2025,
        catalog_artifact_sha256="a" * 64, catalog_metadata_path="raw/catalog.json",
        catalog_request_url="https://statsapi.mlb.com/api/v1/teams?sportId=11&season=2025",
        catalog_retrieved_at="2026-09-05T22:00:00Z",
    )


def hitting_stat(seed: int = 1) -> dict[str, int]:
    result = {name: 0 for name in HITTING_PRIMITIVES}
    result.update(gamesPlayed=1, plateAppearances=4, atBats=3, hits=seed,
                  doubles=min(seed, 1), totalBases=seed + min(seed, 1))
    return result


def pitching_stat(*, outs: int = 4) -> dict[str, int | str]:
    result: dict[str, int | str] = {name: 0 for name in PITCHING_PRIMITIVES}
    result.update(gamesPitched=1, gamesStarted=0, battersFaced=6, hits=1,
                  strikeOuts=2, outs=outs, outsPitched=outs,
                  inningsPitched=f"{outs // 3}.{outs % 3}")
    return result


def split(player_id: int, *, group: str = "hitting", team_id: int = 451,
          num_teams: int | None = 1, stat: dict | None = None) -> dict:
    row = {
        "season": "2025", "stat": stat or (hitting_stat() if group == "hitting" else pitching_stat()),
        "team": {"id": team_id, "name": "Iowa Cubs"},
        "player": {"id": player_id, "fullName": f"Player {player_id}"},
        "league": {"id": 117, "name": "International League"},
        "sport": {"id": 11, "name": "Triple-A"},
        "position": {"code": "1" if group == "pitching" else "8", "name": "Pitcher" if group == "pitching" else "Outfielder"},
    }
    if num_teams is not None:
        row["numTeams"] = num_teams
    return row


def raw_page(value: PeriodAggregateQuery, offset: int, rows: list[dict], total: int | None) -> PeriodAggregatePage:
    block = {
        "type": {"displayName": "byDateRange"}, "group": {"displayName": value.group},
        "splits": rows, "splitsTiedWithOffset": False, "splitsTiedWithLimit": False,
        "playerPool": "ALL",
    }
    if total is not None:
        block["totalSplits"] = total
    payload = json.dumps({"copyright": "fixture", "stats": [block]}).encode()
    return PeriodAggregatePage(offset, value.page_limit, payload, artifact(payload, page_url(value, offset)))


def normalized(value: PeriodAggregateQuery | None = None):
    value = value or query()
    return normalize_period_aggregate_pages(
        query=value, verified_team=team_evidence(),
        pages=[raw_page(value, 0, [split(10, group=value.group)], 1)],
        registry_overlay_sha256=OVERLAY_SHA,
    )


def authenticated_collection(root: Path):
    value = query()
    store = ImmutableRawStore(root)
    retrieved = datetime(2026, 9, 5, tzinfo=timezone.utc)
    catalog_payload = json.dumps({"teams": [{
        "id": 451, "name": "Iowa Cubs", "season": 2025, "sport": {"id": 11}
    }]}).encode()
    catalog = store.put(
        source_id="mlb_statsapi", payload=catalog_payload, retrieved_at=retrieved,
        source_revision="catalog-fixture",
        request_url="https://statsapi.mlb.com/api/v1/teams?sportId=11&season=2025",
        content_type="application/json",
    )
    verified = verify_team_catalog(
        store, value, VerifiedTeamRef(451, 11, 2025, catalog.payload_sha256, catalog.metadata_path)
    )
    synthetic = raw_page(value, 0, [split(10)], 1)
    raw = store.put(
        source_id="mlb_statsapi", payload=synthetic.payload, retrieved_at=retrieved,
        source_revision="period-fixture", request_url=synthetic.artifact.request_url,
        content_type="application/json",
    )
    return normalize_period_aggregate_pages(
        query=value, verified_team=verified,
        pages=[PeriodAggregatePage(0, value.page_limit, synthetic.payload, raw)],
        registry_overlay_sha256=OVERLAY_SHA,
    )


def test_query_is_exact_team_group_period_and_bounded():
    with pytest.raises(PeriodAggregateError, match="team and sport"):
        replace(query(), team_id=0)
    with pytest.raises(PeriodAggregateError, match="within the requested season"):
        replace(query(), start_date=date(2024, 12, 31))
    with pytest.raises(PeriodAggregateError, match="must be dates"):
        replace(query(), start_date=datetime(2025, 4, 3, 12, tzinfo=timezone.utc))
    with pytest.raises(PeriodAggregateError, match="page_limit"):
        replace(query(), page_limit=501)
    with pytest.raises(PeriodAggregateError, match="classification era"):
        replace(query(), sport_id=999)
    with pytest.raises(PeriodAggregateError, match="classification era"):
        replace(query(), sport_id=15)
    with pytest.raises(PeriodAggregateError, match="structurally unavailable"):
        PeriodAggregateQuery(451, 11, 2020, "hitting", date(2020, 4, 1), date(2020, 4, 30))
    historical = PeriodAggregateQuery(461, 15, 2010, "hitting", date(2010, 7, 1), date(2010, 7, 1))
    assert historical.sport_id == 15
    assert query().group == "hitting"


@pytest.mark.parametrize("attack, message", [
    ("base_hash", "base registry hash differs"),
    ("training_ready", "must remain acquisition-only"),
])
def test_overlay_pins_base_and_cannot_admit_training(tmp_path, attack, message):
    config = tmp_path / "project/config"
    config.mkdir(parents=True)
    base = Path("config/sources.yaml").read_bytes()
    (config / "sources.yaml").write_bytes(base)
    overlay = json.loads(OVERLAY.read_text())
    if attack == "base_hash":
        overlay["extends"]["sha256"] = "0" * 64
    else:
        overlay["admission"]["training_ready"] = True
    candidate = config / OVERLAY.name
    candidate.write_text(json.dumps(overlay))
    with pytest.raises(PeriodAggregateError, match=message):
        PeriodAggregateClient.create(root=tmp_path / "raw", overlay_path=candidate, offline=True)


def test_verified_team_ref_replays_raw_catalog_and_rejects_forgery(tmp_path):
    store = ImmutableRawStore(tmp_path)
    payload = json.dumps({"teams": [{
        "id": 451, "name": "Iowa Cubs", "season": 2025, "sport": {"id": 11}
    }]}).encode()
    raw = store.put(
        source_id="mlb_statsapi", payload=payload, retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        source_revision="fixture", request_url=(
            "https://statsapi.mlb.com/api/v1/teams?sportId=11&season=2025&hydrate=league%2Cvenue%2CparentOrg"
        ), content_type="application/json",
    )
    reference = VerifiedTeamRef(451, 11, 2025, raw.payload_sha256, raw.metadata_path)
    verified = verify_team_catalog(store, query(), reference)
    assert (verified.team_id, verified.team_name) == (451, "Iowa Cubs")
    with pytest.raises(PeriodAggregateError, match="hash differs"):
        verify_team_catalog(store, query(), replace(reference, catalog_artifact_sha256="b" * 64))
    with pytest.raises(PeriodAggregateError, match="does not match"):
        verify_team_catalog(store, query(), replace(reference, team_id=999))


def test_positive_hitting_rows_are_typed_and_manifest_never_claims_population_or_readiness():
    collection = normalized()
    row = collection.rows[0]
    assert row.count("plateAppearances") == 4
    assert row.pitching_outs is None
    assert {item.name for item in row.primitive_counts} == set(HITTING_PRIMITIVES)
    assert not ({"avg", "obp", "slg", "ops", "age"} & {item.name for item in row.primitive_counts})
    manifest = collection.manifest
    assert manifest.response_pagination_complete is True
    assert manifest.population_complete is False
    assert manifest.training_ready is False
    assert manifest.table == "player_period_batting"
    assert "player_game" not in manifest.output_namespace


def test_pitching_uses_integer_outs_and_checks_innings_notation():
    value = query(group="pitching")
    collection = normalized(value)
    row = collection.rows[0]
    assert row.pitching_outs == 4
    assert {item.name for item in row.primitive_counts} == set(PITCHING_PRIMITIVES)
    bad = pitching_stat(outs=4)
    bad["inningsPitched"] = "1.2"
    with pytest.raises(PeriodAggregateError, match="inningsPitched"):
        normalize_period_aggregate_pages(
            query=value, verified_team=team_evidence(),
            pages=[raw_page(value, 0, [split(10, group="pitching", stat=bad)], 1)],
            registry_overlay_sha256=OVERLAY_SHA,
        )


def test_explicit_null_primitive_is_preserved_as_missing_without_becoming_zero():
    value = query()
    stat = hitting_stat()
    stat["rbi"] = None
    collection = normalize_period_aggregate_pages(
        query=value, verified_team=team_evidence(),
        pages=[raw_page(value, 0, [split(10, stat=stat)], 1)],
        registry_overlay_sha256=OVERLAY_SHA,
    )
    assert collection.rows[0].count("rbi") is None
    assert collection.rows[0].missing_primitives == ("rbi",)


@pytest.mark.parametrize("mutation, message", [
    ("missing", "lack terminal"),
    ("offset", "missing, out of order"),
    ("total", "inconsistent totals"),
    ("duplicate", "repeats a player"),
])
def test_pagination_and_duplicate_fail_closed(mutation, message):
    value = query(limit=2)
    pages = [raw_page(value, 0, [split(10), split(11)], 3), raw_page(value, 2, [split(12)], 3)]
    if mutation == "missing":
        pages.pop()
    elif mutation == "offset":
        pages[1] = raw_page(value, 3, [split(12)], 3)
    elif mutation == "total":
        pages[1] = raw_page(value, 2, [split(12)], 4)
    else:
        pages[1] = raw_page(value, 2, [split(10)], 3)
    with pytest.raises(PeriodAggregateError, match=message):
        normalize_period_aggregate_pages(
            query=value, verified_team=team_evidence(), pages=pages,
            registry_overlay_sha256=OVERLAY_SHA,
        )


@pytest.mark.parametrize("attack, message", [
    ("global", "request scope differs"),
    ("wrong_team", "team or sport differs"),
    ("multi_team", "multi-team aggregate"),
    ("missing_primitive", "missing required primitive"),
    ("string_count", "nonnegative integer or null"),
])
def test_scope_and_primitive_attacks_reject(attack, message):
    value = query()
    row = split(10)
    page = raw_page(value, 0, [row], 1)
    if attack == "global":
        page = replace(page, artifact=replace(page.artifact, request_url=page.artifact.request_url.replace("&teamId=451", "")))
    elif attack == "wrong_team":
        row["team"]["id"] = 999
        page = raw_page(value, 0, [row], 1)
    elif attack == "multi_team":
        row["numTeams"] = 2
        page = raw_page(value, 0, [row], 1)
    elif attack == "missing_primitive":
        del row["stat"]["plateAppearances"]
        page = raw_page(value, 0, [row], 1)
    else:
        row["stat"]["hits"] = "1"
        page = raw_page(value, 0, [row], 1)
    with pytest.raises(PeriodAggregateError, match=message):
        normalize_period_aggregate_pages(
            query=value, verified_team=team_evidence(), pages=[page],
            registry_overlay_sha256=OVERLAY_SHA,
        )


def test_payload_hash_tampering_rejects_even_when_json_is_valid():
    value = query()
    page = raw_page(value, 0, [split(10)], 1)
    tampered = page.payload.replace(b"Player 10", b"Player XX")
    with pytest.raises(PeriodAggregateError, match="do not match immutable raw metadata"):
        normalize_period_aggregate_pages(
            query=value, verified_team=team_evidence(), pages=[replace(page, payload=tampered)],
            registry_overlay_sha256=OVERLAY_SHA,
        )


def test_empty_page_is_source_empty_only():
    value = query()
    collection = normalize_period_aggregate_pages(
        query=value, verified_team=team_evidence(), pages=[raw_page(value, 0, [], None)],
        registry_overlay_sha256=OVERLAY_SHA,
    )
    assert collection.rows == ()
    assert collection.manifest.source_empty is True
    assert collection.manifest.population_complete is False
    assert collection.manifest.source_total_splits is None
    assert "does not prove no activity" in collection.manifest.completeness_statement


def test_persistence_is_content_addressed_idempotent_and_immutable(tmp_path):
    collection = authenticated_collection(tmp_path)
    first = persist_period_aggregate_collection(tmp_path, collection)
    second = persist_period_aggregate_collection(tmp_path, collection)
    assert first == second
    assert first.manifest_path.startswith("milb-period-aggregates/v1/")
    manifest = json.loads((tmp_path / first.manifest_path).read_text())
    assert manifest["training_ready"] is False
    assert manifest["artifacts"][0]["sha256"] == first.rows_sha256
    (tmp_path / first.rows_path).write_text("tampered")
    with pytest.raises(PeriodAggregateError, match="different bytes"):
        persist_period_aggregate_collection(tmp_path, collection)


def test_persistence_replays_raw_evidence_and_rejects_rehashed_semantic_claims(tmp_path):
    collection = authenticated_collection(tmp_path)
    row = collection.rows[0]
    changed_counts = tuple(
        replace(item, value=999) if item.name == "hits" else item
        for item in row.primitive_counts
    )
    forged_counts = replace(collection, rows=(replace(row, primitive_counts=changed_counts),))
    with pytest.raises(PeriodAggregateError, match="differs from authenticated raw replay"):
        persist_period_aggregate_collection(tmp_path, forged_counts)
    forged_readiness = replace(collection, manifest=replace(collection.manifest, training_ready=True))
    with pytest.raises(PeriodAggregateError, match="differs from authenticated raw replay"):
        persist_period_aggregate_collection(tmp_path, forged_readiness)


class QueueNetwork:
    def __init__(self, payloads: list[bytes]):
        self.payloads = payloads
        self.urls: list[str] = []

    def request(self, method, url, *, headers, timeout_seconds):
        self.urls.append(url)
        payload = self.payloads.pop(0)
        return HttpResponse(200, {"content-type": "application/json", "content-length": str(len(payload))}, payload, url)


def test_client_authenticates_catalog_and_fetches_until_exact_total(tmp_path):
    store = ImmutableRawStore(tmp_path)
    catalog_payload = json.dumps({"teams": [{
        "id": 451, "name": "Iowa Cubs", "season": 2025, "sport": {"id": 11}
    }]}).encode()
    catalog = store.put(
        source_id="mlb_statsapi", payload=catalog_payload,
        retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc), source_revision="fixture",
        request_url="https://statsapi.mlb.com/api/v1/teams?sportId=11&season=2025",
        content_type="application/json",
    )
    value = query(limit=2)
    payloads = [raw_page(value, 0, [split(10), split(11)], 3).payload,
                raw_page(value, 2, [split(12)], 3).payload]
    client = PeriodAggregateClient.create(root=tmp_path, overlay_path=OVERLAY)
    network = QueueNetwork(payloads)
    client.transport.network = network
    collection = client.collect(value, VerifiedTeamRef(451, 11, 2025, catalog.payload_sha256, catalog.metadata_path))
    assert [row.player_id for row in collection.rows] == [10, 11, 12]
    assert len(network.urls) == 2
    assert all("teamId=451" in url and "stats=byDateRange" in url for url in network.urls)
    assert collection.manifest.requested_offsets == (0, 2)
