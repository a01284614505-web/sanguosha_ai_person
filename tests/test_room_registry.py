import pytest
import asyncio
import json
from unittest.mock import AsyncMock
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from game_engine.room_registry import RoomRegistry
from game_engine.protocol import INBOUND
from game_engine.multiplayer_game import create_table
from game_server import GameServer
import game_server
from multiplayer_server import RoomOnlyServer


def test_room_membership_ready_permissions_and_private_snapshot():
    registry = RoomRegistry(capacity=3)
    host, guest, outsider = object(), object(), object()
    room = registry.create(host, '房主')
    registry.join(guest, room.code.lower(), '玩家')
    assert registry.snapshot(room, guest)['you'] == 1
    with pytest.raises(ValueError):
        registry.snapshot(room, outsider)
    with pytest.raises(ValueError):
        registry.join(guest, room.code, '重复')
    with pytest.raises(ValueError):
        registry.start(guest)
    with pytest.raises(ValueError):
        registry.start(host)
    registry.ready(guest, True)
    assert registry.start(host).started
    with pytest.raises(ValueError):
        registry.join(outsider, room.code, '晚到')


def test_capacity_host_transfer_and_cleanup():
    registry = RoomRegistry(capacity=2, max_rooms=1)
    host, guest, outsider = object(), object(), object()
    room = registry.create(host, '房主')
    registry.join(guest, room.code, '玩家')
    with pytest.raises(ValueError):
        registry.join(outsider, room.code, '超员')
    with pytest.raises(ValueError):
        registry.create(outsider, '超额')
    registry.ready(guest, True)
    registry.leave(host)
    assert room.host is guest and not room.seats[0].ready
    registry.leave(guest)
    assert not registry.rooms and not registry.membership


def test_table_binds_each_human_and_uses_rule_only_fillers():
    rooms = RoomRegistry()
    host, guest = object(), object()
    room = rooms.create(host, '甲')
    rooms.join(guest, room.code, '乙')
    engine, bindings = create_table(room)
    assert bindings == {host: 0, guest: 1}
    assert [p.is_ai for p in engine.game_state.players] == [False, False, True, True, True]
    assert all(not p.ai_config.get('api_key') for p in engine.game_state.players)
    assert engine.hero_draft_mode == 'standard'


def test_room_only_server_rejects_single_player_commands():
    async def run():
        server = RoomOnlyServer()
        server.send = AsyncMock()
        ws = object()
        await server.dispatch(ws, {'type': INBOUND.CREATE_GAME, 'config': {}})
        assert server.send.await_args.args[1]['type'] == 'error'
        assert not server.engines
    asyncio.run(run())


def test_disconnect_resume_expiry_and_host_close_are_seat_scoped(tmp_path, monkeypatch):
    async def run():
        stop = asyncio.Event()
        original = game_server.create_table

        def table(room, ai_config=None):
            engine, bindings = original(room, ai_config)
            async def wait_game():
                await stop.wait()
            async def end_game(_reason):
                engine.game_state.game_over = True
                engine.game_state.winner = 'aborted'
                stop.set()
                return True
            engine.run = wait_game
            engine.request_end_game = end_game
            return engine, bindings

        monkeypatch.setattr(game_server, 'create_table', table)
        server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
        server.send = AsyncMock()
        host, guest, replacement, attacker = object(), object(), object(), object()
        await server.do_room(host, 'create', {'name': '房主'})
        code = server.rooms.membership[host]
        await server.do_room(guest, 'join', {'name': '客人', 'code': code})
        await server.do_room(guest, 'ready', {'ready': True})
        await server.do_room(host, 'start', {})
        game = server.multiplayer_games[code]
        engine = game['engine']
        start_messages = [call.args for call in server.send.await_args_list if call.args[1]['type'] == 'room_game_started']
        host_start = next(row[1] for row in start_messages if row[0] is host)
        guest_start = next(row[1] for row in start_messages if row[0] is guest)
        token = guest_start['resume_token']
        assert token and host_start['resume_token'] is None
        host_wait, guest_wait = asyncio.get_running_loop().create_future(), asyncio.get_running_loop().create_future()
        engine._pending_requests.update(host_request=host_wait, guest_request=guest_wait)
        engine._pending_request_specs.update(host_request={'player_id': 0}, guest_request={'player_id': 1})
        await server._detach(guest)
        assert engine.multiplayer_offline == {1} and guest_wait.done() and not host_wait.done()
        assert not engine._trustee_active and code in server.rooms.rooms
        await server.do_room(attacker, 'resume', {'token': 'incorrect'})
        assert attacker not in server.multiplayer
        await server.do_room(replacement, 'resume', {'token': token})
        assert server.multiplayer[replacement] == (engine, 1)
        assert not engine.multiplayer_offline and host in server.multiplayer
        # A valid seat token may replace a still-open stale socket during a network race.
        await server.do_room(attacker, 'resume', {'token': token})
        assert server.multiplayer[attacker] == (engine, 1) and replacement not in server.multiplayer
        await server._detach(replacement)
        assert server.multiplayer[attacker] == (engine, 1)
        server.DISCONNECT_GRACE = .01
        await server._detach(attacker)
        await asyncio.sleep(.05)
        assert token not in server.multiplayer_sessions
        assert engine.game_state.players[1].is_ai and code in server.rooms.rooms
        assert host in server.multiplayer and not engine.game_state.game_over
        task = server.multiplayer_tasks[code]
        await server._detach(host)
        await asyncio.wait_for(task, 2)
        assert code not in server.rooms.rooms
        assert not server.multiplayer_sessions
    asyncio.run(run())


