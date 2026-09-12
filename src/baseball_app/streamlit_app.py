"""Local Streamlit explorer over the snapshot-pinned analysis read service."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

import streamlit as st

from baseball_app.read_service import AnalysisReadService, QueryError, SnapshotUnavailable

DEFAULT_ROOT = "var/mlb-platform"
WATCHLIST_DIRECTORY = "analyst-state"
PAGE_SIZE = {"leaderboards": 50, "players": 100, "affiliates": 100, "parks": 100}


def platform_root() -> Path:
    return Path(os.environ.get("BASEBALL_APP_ROOT", DEFAULT_ROOT)).resolve(strict=False)


@st.cache_resource(show_spinner=False)
def read_service(root: str) -> AnalysisReadService:
    return AnalysisReadService(root)


def watchlist_path(root: Path) -> Path:
    return root / WATCHLIST_DIRECTORY / "watchlist.json"


def load_watchlist(root: Path) -> list[dict[str, str]]:
    try:
        value = json.loads(watchlist_path(root).read_text())
    except (OSError, json.JSONDecodeError):
        return []
    return value if isinstance(value, list) else []


def save_watchlist(root: Path, person: dict[str, Any]) -> None:
    person_id, name = person.get("person_id"), person.get("display_name")
    if not isinstance(person_id, str) or not isinstance(name, str):
        return
    saved = [row for row in load_watchlist(root) if row.get("person_id") != person_id]
    saved.append({"person_id": person_id, "display_name": name})
    path = watchlist_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(saved, indent=2, sort_keys=True) + "\n")


def open_dossier(person_id: str) -> None:
    """Navigate before widget creation on the next Streamlit rerun."""
    st.session_state["dossier_person_id"] = person_id
    st.session_state["workspace_page"] = "Player dossiers"


def response_or_state(action: Callable[[], dict[str, Any]]) -> dict[str, Any] | None:
    try:
        return action()
    except SnapshotUnavailable as error:
        st.warning(f"Snapshot unavailable: {error.requested}. Choose an accepted snapshot.")
    except QueryError as error:
        st.info(f"This filter is unsupported for the loaded snapshot: {error}")
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        st.warning("The selected snapshot is missing or unreadable. Choose another accepted snapshot.")
    return None


def _window(value: Any) -> str:
    return " to ".join(str(item) for item in value) if isinstance(value, list) and value else "unavailable"


def context_badges(result: dict[str, Any]) -> None:
    metadata = result["metadata"]
    snapshot = metadata["snapshot"]
    window = metadata.get("data_window", {})
    st.caption(
        f"Observed data — MLB: {_window(window.get('mlb_window'))}; "
        f"MiLB: {_window(window.get('milb_window'))}; target season: "
        f"{window.get('target_season', 'unavailable')}."
    )
    st.caption(
        f"Release — loaded snapshot: {snapshot['id']}; published: "
        f"{snapshot.get('published_at') or 'unavailable'}; evidence frozen: "
        f"{metadata.get('evidence_frozen_at') or 'unavailable'}."
    )
    coverage = metadata.get("coverage", {})
    status = coverage.get("status", "unavailable")
    sources = metadata.get("source", [])
    st.caption(
        f"Coverage: {status}. Sources: "
        + (", ".join(str(item.get("kind")) for item in sources) or "unavailable")
    )
    if status in {"stale", "unavailable", "structurally_unavailable"}:
        st.warning(f"Coverage state: {status}. {coverage.get('reason') or 'No further detail is recorded.'}")


def sample_badge(rows: list[dict[str, Any]], total: int) -> None:
    observed = sum(int(row.get("sample", {}).get("observed_games") or 0) for row in rows)
    st.caption(
        f"Rows in matching result: {total}; displayed sample: "
        f"{observed} player-game observations (summed across players)."
    )


def with_player_names(
    rows: list[dict[str, Any]], people: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Add verified names from the same pinned response scope without replacing IDs."""
    names = {row["person_id"]: row.get("display_name") for row in people}
    return [
        {"player": names.get(row.get("person_id"), "Name unavailable"), **row}
        for row in rows
    ]


