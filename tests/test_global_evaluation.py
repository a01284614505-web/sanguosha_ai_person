"""Offline integration checks for the single-call decision path."""
import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from game_engine import MainEngine
from game_engine.mode_registry import MODE_REGISTRY
from game_engine.protocol import ENGINE_EVENT
from game_engine.public_situation import build_public_situation
from game_engine.recovery import dump_engine, restore_engine
from game_engine.state_manager import Phase


def table(mode="5人身份局"):
    spec = MODE_REGISTRY[mode]
    engine = MainEngine(MainEngine.normalize_config({
        "mode": mode, "ais": [{"name": "AI"+str(i)} for i in range(spec.ai_count)]
    }))
    state = engine.game_state
    for p, role in zip(state.players, spec.identities):
        p.identity = role
        p.identity_revealed = spec.identities_public or role == "lord"
    state.current_player = state.players[1]
    state.current_player_index = 1
    state.current_phase = Phase.PLAY
    return engine


def report(e, **kwargs):
    return e.position_memory.evaluate(e, e.game_state.players[1], build_public_situation(e), **kwargs)


@pytest.mark.parametrize("mode", MODE_REGISTRY)
def test_one_request_per_play_in_all_modes(mode):
    e = table(mode)
    p = e.game_state.players[1]
    p.ai_config["api_key"] = "offline"
    actions = e.get_available_actions(p)
    mock = AsyncMock(return_value=json.dumps({"action_index": len(actions)-1, "target_ids":[]}))
    with patch.object(e.ai_decision, "_call_with_session", mock):
        decision = asyncio.run(e.ai_decision.make_decision(p, actions))
    assert decision["action"]["type"] == "end_phase" and not e.ai_decision.last_failure[p.id]
    mock.assert_awaited_once()
    prompt = mock.await_args.args[-1]
    assert "【全局推演】" in prompt and "notes 必填" not in prompt
    assert "候选最佳目标" in prompt and "折现资源差" in prompt
    if MODE_REGISTRY[mode].identities_public:
        assert "倾向" not in report(e)


def test_private_permutation_chat_and_rollback():
    e = table()
    s = e.game_state
    lord, viewer, a, b, c = s.players
    before = report(e)
    a.identity, c.identity = c.identity, a.identity
    a.hand[0], b.hand[0] = b.hand[0], a.hand[0]
    asyncio.run(e.emit(ENGINE_EVENT.CHAT, text="我是反贼"))
    assert report(e) == before
    entry = e.ledger.record(1, a.id, lord.id, "hostile", "杀")
    assert report(e) != before
    known = ("lord", viewer.identity, None, None, None)
    beliefs = e.position_memory.infer(MODE_REGISTRY[s.mode], tuple(p.id for p in s.players), known)
    assert beliefs[a.id]["rebel"] > beliefs[b.id]["rebel"]
    assert sum(row.get("rebel",0) for row in beliefs.values()) == pytest.approx(2)
    e.ledger.remove([entry])
    assert report(e) == before


def test_multiplayer_no_model_needed_for_updates_and_recovery():
    e = table("8人身份局")
    e.multiplayer_mode = True
    p = e.game_state.players[3]
    p.is_ai = False
    e.ledger.record(1, p.id, e.game_state.players[0].id, "hostile", "杀")
    asyncio.run(e.draw_cards(p, 7))
    assert len(e.position_memory.recent) == 5
    assert e.position_memory.cursor == 1
    old = report(e)
    data = json.loads(json.dumps(dump_engine(e)))
    assert report(restore_engine(data, MainEngine)) == old
    del data["position_memory"]
    assert "全局推演" in report(restore_engine(data, MainEngine))


def test_pair_group_hidden_and_response():
    e = table("2v2")
    a, me, b, ally = e.game_state.players
    actions = [{"type":"play_card", "card":{"name":"杀"},
                "valid_target_groups":[[a.id, b.id],[ally.id]]},
               {"type":"play_card", "card":{"name":"借刀杀人"},
                "valid_target_pairs":[[ally.id,b.id]]}]
    text = report(e, actions=actions)
    assert "#0→1,3" in text and "#1→4,3" in text
    opt = {"kind":"choose_cards", "options":[{"card":a.hand[0]}], "hidden_indices":[0]}
    assert "保留值" not in report(e, request=opt)
    req = {"requested_name":"无懈可击", "options":[],
           "context":{"card_name":"过河拆桥", "targets":[ally], "layer":1}}
    assert "本层抵消净值+" in e.ai_decision.build_response_prompt(me, req)
    req["context"]["layer"] = 2
    assert "本层抵消净值-" in report(e, request=req)


def test_old_rankings_leave_window_but_recorded_calls_keep_their_evidence():
    e = table()
    p = e.game_state.players[1]
    ai = e.ai_decision
    msg = ai.build_decision_turn_message(p, [{"type":"end_phase"}])
    first = ai.push_user(p, msg)
    ai.push_assistant(p, '{"action_index":0}')
    second = ai.push_user(p, msg)
    assert "全局推演" in first[-1]["content"]
    assert sum("【全局推演】" in m["content"] for m in second) == 1
    assert second[-2]["content"] == '{"action_index":0}'


def test_recent_evidence_outweighs_old_and_public_updates_without_a_model():
    e = table()
    lord, _, a, b, _ = e.game_state.players
    for p in (a,b):
        e.ledger.record(1,p.id,lord.id,"friendly","仁德")
    e.ledger.record(1,a.id,lord.id,"hostile","杀")
    for _ in range(10):
        e.ledger.record_group(1,b.id,"五谷丰登")
    e.ledger.record(1,b.id,lord.id,"hostile","杀")
    e._observe_position()
    assert e.position_memory.public_balance
    ids, known = e.position_memory.public_key
    dist = e.position_memory.infer(MODE_REGISTRY[e.game_state.mode], ids, known)
    assert dist[b.id]["rebel"] > dist[a.id]["rebel"]
