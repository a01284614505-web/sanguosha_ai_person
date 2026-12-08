from game_engine.multiplayer_projection import project_event
from game_engine.protocol import ENGINE_EVENT
from game_engine.multiplayer_game import create_table
from game_engine.room_registry import RoomRegistry
from test_multiplayer_viewpoints import mixed_table
import asyncio
from unittest.mock import AsyncMock
from game_server import GameServer


def test_projection_only_sends_personal_prompt_and_hand_to_owner():
    engine, a, b, _ = mixed_table()
    request = {'player_id': a.id, 'hand': ['private']}
    assert project_event(engine, b.id, ENGINE_EVENT.YOUR_TURN, request) is None
    assert project_event(engine, a.id, ENGINE_EVENT.YOUR_TURN, request)['hand'] == ['private']
    state = project_event(engine, b.id, ENGINE_EVENT.STATE_CHANGED, {})['state']
    assert state['viewer_id'] == b.id
    assert [c['id'] for c in state['self_hand']] == [c.id for c in b.hand]
    assert project_event(engine, 999, ENGINE_EVENT.STATE_CHANGED, {}) is None
    assert project_event(engine, b.id, 'unreviewed_event', {'secret': 'x'}) is None


def test_projection_masks_draw_and_private_move_for_other_seat():
    engine, a, b, _ = mixed_table()
    draw = {'event_kind': 'draw', 'actor_id': a.id, 'cards': ['secret']}
    assert project_event(engine, b.id, ENGINE_EVENT.CARD_ANIMATION, draw)['cards'] is None
    assert project_event(engine, a.id, ENGINE_EVENT.CARD_ANIMATION, draw)['cards'] == ['secret']
    move = {'move': {'from_owner': None, 'from_zone': 'deck', 'to_owner': a.id,
                     'to_zone': 'hand', 'visibility': 'owner', 'card_id': 'secret'}}
    assert project_event(engine, b.id, ENGINE_EVENT.CARD_MOVE, move)['move']['card_id'] is None
    assert project_event(engine, a.id, ENGINE_EVENT.CARD_MOVE, move)['move']['card_id'] == 'secret'


def test_two_humans_can_make_separate_draft_choices():
    async def run():
        rooms = RoomRegistry()
        a, b = object(), object()
        room = rooms.create(a, '甲')
        rooms.join(b, room.code, '乙')
        engine, bindings = create_table(room)
        engine.max_turns = 0
        seen = {pid: [] for pid in bindings.values()}

        async def on_request(**data):
            for pid in seen:
                message = project_event(engine, pid, ENGINE_EVENT.REQUIRE_RESPONSE, data)
                if message is not None:
                    seen[pid].append(message)
                    engine.submit_response_status(data['request_id'], 0, player_id=pid)

        engine.on(ENGINE_EVENT.REQUIRE_RESPONSE, on_request)
        await asyncio.wait_for(engine.run(), 10)
        assert all(len(rows) == 1 for rows in seen.values())
        assert all(rows[0]['player_id'] == pid for pid, rows in seen.items())
        assert all(p.hero for p in engine.game_state.players)
    asyncio.run(run())


def test_chat_uses_connection_seat_and_projects_self_flag(tmp_path):
    async def run():
        registry = RoomRegistry()
        a, b = object(), object()
        room = registry.create(a, '甲')
        registry.join(b, room.code, '乙')
        engine, bindings = create_table(room)
        server = GameServer(tmp_path / 'history.json', tmp_path / 'recovery')
        server.send = AsyncMock()
        for connection, pid in bindings.items():
            server.multiplayer[connection] = (engine, pid)
        engine.on(ENGINE_EVENT.CHAT, server._multiplayer_forward(engine, bindings, ENGINE_EVENT.CHAT))
        await server.do_chat(b, {'message': '你好', 'player_id': bindings[a]})
        first, second = [call.args[1] for call in server.send.await_args_list]
        assert first['from_id'] == second['from_id'] == bindings[b]
        assert first['is_self'] is False and second['is_self'] is True
    asyncio.run(run())


def test_disconnect_wakes_only_the_affected_choice_and_rules_resolve_it():
    async def run():
        engine, a, b, _ = mixed_table()
        engine.multiplayer_mode = True
        request = {'kind': 'confirm', 'prompt': '测试', 'options': [
            {'label': '是', 'key': 'yes'}, {'label': '否', 'key': 'no'}],
            'min_n': 1, 'max_n': 1, 'cancelable': False}
        first = asyncio.create_task(engine.request_choice(a, dict(request)))
        second = asyncio.create_task(engine.request_choice(b, dict(request)))
        await asyncio.sleep(0)
        assert len(engine._pending_requests) == 2
        engine.set_multiplayer_offline(b.id, True)
        result = await asyncio.wait_for(second, 1)
        assert result['status'] == 'resolved' and not first.done()
        assert not engine._trustee_active and not a.is_ai and not b.is_ai
        first.cancel()
        try:
            await first
        except asyncio.CancelledError:
            pass
    asyncio.run(run())
