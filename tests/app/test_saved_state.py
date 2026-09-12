from pathlib import Path

from baseball_app.streamlit_app import load_watchlist, save_watchlist, watchlist_path


def test_watchlist_is_local_analyst_state_and_does_not_touch_publications(tmp_path):
    save_watchlist(tmp_path, {"person_id": "person-1", "display_name": "Player One"})
    save_watchlist(tmp_path, {"person_id": "person-1", "display_name": "Player One Updated"})
    assert watchlist_path(tmp_path) == tmp_path / "analyst-state/watchlist.json"
    assert load_watchlist(tmp_path) == [{"person_id": "person-1", "display_name": "Player One Updated"}]
    assert not (tmp_path / "publications").exists()
