"""
Tests for scripts/preflight.py: it reads only, and tells an old bridge from a current one by its routes.
"""

import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "scripts" / "preflight.py"


@pytest.fixture(scope="module")
def preflight():
    spec = importlib.util.spec_from_file_location("preflight", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_bridge(routes, calls):
    def http(url, api_key="", timeout=4.0, method="GET"):
        calls.append((method, url))
        path = "/" + url.split("//", 1)[1].split("/", 1)[1]
        if path in routes:
            return 200, routes[path], None
        return (405 if path in ("/motion/timeline", "/sync/chirp") and "new" in routes else 404), None, None

    return http


HEALTH = {"naoqi_connected": True, "version": "0.8.0", "naoqi": "2.5.10.7", "uptime": 30}
STATUS = {"battery": 90, "charging": False, "halted": False}


def test_current_bridge_passes_and_only_gets(preflight, monkeypatch):
    calls = []
    sensors = {"stops": 0, "sonar": {"front": 2.4}, "sonar_ok": True, "people_ok": True}
    routes = {"/health": HEALTH, "/status": STATUS, "/sensors": sensors, "new": True}
    monkeypatch.setattr(preflight, "http", fake_bridge(routes, calls))
    monkeypatch.setattr(preflight.time, "sleep", lambda s: None)
    r = preflight.Report()
    preflight.check_bridge(r, "http://robot:8888", "", 3)
    assert r.failed == 0 and r.warned == 0
    assert {m for m, _ in calls} == {"GET"}


def test_old_bridge_and_close_sonar_are_flagged(preflight, monkeypatch, capsys):
    sensors = {"sonar": {"front": 0.7}, "sonar_ok": True, "people_ok": True}
    routes = {"/health": HEALTH, "/status": STATUS, "/sensors": sensors}
    monkeypatch.setattr(preflight, "http", fake_bridge(routes, []))
    monkeypatch.setattr(preflight.time, "sleep", lambda s: None)
    r = preflight.Report()
    preflight.check_bridge(r, "http://robot:8888", "", 3)
    out = capsys.readouterr().out
    assert r.failed == 3  # stops, timeline, chirp
    assert "run deploy.py" in out and "follow-me will end 'blocked'" in out


def test_pairs(preflight):
    assert preflight.pairs("nimble=nimble-2k, clef-flash=clef-flash-4k") == {
        "nimble": "nimble-2k",
        "clef-flash": "clef-flash-4k",
    }
    assert preflight.pairs("") == {}