@st.cache_data(show_spinner=False)
def pinned_player_names(root: str, snapshot_id: str, person_ids: tuple[str, ...]) -> dict[str, str]:
    """Resolve names with one checksum-verified read of the same immutable release."""
    service = AnalysisReadService(root)
    _, _, manifests = service._release(snapshot_id)
    requested = set(person_ids)
    return {
        person["person_id"]: person["display_name"]
        for person in service._json(manifests, "people.json")
        if person["person_id"] in requested
    }


def page_badge(result: dict[str, Any]) -> None:
    page = result["pagination"]
    start = page["offset"] + 1 if page["total"] else 0
    end = page["offset"] + len(result["data"])
    st.caption(
        f"Showing rows {start}–{end} of {page['total']}. The CSV contains these same "
        "row identities and canonical fields; player names shown in the UI are presentation-only."
    )


def sortable_table(rows: list[dict[str, Any]], *, empty: str) -> None:
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.info(empty)


def export_button(
    service: AnalysisReadService,
    resource: str,
    snapshot_id: str,
    *,
    result: dict[str, Any],
    **filters: Any,
) -> None:
    page = result["pagination"]
    try:
        _, content = service.export(
            resource, snapshot_id, fmt="csv", limit=page["limit"], offset=page["offset"], **filters
        )
    except QueryError as error:
        st.info(f"Matching export is unavailable: {error}")
        return
    st.download_button(
        f"Export displayed {resource} rows — canonical IDs (CSV)",
        data=content,
        file_name=f"{resource}-{snapshot_id}-offset-{page['offset']}.csv",
        mime="text/csv",
    )


def sidebar(service: AnalysisReadService) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    current = response_or_state(lambda: service.organizations(None, limit=200))
    if not current:
        return None
    current_id = str(current["metadata"]["snapshot"]["id"])
    accepted = [row for row in service.available_snapshots() if row.get("status") == "accepted"]
    ids = [current_id] + [str(row["snapshot_id"]) for row in accepted if str(row["snapshot_id"]) != current_id]
    labels = [f"CURRENT — {current_id}"] + [f"Pinned — {value}" for value in ids[1:]]
    selected_label = st.sidebar.selectbox("Snapshot", labels, key="snapshot_choice")
    selected = ids[labels.index(selected_label)]
    orgs = current if selected == current_id else response_or_state(lambda: service.organizations(selected, limit=200))
    if not orgs or not orgs["data"]:
        st.error("No organizations are available in this accepted snapshot.")
        return None
    organizations = orgs["data"]
    default = next((i for i, row in enumerate(organizations) if row.get("name") == "Texas Rangers"), 0)
    names = [str(row["name"]) for row in organizations]
    organization = organizations[
        names.index(st.sidebar.selectbox("Organization", names, index=default, key="organization"))
    ]
    affiliates = response_or_state(
        lambda: service.affiliates(organization["organization_id"], selected, limit=200)
    )
    if not affiliates:
        return None
    all_teams = [row["team"] for row in affiliates["data"] if row.get("team")]
    levels = list(dict.fromkeys(team["level_id"] for team in all_teams))
    level = st.sidebar.selectbox("Level", levels, key="level")
    teams = [team for team in all_teams if team.get("level_id") == level]
    if not teams:
        st.info("No affiliate is available for this organization and level.")
        return None
    team_labels = [f"{team['name']} ({team['level_id']})" for team in teams]
    team = teams[
        team_labels.index(st.sidebar.selectbox("Team / affiliate", team_labels, key="team"))
    ]
    st.sidebar.caption("Every analysis page uses this explicitly pinned organization, team, and level scope.")
    return selected, {
        "organization": organization,
        "level": level,
        "team": team,
        "team_id": team["team_id"],
    }, orgs


