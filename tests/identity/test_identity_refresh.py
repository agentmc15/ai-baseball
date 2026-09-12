from __future__ import annotations

from datetime import datetime, timezone

import pytest

from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import HttpResponse, OfflineError, PolicyTransport, SourcePolicies
from mlb_engine.statsapi_identity import (
    EventCategory,
    StatsApiIdentityClient,
    classify_transaction,
)


URL = "https://statsapi.mlb.com/api/v1/teams?sportId=1&season=2026&hydrate=venue%2Cleague%2Cdivision"


class FakeNetwork:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls = 0

    def request(self, method: str, url: str, *, headers: dict[str, str],
                timeout_seconds: float) -> HttpResponse:
        self.calls += 1
        return HttpResponse(200, {"etag": f'"revision-{self.calls}"'}, self.payload, url)


def _policies() -> SourcePolicies:
    return SourcePolicies({"sources": [{
        "id": "mlb_statsapi",
        "decision": {"enabled": True, "status": "admitted_baseline"},
        "access": {"runtime_network": True},
        "endpoints": [{
            "id": "sports_teams_schedule",
            "method": "GET",
            "url_template": "https://statsapi.mlb.com/api/v1/teams?{query}",
            "allowed_hosts": ["statsapi.mlb.com"],
            "policy": {
                "throttle": {"requests_per_second": 1000, "burst": 3},
                "retry": {"max_attempts": 1, "max_elapsed_seconds": 10,
                          "backoff_seconds": [], "honor_retry_after": True},
                "stop_on_status": [400, 401, 403, 404, 413, 429],
                "max_response_bytes": 1024,
                "redirects": {"mode": "deny", "max_redirects": 0, "allowed_hosts": []},
            },
        }],
    }]})


def _client(platform_root, network, *, offline=False, refresh=False, second=0):
    transport = PolicyTransport(
        _policies(), ImmutableRawStore(platform_root), network=network, offline=offline,
        now=lambda: datetime(2026, 9, 5, 1, 0, second, tzinfo=timezone.utc),
        sleep=lambda _: None,
    )
    return StatsApiIdentityClient(transport, {}, refresh=refresh)


def test_same_url_refresh_archives_changed_payload_and_offline_reuses_latest(platform_root) -> None:
    first_network = FakeNetwork(b'{"teams":[{"id":1}]}')
    first = _client(platform_root, first_network).fetch_teams(sport_id=1, season=2026)
    assert first.payload == first_network.payload
    assert first_network.calls == 1

    second_network = FakeNetwork(b'{"teams":[{"id":1},{"id":2}]}')
    refreshed = _client(platform_root, second_network, refresh=True, second=1).fetch_teams(
        sport_id=1, season=2026
    )
    assert refreshed.payload == second_network.payload
    assert refreshed.artifact.metadata_path != first.artifact.metadata_path
    assert second_network.calls == 1
    assert ImmutableRawStore(platform_root).read(first.artifact) == first_network.payload

    forbidden_network = FakeNetwork(b"must not be read")
    cached = _client(platform_root, forbidden_network, offline=True, second=2).fetch_teams(
        sport_id=1, season=2026
    )
    assert cached.payload == second_network.payload
    assert cached.from_cache
    assert forbidden_network.calls == 0


def test_offline_refresh_is_rejected_before_any_network_access(platform_root) -> None:
    network = FakeNetwork(b"must not be read")
    client = _client(platform_root, network, offline=True, refresh=True)
    with pytest.raises(OfflineError, match="offline mode"):
        client.fetch_teams(sport_id=1, season=2026)
    assert network.calls == 0


def test_specific_rehab_return_phrases_win_and_unrelated_assignment_stays_assignment() -> None:
    config = {"transaction_rules": [
        {"category": "rehab_assignment", "type_codes": [],
         "description_contains": ["rehab assignment"]},
        {"category": "rehab_return", "type_codes": [],
         "description_contains": ["returned from rehab", "rehab assignment ended"]},
        {"category": "assignment", "type_codes": ["ASG"], "description_contains": []},
    ]}
    assert classify_transaction(
        {"typeCode": "ASG", "description": "Returned from rehab assignment"}, config
    ) is EventCategory.REHAB_RETURN
    assert classify_transaction(
        {"typeCode": "SC", "description": "Rehab assignment ended"}, config
    ) is EventCategory.REHAB_RETURN
    assert classify_transaction(
        {"typeCode": "ASG", "typeDesc": "Assigned"}, config
    ) is EventCategory.ASSIGNMENT
    assert classify_transaction(
        {"typeCode": "SC", "typeDesc": "Status changed"}, config
    ) is EventCategory.UNKNOWN
