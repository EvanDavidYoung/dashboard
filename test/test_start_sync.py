"""The Tools-tab buttons that start things: Anki + AnkiLock, and the garden refresh."""

import subprocess
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402

LOCK_OK = (
    "[2026-11-05 10:00:00,000] INFO: AnkiLock Sync Triggered | Trigger: 'ankiweb_sync_finish'\n"
    "[2026-11-05 10:00:01,000] INFO: Goal verdict | met=False done=3 target=10 remaining=7 type=count valid=True\n"
    "[2026-11-05 10:00:02,000] INFO: Sync completed successfully | Trigger: 'ankiweb_sync_finish'\n"
)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "API_KEY", None)
    monkeypatch.setattr(server, "ANKILOCK_LOG", tmp_path / "ankilock.log")
    monkeypatch.setattr(server, "ANKILOCK_WAIT", 0.2)
    monkeypatch.setattr(server, "ANKI_START_TIMEOUT", 0.3)
    monkeypatch.setattr(server, "ANKI_START_INTERVAL", 0.01)
    return server.app.test_client()


def anki_up(monkeypatch, log):
    """Anki answers; syncing it makes AnkiLock write `log`."""
    monkeypatch.setattr(server, "anki_request", lambda action, **p: 6)

    def sync():
        with open(server.ANKILOCK_LOG, "a") as f:
            f.write(log)

    monkeypatch.setattr(server, "anki_sync", sync)


def test_running_anki_is_not_reopened(client, monkeypatch):
    anki_up(monkeypatch, LOCK_OK)
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: pytest.fail("reopened Anki"))

    body = client.post("/api/anki/start-sync").get_json()

    assert body["ok"] is True
    assert body["started"] is False


def test_closed_anki_is_opened_in_the_background_then_synced(client, monkeypatch):
    calls, opened = [], []

    def anki_request(action, **params):
        if not opened:
            raise requests.exceptions.ConnectionError()
        return 6

    def run(cmd, **kwargs):
        calls.append(cmd)
        opened.append(True)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(server, "anki_request", anki_request)
    monkeypatch.setattr(server.subprocess, "run", run)
    monkeypatch.setattr(server, "anki_sync",
                        lambda: server.ANKILOCK_LOG.write_text(LOCK_OK))

    body = client.post("/api/anki/start-sync").get_json()

    assert calls == [["open", "-g", "-a", "Anki"]]
    assert body["ok"] is True
    assert body["started"] is True


def test_anki_that_never_answers_is_an_error_and_never_syncs(client, monkeypatch):
    def down(action, **params):
        raise requests.exceptions.ConnectionError()

    monkeypatch.setattr(server, "anki_request", down)
    monkeypatch.setattr(server.subprocess, "run",
                        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0))
    monkeypatch.setattr(server, "anki_sync", lambda: pytest.fail("synced with Anki down"))

    res = client.post("/api/anki/start-sync")

    assert res.status_code == 500
    assert "Anki" in res.get_json()["error"]


def test_reports_ankilocks_goal_from_this_sync(client, monkeypatch):
    server_log = LOCK_OK.replace("done=3", "done=9")
    # An earlier sync's lines must not be read as this one's result.
    server.ANKILOCK_LOG.write_text(LOCK_OK)
    anki_up(monkeypatch, server_log)

    body = client.post("/api/anki/start-sync").get_json()

    assert body["ankilock"]["done"] == 9
    assert body["ankilock"]["target"] == 10
    assert body["ankilock"]["met"] is False


def test_silence_from_ankilock_fails_rather_than_claiming_it_synced(client, monkeypatch):
    server.ANKILOCK_LOG.write_text(LOCK_OK)  # old lines only; this sync adds none
    anki_up(monkeypatch, "")

    res = client.post("/api/anki/start-sync")

    assert res.status_code == 500
    assert "AnkiLock" in res.get_json()["error"]


