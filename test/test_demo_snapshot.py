"""Static demo snapshot: Anki/package data must be mocked so the public page never shows errors."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402

ERR = {"error": "AnkiConnect unreachable — is Anki open?"}


def _captured(years):
    return {
        "today": dict(ERR),
        "total_time": dict(ERR),
        "stats": {str(y): dict(ERR) for y in years},
    }


def test_unreachable_anki_is_replaced_with_mock_data():
    years = [2026, 2025]
    data = server._fill_demo_mocks(_captured(years), years)

    assert "error" not in data["today"]
    assert data["today"]["total_cards"] > 0
    assert data["total_time"]["total_hours"] > 0
    for y in years:
        hm = data["stats"][str(y)]["heatmap"]
        assert hm and all(day.startswith(str(y)) for day in hm)


def test_mock_heatmap_never_runs_into_the_future():
    from datetime import date
    y = date.today().year
    hm = server._fill_demo_mocks(_captured([y]), [y])["stats"][str(y)]["heatmap"]
    assert max(hm) <= date.today().isoformat()


def test_real_anki_data_is_kept():
    years = [2026]
    real = {
        "today": {"total_cards": 7},
        "total_time": {"total_hours": 1.5, "deck": "x"},
        "stats": {"2026": {"heatmap": {"2026-01-01": 3}}},
    }
    data = server._fill_demo_mocks(real, years)
    assert data["today"] == {"total_cards": 7}
    assert data["total_time"]["total_hours"] == 1.5
    assert data["stats"]["2026"]["heatmap"] == {"2026-01-01": 3}


def test_packages_are_always_fake():
    data = server._fill_demo_mocks(_captured([2026]), [2026])
    pkgs = data["packages"]["packages"]
    assert pkgs and data["packages"]["live"] is True
    assert all(p["tracking_number"].startswith("9400") for p in pkgs)


def test_shim_serves_packages_and_swallows_deletes():
    assert "'/api/packages'" in server.DEMO_SHIM
    assert "method !== 'GET'" in server.DEMO_SHIM
