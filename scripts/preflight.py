#!/usr/bin/env python3
"""
Before a robot session: is everything in place? Reads only; nothing moves, speaks, lights up or is stored.

    python scripts/preflight.py                 # the robot, the lab machines and this host, from .env
    python scripts/preflight.py --bridge http://127.0.0.1:8899 --no-ssh   # against the virtual Pepper

Settings come from .env, and the environment overrides them, as for main.py. Each line is OK, WARN or FAIL; the
exit status is 1 if anything failed. Keys and tokens are only checked for being set, never printed.

What it checks:
- the bridge: /health, /status (battery, charging, halted), and over SSH whether the code on the robot is this
  checkout's (the version string cannot tell: 0.8.0 has had several bridges under it);
- the bridge's newer features, by route: ``stops`` in /sensors (follow-me, 2026-12-05), /motion/timeline (dances,
  #40), /sync/chirp (#39); a GET on a POST-only route answers 405 when it exists and 404 when it does not;
- the front sonar with the floor clear, a few readings: follow-me drives only with more than 0.8 m free ahead;
- Alien3: the decision servers and their models, the voice-ID and second-pass server;
- this host: the speech model, Choregraphe's timelines (ANIMATION_LIBRARY), who is enrolled (MEMORY_DIR, counts
  only), free disk for the session folder, and which switches are on.
"""

import argparse
import json
import os
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(ROOT, ".env"))  # the environment wins, as for main.py
except ImportError:
    pass

SWITCHES = (
    "VOICE_INPUT",
    "PEPPER_AWARENESS",
    "SOUND_DIRECTION",
    "BEAMFORM",
    "RECORD_MICROPHONES",
    "RECORD_CAMERA",
    "WATCH_ROOM",
    "VOICE_GLANCES",
    "SCENE_NOTES",
    "VOICE_ID",
    "SECOND_VOICE",
    "FACE_ID",
    "LOOK_AROUND",
    "EXPECTATIONS",
    "PERSON_SEARCH",
    "SYNC_CHIRP",
    "ANIMATION_LIBRARY",
    "CHEST_ERRORS",
    "THINKING_GESTURE",
    "FOLLOW_ME",
    "MAP",
)
SONAR_CLEAR = 1.2  # metres: below this with the floor clear, follow-me would end "blocked" (its bound is 0.8 m)
MIN_FREE_GB = 10.0  # camera frames and four microphone channels: about 1-2 GB an hour
TIMELINES = 99  # Choregraphe 2.5.10.7's Pepper timelines


class Report:
    def __init__(self):
        self.failed = 0
        self.warned = 0

    def line(self, level: str, what: str, detail: str = ""):
        if level == "FAIL":
            self.failed += 1
        elif level == "WARN":
            self.warned += 1
        print(f"{level:4s}  {what}" + (f": {detail}" if detail else ""))


def on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() not in ("", "0", "false", "no", "off")


