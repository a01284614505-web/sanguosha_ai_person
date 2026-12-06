"""Packaging smoke: run the shared server with physically separate asset and save roots."""
import asyncio
import shutil
import socket
from pathlib import Path

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

import game_server
from game_engine import MainEngine, runtime_paths
from game_engine.deck_manager import DeckManager
from game_engine.hero_package_store import HeroPackageStore
from game_engine.ai_decision import AIDecision
from game_engine import config_validator


def _port_pair():
    for _ in range(100):
        with socket.socket() as first, socket.socket() as second:
            first.bind(("127.0.0.1", 0))
            port = first.getsockname()[1]
            if port == 65535:
                continue
            try:
                second.bind(("127.0.0.1", port + 1))
                return port
            except OSError:
                pass
    raise RuntimeError("No adjacent local ports")


def _embed(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    assets, persistent = tmp_path / "assets", tmp_path / "user"
    shutil.copytree(repo / "data", assets / "data",
                    ignore=shutil.ignore_patterns("deck_settings.json", "hero_packages.json", "skins", "backups"))
    (assets / "frontend").mkdir()
    (assets / "frontend/index.html").write_text("<title>Packaged game</title>", encoding="utf-8")
    for key in ("BASE_DIR", "HISTORY_PATH", "GAME_LOG_DIR", "RECOVERY_DIR", "SKIN_DIR",
                "SKIN_CATALOG_PATH", "SKIN_STORE", "ACTIVE_SERVER"):
        monkeypatch.setattr(game_server, key, getattr(game_server, key))
    for key in ("_embedded_assets", "_embedded_data"):
        monkeypatch.setattr(runtime_paths, key, getattr(runtime_paths, key))
    game_server.configure_embedded_runtime(assets, persistent)
    return assets, persistent


def test_separates_assets_from_state(tmp_path, monkeypatch):
    assets, persistent = _embed(tmp_path, monkeypatch)
    before = {p.relative_to(assets): p.read_bytes() for p in assets.rglob("*") if p.is_file()}
    manager = DeckManager(assets)
    assert manager.switch_deck("extra")
    assert len(manager.load_deck_cards()) == 53
    assert DeckManager(assets).get_active_deck_id() == "extra"
    assert (persistent / "data/deck_settings.json").exists()
    assert len(MainEngine.normalize_config({"mode": "5人身份局", "ais": [{}] * 4})["ais"]) == 4
    assert HeroPackageStore().path == persistent / "data/hero_packages.json"
    assert Path(AIDecision(None).cache_stats_path).is_relative_to(persistent)
    assert game_server.GameServer().history.path == persistent / "logs/runtime/game_history.json"
    monkeypatch.setattr(config_validator, "DEFAULT_API_KEY", "not-user-authorized")
    assert config_validator.normalize_ai({})["api_key"] == ""
    assert config_validator.normalize_ai({"api_key": "explicit"})["api_key"] == "explicit"
    after = {p.relative_to(assets): p.read_bytes() for p in assets.rglob("*") if p.is_file()}
    assert before == after


def test_local_transport_and_restart(tmp_path, monkeypatch):
    _embed(tmp_path, monkeypatch)
    port = _port_pair()

    async def run():
        with pytest.raises(ValueError, match="仅允许本机"):
            await game_server.main(host="0.0.0.0", http_port=port, ws_port=port + 1)
        origin = f"http://127.0.0.1:{port}"
        for i in range(2):
            ready, stop = asyncio.Event(), asyncio.Event()
            task = asyncio.create_task(game_server.main(http_port=port, ws_port=port+1,
                                                        ready=ready.set, stop=stop))
            try:
                await asyncio.wait_for(ready.wait(), timeout=3)
                async with httpx.AsyncClient(base_url=origin, trust_env=False) as client:
                    page = await client.get("/")
                    assert page.status_code == 200 and "Packaged game" in page.text
                    response = await client.get("/api/decks")
                    assert response.status_code == 200
                    assert "access-control-allow-origin" not in response.headers
                    assert (await client.get("/", headers={"Host": f"other.test:{port}"})).status_code == 403
                    assert (await client.get("/", headers={"Origin": "https://other.test"})).status_code == 403
                    assert (await client.post("/api/switch_deck", json={"deck_id": "extra"})).status_code == 403
                    if i == 0:
                        response = await client.post("/api/switch_deck", headers={"Origin": origin},
                                                     json={"deck_id": "extra"})
                        assert response.status_code == 200, response.text
                    else:
                        assert response.json()["active_deck"] == "extra"
                url = f"ws://127.0.0.1:{port+1}"
                async with connect(url, origin=origin):
                    pass
                with pytest.raises(InvalidStatus) as exc:
                    async with connect(url, origin="https://other.test"):
                        pass
                assert exc.value.response.status_code == 403
            finally:
                stop.set()
                await asyncio.wait_for(task, timeout=5)
    asyncio.run(run())
