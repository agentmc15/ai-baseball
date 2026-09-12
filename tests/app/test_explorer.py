import csv
import io
from pathlib import Path

from streamlit.testing.v1 import AppTest

from baseball_app.read_service import AnalysisReadService


ROOT = Path(__file__).parents[2] / "var/mlb-platform"
APP = Path(__file__).parents[2] / "src/baseball_app/streamlit_app.py"
CURRENT_ID = "data-pilot-2026-09-05-86a856ec09ee"


def run_app(monkeypatch, root=ROOT):
    monkeypatch.setenv("BASEBALL_APP_ROOT", str(root))
    return AppTest.from_file(APP).run()


def select_white_sox_charlotte(at):
    at.sidebar.selectbox[1].set_value("Chicago White Sox").run()
    at.sidebar.selectbox[2].set_value("AAA").run()
    assert at.sidebar.selectbox[3].value == "Charlotte Knights (AAA)"
    return at


def captions(at):
    return " ".join(item.value for item in at.caption)


def test_current_default_real_levels_and_observed_window(monkeypatch):
    at = run_app(monkeypatch)
    assert not at.exception
    assert at.sidebar.selectbox[0].value == f"CURRENT — {CURRENT_ID}"
    assert at.sidebar.selectbox[1].value == "Texas Rangers"
    assert at.sidebar.selectbox[2].options == ["MLB", "AAA", "AA", "High-A", "Single-A", "Rookie"]
    text = captions(at)
    assert "Observed data — MLB: 2025-07-07 to 2025-07-13" in text
    assert "MiLB: 2025-07-10 to 2025-07-10" in text
    assert "published: 2026-09-05" in text
    assert "evidence frozen: 2026-09-05" in text
    assert "player-game observations (summed across players)" in text
    assert "player" in at.dataframe[0].value.columns
    assert not at.dataframe[0].value["player"].str.startswith("person-").any()
    assert "Name unavailable" not in at.dataframe[0].value["player"].tolist()


def test_white_sox_charlotte_drills_to_specific_real_player(monkeypatch):
    at = select_white_sox_charlotte(run_app(monkeypatch))
    at.sidebar.radio[0].set_value("Organization & affiliates").run()
    assert len(at.dataframe) == 2
    affiliate_rows = at.dataframe[0].value
    assert affiliate_rows["team_id"].tolist() == ["team-817993ae-dd36-5905-81f3-8c87ca01dba6"]
    assert affiliate_rows["level_id"].tolist() == ["AAA"]
    bryan = next(value for value in at.selectbox[0].options if value.startswith("Bryan Ramos "))
    at.selectbox[0].set_value(bryan).run()
    at.button[0].click().run()
    assert not at.exception
    assert at.sidebar.radio[0].value == "Player dossiers"
    assert "Dossier: Bryan Ramos" in [item.value for item in at.subheader]
    assert any("Observed result coverage:" in item.value for item in at.info)


def test_actual_two_player_comparison_and_config_only_parks(monkeypatch):
    at = run_app(monkeypatch)
    at.sidebar.radio[0].set_value("Compare players").run()
    selected = at.multiselect[0].options[:2]
    at.multiselect[0].set_value(selected).run()
    assert not at.exception
    comparison = at.dataframe[0].value
    assert comparison["person_id"].tolist() == [
        value.rsplit("(", 1)[1].rstrip(")") for value in selected
    ]
    assert all(isinstance(value, dict) for value in comparison["counts"])
    assert comparison["player"].tolist() == [value.rsplit(" (", 1)[0] for value in selected]
    at.sidebar.radio[0].set_value("Park analysis").run()
    assert not at.exception
    assert any("Configuration only" in item.value for item in at.warning)
    assert any("filters do not apply" in item.value for item in at.info)
    assert "configuration_id" in at.dataframe[0].value.columns


def test_csv_is_exact_displayed_page_and_labels_pagination(monkeypatch):
    at = run_app(monkeypatch)
    shown = at.dataframe[0].value
    assert any("same row identities and canonical fields" in item.value for item in at.caption)
    assert len(at.get("download_button")) == 1
    service = AnalysisReadService(ROOT)
    team_id = "team-ddcb9cc1-0d10-5cb1-a46a-40019c6e53c4"
    result = service.leaderboard("home_runs", CURRENT_ID, level="MLB", team_id=team_id, limit=50)
    _, content = service.export(
        "leaderboards", CURRENT_ID, fmt="csv", limit=50, offset=0,
        metric="home_runs", level="MLB", team_id=team_id,
        season=None, discipline="batting", historical=False,
    )
    csv_body = "\n".join(line for line in content.splitlines() if not line.startswith("# metadata="))
    exported = list(csv.DictReader(io.StringIO(csv_body)))
    assert len(exported) == len(result["data"]) == len(shown)
    assert [row["person_id"] for row in exported] == shown["person_id"].tolist()


def test_no_data_and_missing_publication_are_graceful(monkeypatch, tmp_path):
    at = run_app(monkeypatch)
    at.sidebar.radio[0].set_value("Player dossiers").run()
    at.text_input[0].set_value("No Such Published Player").run()
    assert not at.exception
    assert any("No player matches" in item.value for item in at.info)
    empty = tmp_path / "empty"
    (empty / "publications/phase02/releases").mkdir(parents=True)
    unavailable = run_app(monkeypatch, empty)
    assert not unavailable.exception
    assert any("Snapshot unavailable" in item.value for item in unavailable.warning)


def test_snapshot_and_scope_change_propagate_to_every_page(monkeypatch):
    at = select_white_sox_charlotte(run_app(monkeypatch))
    pinned = next(value for value in at.sidebar.selectbox[0].options if "a57d2e2f9b27" in value)
    at.sidebar.selectbox[0].set_value(pinned).run()
    for page in ["League overview", "Organization & affiliates", "Player dossiers", "Compare players", "Park analysis"]:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception
        assert "data-pilot-2026-09-05-a57d2e2f9b27" in captions(at)
        if page in {"League overview", "Organization & affiliates", "Compare players"}:
            assert "Charlotte Knights · AAA" in captions(at)


def test_stale_and_unsupported_states_render_without_fabrication():
    script = """
import streamlit as st
from baseball_app.streamlit_app import context_badges, response_or_state
from baseball_app.read_service import QueryError
context_badges({"metadata": {
    "snapshot": {"id": "snapshot-test", "published_at": "2026-09-05T00:00:00Z"},
    "evidence_frozen_at": "2026-09-04T00:00:00Z",
    "data_window": {"mlb_window": ["2025-01-01", "2025-01-02"], "target_season": 2025},
    "coverage": {"status": "stale", "reason": "recorded stale fixture"},
    "source": [],
}})
response_or_state(lambda: (_ for _ in ()).throw(QueryError("unsupported fixture")))
"""
    at = AppTest.from_string(script).run()
    assert not at.exception
    assert any("Coverage state: stale" in item.value for item in at.warning)
    assert any("unsupported fixture" in item.value for item in at.info)