def test_room_messages_are_projected_and_host_disconnect_closes_room(tmp_path):
    async def run():
        server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
        server.send = AsyncMock()
        host, guest = object(), object()
        await server.dispatch(host, {'type': INBOUND.ROOM_CREATE, 'name': '房主'})
        code = server.rooms.membership[host]
        await server.dispatch(guest, {'type': INBOUND.ROOM_JOIN, 'name': '玩家', 'code': code})
        messages = server.send.await_args_list[-2:]
        assert messages[0].args[1]['room']['you'] == 0
        assert messages[1].args[1]['room']['you'] == 1
        await server.dispatch(guest, {'type': INBOUND.ROOM_READY, 'ready': True})
        await server._detach(host)
        assert code not in server.rooms.rooms
        assert any(call.args[0] is guest and call.args[1]['type'] == 'room_closed'
                   for call in server.send.await_args_list)
        await server._detach(guest)
        assert not server.rooms.rooms
    asyncio.run(run())


def test_two_real_websocket_clients_can_create_and_join(tmp_path):
    async def run():
        server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
        async with serve(server.handle, '127.0.0.1', 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            async with connect(f'ws://127.0.0.1:{port}') as a, connect(f'ws://127.0.0.1:{port}') as b:
                await a.send(json.dumps({'type': INBOUND.ROOM_CREATE, 'name': '甲'}))
                first = json.loads(await asyncio.wait_for(a.recv(), 2))
                await b.send(json.dumps({'type': INBOUND.ROOM_JOIN, 'name': '乙', 'code': first['room']['code']}))
                host = json.loads(await asyncio.wait_for(a.recv(), 2))
                guest = json.loads(await asyncio.wait_for(b.recv(), 2))
                assert host['room']['you'] == 0 and guest['room']['you'] == 1
                assert len(host['room']['seats']) == len(guest['room']['seats']) == 2
    asyncio.run(run())


def test_two_network_seats_complete_draft(tmp_path, monkeypatch):
    original = game_server.create_table

    def short_table(room, ai_config=None):
        engine, bindings = original(room, ai_config)
        engine.max_turns = 0
        return engine, bindings

    monkeypatch.setattr(game_server, 'create_table', short_table)

    async def run():
        server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
        async with serve(server.handle, '127.0.0.1', 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            async with connect(f'ws://127.0.0.1:{port}') as a, connect(f'ws://127.0.0.1:{port}') as b:
                async def send(ws, row):
                    await ws.send(json.dumps(row))

                async def recv(ws):
                    return json.loads(await asyncio.wait_for(ws.recv(), 5))

                await send(a, {'type': INBOUND.ROOM_CREATE, 'name': '甲'})
                code = (await recv(a))['room']['code']
                await send(b, {'type': INBOUND.ROOM_JOIN, 'name': '乙', 'code': code})
                await recv(a); await recv(b)
                await send(b, {'type': INBOUND.ROOM_READY, 'ready': True})
                await recv(a); await recv(b)
                await send(a, {'type': INBOUND.ROOM_START})

                async def player(ws):
                    pid = None
                    picks = []
                    while True:
                        row = await recv(ws)
                        if row['type'] == 'room_game_started':
                            pid = row['player_id']
                        elif row['type'] == 'require_response' and row.get('kind') == 'choose_hero':
                            assert row['player_id'] == pid
                            picks.append(row)
                            await send(ws, {'type': INBOUND.PLAYER_ACTION, 'action': {
                                'type': 'response', 'request_id': row['request_id'], 'option_index': 0}})
                        elif row['type'] == 'game_end':
                            return pid, picks

                rows = await asyncio.wait_for(asyncio.gather(player(a), player(b)), 10)
                assert {row[0] for row in rows} == {0, 1}
                assert all(len(row[1]) == 1 for row in rows)
    asyncio.run(run())
