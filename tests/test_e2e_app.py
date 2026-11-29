"""End-to-end test of the complete pick lifecycle through the Android app UI (Pixel 7 emulation).

AI suggestion generated -> user selects it -> test slip -> saved -> event finishes -> verified result
ingested (provider-format CSV) -> settled -> user notified -> performance updated.

Needs Node.js with the `playwright` package and a Chromium build; skipped otherwise.
Data is SIMULATED (labelled 'simulated')."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests" / "e2e" / "app_flow.e2e.js"


def _node_env() -> dict | None:
    node = shutil.which("node")
    if not node:
        return None
    env = dict(os.environ)
    try:
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, timeout=30).stdout.strip()
        env["NODE_PATH"] = os.pathsep.join(filter(None, [env.get("NODE_PATH"), root]))
    except (OSError, subprocess.TimeoutExpired):
        pass
    ok = subprocess.run([node, "-e", "require('playwright')"], env=env, capture_output=True, timeout=60)
    return env if ok.returncode == 0 else None


NODE_ENV = _node_env()
pytestmark = pytest.mark.skipif(NODE_ENV is None, reason="Node.js + playwright not available")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run_phase(base: str, phase: str, shots: Path) -> dict:
    r = subprocess.run(["node", str(SCRIPT), base, phase, str(shots)], env=NODE_ENV, capture_output=True,
                       text=True, timeout=240)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture()
def server(simulated_db, tmp_path):
    from sportpred.config import ModelSettings
    from sportpred.services.predictions import generate_predictions

    generate_predictions(ms=ModelSettings(leagues=["E0"], uncertainty_replicates=3), progress=lambda m: None,
                         log_paper=False)
    port = _free_port()
    env = dict(os.environ)  # temp_env already points SPORTPRED_DATABASE_URL / DATA_DIR at the temp folder
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "sportpred.api.main:app", "--port", str(port)],
                            env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            if httpx.get(base + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("server did not start")
    yield base + "/app/"
    proc.terminate()
    proc.wait(timeout=10)


def test_complete_pick_lifecycle_in_android_app(server, tmp_path):
    from sqlalchemy import select

    from sportpred.data.ingest import import_csv_file
    from sportpred.db import Match, Slip, SlipLeg, session_scope
    from sportpred.services.notifications import tick

    shots = tmp_path / "shots"
    shots.mkdir()
    first = _run_phase(server, "select", shots)
    assert not first.get("failure"), first
    assert first["suggestions"] >= 1 and first["slip_legs"] == 1 and first["upcoming"] == 1
    assert not first["errors"], first["errors"]

    # the provider publishes the verified result (same CSV format as football-data.co.uk)
    with session_scope() as s:
        slip = s.execute(select(Slip)).scalar_one()
        assert slip.stake == 20 and slip.status == "open"
        leg = s.execute(select(SlipLeg).where(SlipLeg.slip_id == slip.id)).scalar_one()
        m = s.get(Match, leg.match_id)
        csv = (f"Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG\n{m.league},{m.date:%d/%m/%Y},{m.kickoff or '15:00'},"
               f"{m.home_team},{m.away_team},2,1\n").encode()
        start = leg.event_start
    assert import_csv_file(csv, "verified_result.csv", data_label="simulated").status == "success"
    with session_scope() as s:
        out = tick(s, now=start + dt.timedelta(hours=3), sender=lambda sub, payload: 201)
        assert out["settlement"]["slips_settled"] == 1

    second = _run_phase(server, "settled", shots)
    assert not second.get("failure"), second
    assert second["settled_tab"] in ("Won", "Lost") and second["settled_rows"] == 1
    assert any(t.startswith("Pick ") for t in second["notifications"])
    assert "2-1" in second["detail_text"] and "verified final score" in second["detail_text"]
    perf = second["performance_text"].replace(" ", "")
    assert "Settledpicks1" in perf and "Won/lost1/0" in perf
    assert not second["errors"], second["errors"]
