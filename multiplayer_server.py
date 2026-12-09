"""Isolated room-only service. Bind to loopback unless a LAN host is requested."""
import argparse
import asyncio
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from websockets.asyncio.server import serve
from game_engine.protocol import INBOUND
from game_server import BASE_DIR, GameServer


class RoomOnlyServer(GameServer):
    ALLOWED = {INBOUND.ROOM_CREATE, INBOUND.ROOM_JOIN, INBOUND.ROOM_READY,
               INBOUND.ROOM_LEAVE, INBOUND.ROOM_START, INBOUND.ROOM_RESUME,
               INBOUND.PLAYER_ACTION, INBOUND.CHAT, INBOUND.PING, INBOUND.ROOM_LIST}

    def __init__(self):
        super().__init__()
        self.rooms.max_rooms = 8

    async def dispatch(self, ws, data):
        if not isinstance(data, dict) or data.get('type') not in self.ALLOWED:
            await self.send_error(ws, '联机服务不支持此操作')
            return
        await super().dispatch(ws, data)


class RoomHttp(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR / 'frontend'), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/providers':
            body = json.dumps({'success': True, 'providers': []}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/':
            self.send_response(302)
            self.send_header('Location', '/game.html?room=1')
            self.end_headers()
            return
        allowed_prefix = ('/js/', '/css/', '/assets/', '/data/')
        if path != '/game.html' and not path.startswith(allowed_prefix):
            self.send_error(404)
            return
        # Normalization is handled by the standard handler; reject traversal before it can
        # turn an allowed prefix into another frontend path.
        if any(part in ('.', '..') for part in path.split('/')) or '\\' in path or '%' in path:
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self):
        self.send_error(405)


class RoomHttpServer(ThreadingHTTPServer):
    # Several browsers load scripts and styles in parallel on initial entry.
    request_queue_size = 128


async def run(host, http_port, *, ready=None, stop=None):
    server = RoomOnlyServer()
    httpd = RoomHttpServer((host, http_port), RoomHttp)
    httpd.daemon_threads = True
    thread = None
    try:
        async with serve(server.handle, host, http_port + 1, max_size=2**16):
            thread = Thread(target=httpd.serve_forever, kwargs={'poll_interval': .1}, daemon=True)
            thread.start()
            print(f'Room HTTP: http://{host}:{http_port}/ ; WS port: {http_port + 1}')
            if ready is not None:
                ready()
            if stop is None:
                await asyncio.Future()
            else:
                await stop.wait()
    finally:
        if thread is not None:
            httpd.shutdown()
            thread.join()
        httpd.server_close()


def main():
    parser = argparse.ArgumentParser(description='Room-only service (no TLS). Use only on trusted networks or behind a TLS proxy.')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8888)
    args = parser.parse_args()
    if not 1024 <= args.port < 65535:
        parser.error('port must be between 1024 and 65534')
    try:
        asyncio.run(run(args.host, args.port))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
