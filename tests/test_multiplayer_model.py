import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from game_engine.multiplayer_game import create_table, validate_ai_config
from game_engine.protocol import ENGINE_EVENT
from game_engine.room_registry import RoomRegistry
from game_server import GameServer

KEY = 'private-room-model-key'
URL = 'https://relay.example.test/v1'
CONFIG = {'provider': 'openai', 'model': 'room-model', 'api_key': KEY,
          'api_url': URL, 'temperature': 0.3}


class Socket:
    def __init__(self, ip='127.0.0.1', tls=False):
        self.remote_address = (ip, 12345)
        self.transport = SimpleNamespace(get_extra_info=lambda name: object() if tls and name == 'ssl_object' else None)


async def room_with_guest(tmp_path, host):
    server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
    server.send = AsyncMock()
    guest = Socket()
    await server.do_room(host, 'create', {'name': '房主'})
    code = server.rooms.membership[host]
    await server.do_room(guest, 'join', {'name': '客人', 'code': code})
    await server.do_room(guest, 'ready', {'ready': True})
    return server, guest, code


def test_only_host_can_authorize_model_and_plaintext_remote_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv('SANGUOSHA_ROOM_ALLOWED_API_URL', URL)

    async def run():
        host = Socket('198.51.100.7')
        server, guest, code = await room_with_guest(tmp_path, host)
        await server.do_room(guest, 'start', {'ai_config': CONFIG})
        assert not server.rooms.rooms[code].started
        assert code not in server.multiplayer_games
        assert server.send.await_args.args[0] is guest
        assert server.send.await_args.args[1]['type'] == 'error'
        await server.do_room(host, 'start', {'ai_config': CONFIG})
        assert not server.rooms.rooms[code].started
        assert code not in server.multiplayer_games
        assert server.send.await_args.args[0] is host
        assert server.send.await_args.args[1]['type'] == 'error'
        assert KEY not in json.dumps([c.args[1] for c in server.send.await_args_list])
    asyncio.run(run())


def test_custom_address_requires_explicit_allowlist_and_https(monkeypatch):
    monkeypatch.delenv('SANGUOSHA_ROOM_ALLOWED_API_URL', raising=False)
    with pytest.raises(ValueError):
        validate_ai_config(CONFIG)
    monkeypatch.setenv('SANGUOSHA_ROOM_ALLOWED_API_URL', URL)
    assert validate_ai_config(CONFIG)['api_url'] == URL
    with pytest.raises(ValueError):
        validate_ai_config({**CONFIG, 'api_url': URL + '/other'})
    for url in ('http://relay.example.test/v1',
                'https://user:password@relay.example.test/v1', URL + '?secret=x'):
        monkeypatch.setenv('SANGUOSHA_ROOM_ALLOWED_API_URL', url)
        with pytest.raises(ValueError):
            validate_ai_config({**CONFIG, 'api_url': url})


def test_human_seats_have_no_credentials_and_model_decision_calls_gateway(monkeypatch, tmp_path):
    monkeypatch.setenv('SANGUOSHA_ROOM_ALLOWED_API_URL', URL)
    rooms = RoomRegistry()
    host, guest = object(), object()
    room = rooms.create(host, '房主')
    rooms.join(guest, room.code, '客人')
    engine, controllers = create_table(room, validate_ai_config(CONFIG))
    players = engine.game_state.players
    assert controllers == {host: players[0].id, guest: players[1].id}
    assert [p.is_ai for p in players] == [False, False, True, True, True]
    assert all(not p.ai_config.get('api_key') for p in players[:2])
    assert all(p.ai_config.get('api_key') == KEY for p in players[2:])
    gateway = AsyncMock(return_value=('{"action_index": 0, "reasoning": "选择结束"}', {}))
    engine.ai_decision.gateway.call_ai = gateway
    engine.ai_decision.cache_stats_path = str(tmp_path / 'stats.jsonl')
    actions = [{'type': 'end_phase'}]
    result = asyncio.run(engine.ai_decision.make_decision(players[2], actions))
    gateway.assert_awaited_once()
    kwargs = gateway.await_args.kwargs
    assert kwargs['api_key'] == KEY and kwargs['model'] == 'room-model'
    assert kwargs['base_url'] == URL and kwargs['provider'] == 'openai'
    assert kwargs['messages'] and result['action'] == actions[0]
    assert result['reasoning'] == '选择结束'
    assert engine.ai_decision.last_failure[players[2].id] is None


def test_guest_events_never_include_model_key(tmp_path, monkeypatch):
    monkeypatch.setenv('SANGUOSHA_ROOM_ALLOWED_API_URL', URL)

    async def run():
        host = Socket('198.51.100.7', tls=True)
        server, guest, code = await room_with_guest(tmp_path, host)
        await server.do_room(host, 'start', {'ai_config': CONFIG})
        game = server.multiplayer_games[code]
        engine = game['engine']
        await server._multiplayer_forward(engine, game['controllers'], ENGINE_EVENT.STATE_CHANGED)()
        guest_events = [c.args[1] for c in server.send.await_args_list if c.args[0] is guest]
        assert any(row['type'] == 'room_game_started' for row in guest_events)
        assert any('state' in row for row in guest_events)
        assert KEY not in json.dumps(guest_events, ensure_ascii=False)
        task = server.multiplayer_tasks[code]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())
