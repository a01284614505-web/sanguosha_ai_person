"""Exercise the actual Windows package (or source launcher with --source)."""
import argparse
import asyncio
import http.client
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import websockets

HOST = "127.0.0.1"


def adjacent_ports():
    for _ in range(40):
        with socket.socket() as first, socket.socket() as second:
            first.bind((HOST, 0))
            port = first.getsockname()[1]
            if port >= 65535:
                continue
            try:
                second.bind((HOST, port + 1))
            except OSError:
                continue
            return port
    raise RuntimeError("no adjacent loopback ports")


def assert_x64_pe(exe):
    with exe.open("rb") as file:
        assert file.read(2) == b"MZ"
        file.seek(0x3C)
        offset = struct.unpack("<I", file.read(4))[0]
        file.seek(offset)
        assert file.read(6) == b"PE\x00\x00\x64\x86", "not an AMD64 executable"


def fetch(port, path):
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200, (path, response.status)
        return response.read()
    finally:
        conn.close()


async def check_game(port):
    origin = f"http://{HOST}:{port}"
    config = {"mode": "5人身份局", "profile_id": "package_smoke",
              "player": {"name": "Windows smoke"},
              "ais": [{"name": f"AI{i}", "api_key": ""} for i in range(4)]}
    async with asyncio.timeout(75):
        async with websockets.connect(f"ws://{HOST}:{port + 1}", origin=origin,
                                       proxy=None, max_size=2**20) as ws:
            async def send(kind, **data):
                await ws.send(json.dumps({"type": kind, **data}))

            await send("create_game", config=config)
            created = False
            while True:
                msg = json.loads(await ws.recv())
                kind = msg.get("type")
                if kind == "error":
                    raise RuntimeError(f"engine error: {msg}")
                if kind == "game_created":
                    created = bool(msg.get("game_id"))
                    await send("set_trustee", enabled=True, source="rules")
                if msg.get("animation_id"):
                    await send("card_animation_done", animation_id=msg["animation_id"])
                state = msg.get("state") or {}
                if created and state.get("completed_turns", 0) >= 2:
                    assert len(state["players"]) == 5
                    return
                if kind == "game_end":
                    raise RuntimeError("game closed before two completed turns")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--source", action="store_true")
    args = parser.parse_args()
    program = args.program.resolve(strict=True)
    if not args.source:
        assert_x64_pe(program)
    cmd = [sys.executable, str(program)] if args.source else [str(program)]
    port = adjacent_ports()
    env = dict(os.environ)
    env.pop("SANGUOSHA_DEFAULT_API_KEY", None)
    with tempfile.TemporaryDirectory(prefix="sgs smoke ") as temp:
        temp = Path(temp)
        logfile = temp / "launch.log"
        with logfile.open("wb") as log:
            proc = subprocess.Popen(cmd + ["--no-browser", "--http-port", str(port),
                                           "--data-dir", str(temp / "存档")],
                                    cwd=temp, stdout=log, stderr=subprocess.STDOUT, env=env)
            try:
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError(f"process exited early ({proc.returncode})")
                    if "SGS_READY" in logfile.read_text(encoding="utf-8", errors="replace"):
                        break
                    time.sleep(0.2)
                else:
                    raise TimeoutError("both listeners were not ready")
                assert "三国杀酒馆" in fetch(port, "/index.html").decode("utf-8")
                assert len(json.loads(fetch(port, "/api/heroes"))["heroes"]) > 0
                # 默认原皮与手牌插画是必需资源：缺了它们牌桌只能显示文字兜底。
                assert len(fetch(port, "/assets/heroes/caocao.jpg")) > 1024, "hero artwork missing"
                assert len(fetch(port, "/assets/cards/sha.png")) > 1024, "card art missing"
                asyncio.run(check_game(port))
                print("Lobby, heroes and two local rule-AI turns passed.")
            except Exception:
                print(logfile.read_text(encoding="utf-8", errors="replace"))
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=10)


if __name__ == "__main__":
    main()