def http(url: str, api_key: str = "", timeout: float = 4.0, method: str = "GET"):
    """(status, parsed JSON or text, error)."""
    req = urllib.request.Request(url, method=method, headers={"X-API-Key": api_key} if api_key else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            try:
                return resp.status, json.loads(body), None
            except ValueError:
                return resp.status, body.decode(errors="replace"), None
    except urllib.error.HTTPError as exc:
        return exc.code, None, None
    except Exception as exc:  # noqa: BLE001 - any failure is reported, not raised
        return None, None, str(exc)


def pairs(value: str):
    """'a=b,c=d' -> {'a': 'b', 'c': 'd'}."""
    out = {}
    for item in (value or "").split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def check_bridge(r: Report, base: str, key: str, sonar_reads: int):
    status, health, err = http(base + "/health", key)
    if status != 200 or not isinstance(health, dict):
        r.line("FAIL", "bridge /health", err or f"HTTP {status}")
        return False
    r.line(
        "OK" if health.get("naoqi_connected") else "FAIL",
        "bridge /health",
        f"version {health.get('version')}, NAOqi {health.get('naoqi')}, up {health.get('uptime')} s",
    )
    status, st, err = http(base + "/status", key)
    if isinstance(st, dict):
        battery = st.get("battery")
        level = "OK" if isinstance(battery, (int, float)) and battery >= 50 else "WARN"
        r.line(level, "battery", f"{battery} %, charging {st.get('charging')}")
        r.line("FAIL" if st.get("halted") else "OK", "emergency stop", "halted" if st.get("halted") else "clear")
        r.line("OK", "posture", f"{st.get('posture')}, awake {st.get('awake')}, life {st.get('autonomous_life')}")
    else:
        r.line("WARN", "bridge /status", err or f"HTTP {status}")

    status, sensors, err = http(base + "/sensors", key)
    if not isinstance(sensors, dict):
        r.line("FAIL", "bridge /sensors", err or f"HTTP {status}")
        return True
    r.line(
        "OK" if "stops" in sensors else "FAIL",
        "follow-me's stop count in /sensors",
        "present" if "stops" in sensors else "missing: the bridge predates 2026-12-05, run deploy.py",
    )
    for route, what in (("/motion/timeline", "dances (#40)"), ("/sync/chirp", "sync chirp (#39)")):
        status, _, err = http(base + route, key)
        r.line(
            "OK" if status == 405 else "FAIL",
            f"{route}, {what}",
            "present" if status == 405 else ("missing: run deploy.py" if status == 404 else (err or f"HTTP {status}")),
        )
    r.line(
        "OK" if sensors.get("sonar_ok") and sensors.get("people_ok") else "WARN",
        "sonar and people extractors",
        f"sonar {sensors.get('sonar_ok')}, people {sensors.get('people_ok')}",
    )

    fronts = []
    for i in range(sonar_reads):
        if i:
            time.sleep(0.3)
            _, sensors, _ = http(base + "/sensors", key)
        value = ((sensors or {}).get("sonar") or {}).get("front")
        if isinstance(value, (int, float)):
            fronts.append(float(value))
    if fronts:
        median = statistics.median(fronts)
        r.line(
            "OK" if median >= SONAR_CLEAR else "WARN",
            "front sonar (floor ahead should be clear)",
            f"median {median:.2f} m of {len(fronts)} ({min(fronts):.2f}-{max(fronts):.2f})"
            + ("" if median >= SONAR_CLEAR else f"; under {SONAR_CLEAR} m follow-me will end 'blocked'"),
        )
    else:
        r.line("WARN", "front sonar", "no reading")
    return True


def check_code(r: Report, host: str):
    sys.path.insert(0, os.path.join(ROOT, "robot_bridge"))
    try:
        import deploy  # type: ignore[import-not-found]

        client = deploy.connect(host, os.environ.get("PEPPER_USER", "nao"), os.environ.get("PEPPER_PASSWORD", "nao"))
    except Exception as exc:  # noqa: BLE001
        r.line("FAIL", "SSH to the robot", str(exc))
        return
    try:
        differs = deploy.code_differs(client)
        r.line(
            "OK" if not differs else "FAIL",
            "bridge code on the robot",
            "same as this checkout" if not differs else f"differs ({', '.join(differs)}): run deploy.py",
        )
        r.line(
            "OK" if deploy.watchdog_running(client) else "WARN",
            "watchdog",
            "running" if deploy.watchdog_running(client) else "not running",
        )
    finally:
        client.close()


def check_lab(r: Report):
    decide = os.environ.get("DECIDE_URL", "").rstrip("/")
    if not decide:
        r.line("WARN", "DECIDE_URL", "not set: no situation judgements")
    else:
        served = pairs(os.environ.get("DECIDE_MODELS", ""))
        servers = pairs(os.environ.get("DECIDE_SERVERS", ""))
        wanted = {served.get(m, m): servers.get(m, decide).rstrip("/") for m in ("nimble", "clef-flash")}
        for url in sorted(set(wanted.values()) | {decide}):
            status, tags, err = http(url + "/api/tags", timeout=5)
            if status != 200 or not isinstance(tags, dict):
                r.line("FAIL", f"Ollama {url}", err or f"HTTP {status}")
                continue
            names = {m.get("name", "").split(":latest")[0] for m in tags.get("models", [])}
            mine = [m for m, u in wanted.items() if u == url]
            missing = [m for m in mine if m not in names]
            r.line(
                "FAIL" if missing else "OK",
                f"Ollama {url}",
                f"missing {missing}" if missing else f"has {mine or 'no decision model (scene notes)'}",
            )
    urls = {os.environ.get("VOICE_ID_URL", "")}
    urls |= {p for p in os.environ.get("STT_SECOND_PASS", "").split(",") if p.startswith("http")}
    for url in sorted(u.rstrip("/") for u in urls if u):
        status, _, err = http(url + "/health", timeout=5)
        r.line(
            "OK" if status == 200 else "WARN",
            f"speech server {url}",
            "answers" if status == 200 else (err or f"HTTP {status}") + " (falls back to this host's CPU)",
        )


def check_host(r: Report):
    r.line(
        "OK" if os.environ.get("ANTHROPIC_API_KEY") else "FAIL",
        "ANTHROPIC_API_KEY",
        "set" if os.environ.get("ANTHROPIC_API_KEY") else "not set",
    )
    model = os.path.expanduser(os.environ.get("STT_MODEL", ""))
    if on("VOICE_INPUT"):
        r.line(
            "OK" if model and os.path.isdir(model) else "FAIL",
            "speech model",
            os.path.basename(model) or "STT_MODEL not set",
        )
    for p in os.environ.get("STT_SECOND_PASS", "").split(","):
        if p and not p.startswith("http"):
            r.line(
                "OK" if os.path.isdir(os.path.expanduser(p)) else "WARN",
                "second-pass model (local fallback)",
                os.path.basename(p),
            )
    if on("ANIMATION_LIBRARY"):
        from src.ai.animations import DEFAULT_LIBRARY, load_timelines

        count = len(load_timelines(os.environ.get("CHOREGRAPHE_LIBRARY") or DEFAULT_LIBRARY))
        r.line("OK" if count >= TIMELINES else "WARN", "Choregraphe timelines", f"{count} of {TIMELINES}")
    memory = os.environ.get("MEMORY_DIR", "")
    if memory:
        db = (
            os.path.join(ROOT, memory, "pepper.sqlite")
            if not os.path.isabs(memory)
            else os.path.join(memory, "pepper.sqlite")
        )
        if os.path.exists(db):
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                people = con.execute("SELECT COUNT(*) FROM people").fetchone()[0]
                kinds = dict(
                    con.execute("SELECT kind, COUNT(DISTINCT person_id) FROM identity GROUP BY kind").fetchall()
                )
            finally:
                con.close()
            detail = f"{people} people; voices {kinds.get('voice', 0)}, faces {kinds.get('face', 0)}"
            short = (on("VOICE_ID") and not kinds.get("voice")) or (on("FACE_ID") and not kinds.get("face"))
            r.line("WARN" if short else "OK", "memory (enrolled)", detail)
        else:
            r.line("WARN", "memory", f"no database in {memory} yet")
    session = os.environ.get("SESSION_DIR", "")
    if session:
        path = session if os.path.isabs(session) else os.path.join(ROOT, session)
        os.makedirs(path, exist_ok=True)
        st = os.statvfs(path)
        free = st.f_bavail * st.f_frsize / 1e9
        r.line("OK" if free >= MIN_FREE_GB else "WARN", "free disk for sessions", f"{free:.0f} GB")
    switched = [
        s if os.environ.get(s, "").lower() not in ("also", "instead") else f"{s}={os.environ[s]}"
        for s in SWITCHES
        if on(s)
    ]
    r.line("OK", "switches on", ", ".join(switched) or "none")
    if on("FOLLOW_ME"):
        r.line("OK", "FOLLOW_ME", "on: the base drives on request; the tester must be present")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    host = os.environ.get("PEPPER_IP", "10.0.100.100")
    ap.add_argument("--bridge", default=f"http://{host}:{os.environ.get('BRIDGE_PORT', '8888')}")
    ap.add_argument("--no-ssh", action="store_true", help="skip the SSH code check (the virtual Pepper)")
    ap.add_argument("--no-lab", action="store_true", help="skip Alien3")
    ap.add_argument("--sonar-reads", type=int, default=5)
    args = ap.parse_args(argv)
    r = Report()
    print(f"Preflight {time.strftime('%Y-%m-%d %H:%M')}, bridge {args.bridge}")
    if (
        check_bridge(r, args.bridge.rstrip("/"), os.environ.get("BRIDGE_API_KEY", ""), args.sonar_reads)
        and not args.no_ssh
    ):
        check_code(r, args.bridge.split("//", 1)[-1].split(":", 1)[0])
    if not args.no_lab:
        check_lab(r)
    check_host(r)
    print(f"\n{r.failed} failed, {r.warned} to look at")
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