def test_failed_anki_sync_is_reported(client, monkeypatch):
    monkeypatch.setattr(server, "anki_request", lambda action, **p: 6)

    def sync():
        raise RuntimeError("sync failed: no network")

    monkeypatch.setattr(server, "anki_sync", sync)

    res = client.post("/api/anki/start-sync")

    assert res.status_code == 500
    assert "no network" in res.get_json()["error"]


def test_garden_refresh_runs_the_pipeline_command_and_returns_its_output(client, monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        seen.update(cmd=cmd, cwd=kwargs["cwd"], env=kwargs["env"])
        return subprocess.CompletedProcess(cmd, 0, stdout="pulled 3\n", stderr="")

    monkeypatch.setenv("VIRTUAL_ENV", "/dashboard/.venv")
    monkeypatch.setattr(server.subprocess, "run", run)

    body = client.post("/api/garden/refresh").get_json()

    assert seen["cmd"][-2:] == ["pipeline", "refresh"]
    assert seen["cwd"] == server.GARDEN_PIPELINE_DIR
    assert "VIRTUAL_ENV" not in seen["env"]  # else uv complains about the dashboard's venv
    assert body == {"ok": True, "output": "pulled 3"}


def test_garden_refresh_failure_keeps_the_output(client, monkeypatch):
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 1, stdout="notes: started\n", stderr="Error: no credentials\n"))

    res = client.post("/api/garden/refresh")

    assert res.status_code == 500
    assert "no credentials" in res.get_json()["output"]
    assert "notes: started" in res.get_json()["output"]


def test_garden_refresh_needs_the_api_key(client, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "secret")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: pytest.fail("ran without a key"))

    assert client.post("/api/garden/refresh").status_code == 401
    assert client.post("/api/anki/start-sync").status_code == 401


def test_garden_stop_runs_the_pipeline_command(client, monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        seen.update(cmd=cmd, cwd=kwargs["cwd"])
        return subprocess.CompletedProcess(cmd, 0, stdout="notes (:8642): stopped\n", stderr="")

    monkeypatch.setattr(server.subprocess, "run", run)

    body = client.post("/api/garden/stop").get_json()

    assert seen["cmd"][-2:] == ["pipeline", "stop"]
    assert seen["cwd"] == server.GARDEN_PIPELINE_DIR
    assert body == {"ok": True, "output": "notes (:8642): stopped"}


def test_garden_stop_needs_the_api_key(client, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "secret")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: pytest.fail("ran without a key"))

    assert client.post("/api/garden/stop").status_code == 401


def test_garden_refresh_can_open_the_mock_data(client, monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(server.subprocess, "run", run)

    assert client.post("/api/garden/refresh?data=mock").status_code == 200
    assert seen["cmd"][-3:] == ["pipeline", "refresh", "--mock"]


def test_garden_refresh_refuses_an_unknown_dataset(client, monkeypatch):
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: pytest.fail("ran"))

    assert client.post("/api/garden/refresh?data=nonsense").status_code == 400


def test_garden_restart_runs_the_pipeline_command(client, monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        seen.update(cmd=cmd, cwd=kwargs["cwd"])
        return subprocess.CompletedProcess(cmd, 0, stdout="  notes: started at http://localhost:8642\n", stderr="")

    monkeypatch.setattr(server.subprocess, "run", run)

    body = client.post("/api/garden/restart").get_json()

    assert seen["cmd"][-2:] == ["pipeline", "restart"]
    assert seen["cwd"] == server.GARDEN_PIPELINE_DIR
    assert body == {"ok": True, "output": "notes: started at http://localhost:8642"}


def test_garden_restart_needs_the_api_key(client, monkeypatch):
    monkeypatch.setattr(server, "API_KEY", "secret")
    monkeypatch.setattr(server.subprocess, "run", lambda *a, **k: pytest.fail("ran without a key"))

    assert client.post("/api/garden/restart").status_code == 401