def league_page(service: AnalysisReadService, snapshot_id: str, filters: dict[str, Any]) -> None:
    st.header("League overview")
    st.caption(f"Scope: {filters['team']['name']} · {filters['level']} · observed batting results.")
    result = response_or_state(
        lambda: service.leaderboard(
            "home_runs", snapshot_id, level=filters["level"], team_id=filters["team_id"],
            limit=PAGE_SIZE["leaderboards"],
        )
    )
    if not result:
        return
    rows = result["data"]
    names = pinned_player_names(
        str(service.root), snapshot_id, tuple(row["person_id"] for row in rows)
    )
    display_rows = with_player_names(
        rows,
        [{"person_id": person_id, "display_name": name} for person_id, name in names.items()],
    )
    sample_badge(rows, result["pagination"]["total"])
    page_badge(result)
    sortable_table(display_rows, empty="No leaderboard rows match this team and level in the observed window.")
    supported = [row for row in display_rows if isinstance(row.get("value"), (int, float))]
    if supported:
        st.bar_chart({row["player"]: row["value"] for row in supported[:15]})
    else:
        st.info("A distribution is unavailable because no displayed row has an observed numeric value.")
    export_button(
        service, "leaderboards", snapshot_id, result=result, metric="home_runs",
        level=filters["level"], team_id=filters["team_id"], season=None,
        discipline="batting", historical=False,
    )


def organization_page(service: AnalysisReadService, snapshot_id: str, filters: dict[str, Any]) -> None:
    organization, team = filters["organization"], filters["team"]
    st.header(f"{organization['name']} organization")
    result = response_or_state(
        lambda: service.affiliates(
            organization["organization_id"], snapshot_id, limit=PAGE_SIZE["affiliates"]
        )
    )
    if not result:
        return
    rows = [
        row for row in result["data"]
        if row.get("level_id") == filters["level"] and row.get("team_id") == filters["team_id"]
    ]
    st.caption(f"Scope: {team['name']} · {filters['level']}. Showing {len(rows)} matching affiliate row.")
    sortable_table(rows, empty="No affiliate matches the selected organization, team, and level.")
    players = response_or_state(
        lambda: service.players(
            None, snapshot_id, team_id=filters["team_id"],
            organization_id=organization["organization_id"], level=filters["level"],
            limit=PAGE_SIZE["players"],
        )
    )
    if not players:
        return
    st.subheader("Affiliate players")
    page_badge(players)
    sortable_table(players["data"], empty="No rostered players match this affiliate and level.")
    export_button(
        service, "players", snapshot_id, result=players, team_id=filters["team_id"],
        organization_id=organization["organization_id"], level=filters["level"],
    )
    if players["data"]:
        labels = [f"{row['display_name']} ({row['person_id']})" for row in players["data"]]
        chosen = players["data"][
            labels.index(st.selectbox("Affiliate player", labels, key="affiliate_player"))
        ]
        st.button(
            "Open selected player dossier",
            on_click=open_dossier,
            args=(chosen["person_id"],),
        )


def player_page(service: AnalysisReadService, root: Path, snapshot_id: str, filters: dict[str, Any]) -> None:
    st.header("Player dossiers")
    linked_id = st.session_state.get("dossier_person_id")
    query = st.text_input("Search player name", key="player_search", placeholder="e.g., Seager")
    if linked_id:
        result = response_or_state(
            lambda: service.players(
                None, snapshot_id, team_id=filters["team_id"],
                organization_id=filters["organization"]["organization_id"],
                level=filters["level"], limit=PAGE_SIZE["players"],
            )
        )
        rows = [row for row in (result or {}).get("data", []) if row.get("person_id") == linked_id]
    elif query.strip():
        result = response_or_state(
            lambda: service.players(
                query, snapshot_id, team_id=filters["team_id"],
                organization_id=filters["organization"]["organization_id"],
                level=filters["level"], limit=PAGE_SIZE["players"],
            )
        )
        rows = (result or {}).get("data", [])
    else:
        st.info("Search by player name or open a player from the affiliate page. No demo player is substituted.")
        return
    if not result:
        return
    if linked_id:
        st.caption(f"Showing {len(rows)} specifically linked player row.")
    else:
        page_badge(result)
    sortable_table(rows, empty="No player matches the current organization, team, level, and search.")
    if not rows:
        return
    labels = [f"{row['display_name']} ({row['person_id']})" for row in rows]
    player = rows[labels.index(st.selectbox("Player", labels, key="dossier_player"))]
    st.subheader(f"Dossier: {player['display_name']}")
    if st.button("Save to local watchlist"):
        save_watchlist(root, player)
        st.success("Saved to local analyst state; canonical observations were unchanged.")
    timeline = response_or_state(lambda: service.timeline(player["person_id"], snapshot_id, limit=100))
    if timeline:
        st.subheader("Organization and affiliate timeline")
        sortable_table(timeline["data"], empty="No roster timeline is available for this player.")
    splits = response_or_state(
        lambda: service.splits(
            player["person_id"], snapshot_id, team_id=filters["team_id"],
            level=filters["level"], limit=1,
        )
    )
    if splits and splits["data"]:
        row = splits["data"][0]
        st.subheader("Observed results")
        st.json({"counts": row["counts"], "rates": row["rates"], "coverage": row["coverage"]})
        if row["coverage"].get("status") != "complete":
            st.info(
                f"Observed result coverage: {row['coverage'].get('status')}. "
                f"{row['coverage'].get('reason') or ''}"
            )
    if not linked_id:
        export_button(
            service, "players", snapshot_id, result=result, query=query or None,
            team_id=filters["team_id"],
            organization_id=filters["organization"]["organization_id"], level=filters["level"],
        )


