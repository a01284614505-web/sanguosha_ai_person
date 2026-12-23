#!/usr/bin/env python3
"""Offline browser geometry / interaction regression for all four table modes.

Requires Node.js + Playwright and a locally installed Chromium (or Playwright's).
Run with: python scripts/manual/table_modes_browser_check.py
Optional: CHROMIUM_EXECUTABLE=/path/to/chromium; SGS_SCREENSHOT_DIR=./screenshots
No real model calls: the browser fixture intercepts the game WebSocket, and the
engine supplies local synthetic snapshots with empty API keys.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from game_engine import MainEngine
from game_engine.config_validator import normalize_config
from game_engine.identity_system import IdentitySystem
from game_engine.rank_rules import ordered_players
from game_server import CustomHandler


def fixture_data():
    fixtures = {}
    random.seed(2000)
    for mode, count in [('斗地主', 3), ('2v2', 4), ('5人身份局', 5), ('8人身份局', 8)]:
        cfg = {'mode': mode, 'player_name': '真人玩家', 'selected_hero': {'id': 'liubei'}, 'hero_draft': 'free',
               'ais': [{'name': '牌友' + str(i), 'apiKey': ''} for i in range(1, count)]}
        e = MainEngine(normalize_config(cfg))
        ps = e.game_state.players
        order = ordered_players(e.game_state) if count == 4 else ps
        IdentitySystem.assign_identities(order, mode)
        e.game_state.current_player = ps[0]
        e.game_state.round_number = 1
        fixtures[mode] = {'state': e.serialize(viewer_id=0), 'cfg': cfg,
                          'spectator': e.serialize(viewer_id=None)}
    return fixtures


def main():
    # Same HTTP handler and assets as the game. Do not start its model/WS service.
    class FixtureHandler(CustomHandler):
        def log_message(self, *args):
            pass
    with tempfile.TemporaryDirectory(prefix="sg-table-modes-") as tmp:
        path = Path(tmp) / "snapshots.json"
        path.write_text(json.dumps(fixture_data(), ensure_ascii=False), encoding="utf-8")
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        server.daemon_threads = True
        server.embedded_origin = None
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = dict(os.environ, BASE_URL=f"http://127.0.0.1:{server.server_port}", SGS_FIXTURES=str(path))
            for script in ("table_modes_geometry.cjs", "table_modes_interactions.cjs"):
                subprocess.run(["node", str(ROOT / "scripts/manual" / script)], cwd=ROOT, env=env, check=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