def comparison_page(service: AnalysisReadService, snapshot_id: str, filters: dict[str, Any]) -> None:
    st.header("Player comparisons")
    st.caption(f"Scope: {filters['team']['name']} · {filters['level']}.")
    candidates = response_or_state(
        lambda: service.players(
            None, snapshot_id, team_id=filters["team_id"],
            organization_id=filters["organization"]["organization_id"],
            level=filters["level"], limit=200,
        )
    )
    rows = (candidates or {}).get("data", [])
    if len(rows) < 2:
        st.info("At least two actual rostered players are required in this scope.")
        return
    labels = [f"{row['display_name']} ({row['person_id']})" for row in rows]
    selected_labels = st.multiselect("Players (two to ten)", labels, max_selections=10)
    selected = [rows[labels.index(label)] for label in selected_labels]
    if len(selected) < 2:
        st.info("Select two to ten actual rostered players to compare observed results.")
        return
    result = response_or_state(
        lambda: service.comparisons(
            [row["person_id"] for row in selected], snapshot_id,
            team_id=filters["team_id"], level=filters["level"], limit=10,
        )
    )
    if not result:
        return
    page_badge(result)
    sortable_table(
        with_player_names(result["data"], selected),
        empty="No comparison rows are available for these players.",
    )
    export_button(
        service, "comparisons", snapshot_id, result=result,
        person_ids=[row["person_id"] for row in selected],
        team_id=filters["team_id"], level=filters["level"],
    )


def park_page(service: AnalysisReadService, snapshot_id: str) -> None:
    st.header("Park analysis")
    st.info(
        "Scope: verified generic park configuration catalogue. Organization, team, "
        "and level filters do not apply to this catalogue."
    )
    result = response_or_state(lambda: service.parks(snapshot_id, limit=PAGE_SIZE["parks"]))
    if not result:
        return
    st.warning("Configuration only: this snapshot does not publish fitted or observed park effects.")
    page_badge(result)
    sortable_table(result["data"], empty="No verified park configuration is available in this snapshot.")
    export_button(service, "parks", snapshot_id, result=result)


def main() -> None:
    st.set_page_config(page_title="Baseball analysis explorer", layout="wide")
    st.title("Baseball analysis explorer")
    root = platform_root()
    service = read_service(str(root))
    selected = sidebar(service)
    if not selected:
        return
    snapshot_id, filters, context = selected
    context_badges(context)
    page = st.sidebar.radio(
        "Workspace",
        ["League overview", "Organization & affiliates", "Player dossiers",
         "Compare players", "Park analysis"],
        key="workspace_page",
    )
    if page == "League overview":
        league_page(service, snapshot_id, filters)
    elif page == "Organization & affiliates":
        organization_page(service, snapshot_id, filters)
    elif page == "Player dossiers":
        player_page(service, root, snapshot_id, filters)
    elif page == "Compare players":
        comparison_page(service, snapshot_id, filters)
    else:
        park_page(service, snapshot_id)


if __name__ == "__main__":
    main()
