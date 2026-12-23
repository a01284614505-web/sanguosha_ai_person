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
           "context":{"card_name":"过河拆桥", "targets":[b], "layer":1}}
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


def test_directional_evidence_and_reserve_on_the_luna_midgame():
    # Same observed pattern as the midgame. No unrevealed role is an input.
    e = table()
    lord, actor, ally, unsure, guard = e.game_state.players
    actor.identity = "rebel"
    for a,b,kind in [(lord,ally,"hostile"), (ally,lord,"hostile"),
                     (guard,lord,"protect"), (lord,ally,"protect"),
                     (unsure,guard,"hostile"), (actor,guard,"hostile"),
                     (guard,actor,"hostile"), (guard,unsure,"hostile"),
                     (lord,ally,"hostile"), (lord,ally,"hostile"), (lord,unsure,"hostile")]:
        e.ledger.record(1,a.id,b.id,kind,"公开行为")
    board = e.position_memory.project(e,actor,build_public_situation(e))
    assert board.roles[ally.id]["rebel"] > board.roles[unsure.id]["rebel"]
    assert board.side[ally.id] > 0 > board.side[unsure.id]


def test_paired_lookahead_is_private_reproducible_and_budgeted():
    import random
    from game_engine import decision_rollout
    from tests.test_local_tactical_simulation import scene
    e, p, _, c = scene(hand=[("杀","heart"),("杀","spade")],enemy=[("闪","heart")],
                       rescuer=[("桃","heart")],top=[("酒","spade"),("杀","diamond")])
    actions = e.get_available_actions(p)
    def run():
        board = e.position_memory.project(e,p,build_public_situation(e))
        before = dump_engine(e)
        rng = random.getstate()
        with patch.object(e,"emit",side_effect=AssertionError("live event")), \
             patch("game_engine.ai_decision.AIGateway.call_ai",side_effect=AssertionError("model")):
            rows = asyncio.run(decision_rollout.compare(e,p,actions,board,samples=3))
            assert rows and all(r[1]==3 for r in rows)
            assert not asyncio.run(decision_rollout.compare(e,p,actions,board,seconds=0))
        assert dump_engine(e)==before and rng==random.getstate()
        return rows
    first = run()
    c.hand[0], e.game_state.deck[0] = e.game_state.deck[0], c.hand[0]
    c.identity,e.game_state.players[3].identity = e.game_state.players[3].identity,c.identity
    assert first == run()


def test_fanjian_suit_probability_and_distinct_costs():
    from tests.test_local_tactical_simulation import scene
    e,p,t,_ = scene(hero="zhouyu",hand=[("杀","club"),("闪","heart")],enemy=[("杀","club")])
    actions = e.get_available_actions(p)
    board = e.position_memory.project(e,p,build_public_situation(e))
    offers = [a for a in actions if a.get("skill_name") == "反间"]
    assert len(offers)==2
    assert "100%" in board.score(offers[0],[t.id])[1]
    assert "0%" in board.score(offers[1],[t.id])[1]
    assert len([r for r in board.shortlist(actions)[0] if "反间" in r.reason]) == 1


def test_views_precomputed_and_actor_signal_not_learned_from_hidden_roles():
    e = table("8人身份局")
    state = e.game_state
    lord, viewer, ally, other = state.players[:4]
    e.ledger.record(1, other.id, lord.id, "hostile", "杀")
    e._observe_position()
    memory = e.position_memory
    ids, known = memory.public_key
    for i in range(1,8):
        for role in ("rebel","spy","loyalist"):
            key = (state.mode,ids,known[:i]+(role,)+known[i+1:])
            assert memory.cache[key][ids[i]][role] == pytest.approx(1)
    menu = [{"type":"play_card","card":{"name":"杀"},"valid_targets":[lord.id]},
            {"type":"end_phase"}]
    before = report(e,actions=menu)
    assert "策略假设" in before and "后约" in before
    ally.identity,other.identity = other.identity,ally.identity
    assert report(e,actions=menu)==before
    assert len(e.ledger.entries)==1


def test_negative_hp_rescue_and_skill_prompt():
    e = table("2v2")
    target = e.game_state.players[3]
    target.hp = -1
    req = {"kind":"dying","requested_name":"桃","context":{"target":{"id":target.id}}}
    assert "尚需2点回复" in report(e,request=req)
    req = {"kind":"confirm","skill_name":"遗计"}
    assert "发动可补资源" in report(e,request=req)


def test_eight_seat_harvest_branch_and_real_gateway_budget():
    from scripts.compare_global_decisions import Budget, match
    async def choose_peach(**kwargs):
        # Rules AI changes the opening sequence, so the heal is not always menu item 2.
        prompt = kwargs["messages"][-1]["content"]
        menu = prompt.split("合法操作列表（索引从0开始）：\n", 1)[1].split("\n\n", 1)[0]
        peach = next(line for line in menu.splitlines() if "使用手牌" in line and "【桃】" in line)
        return json.dumps({"action_index": int(peach.split(".", 1)[0]), "target_ids": []}), {}

    gateway = AsyncMock(side_effect=choose_peach)
    with patch.dict("os.environ", SANGUOSHA_TACTICS_API_KEY="offline-test",
                   SANGUOSHA_TACTICS_API_URL="https://example.invalid/v1"), \
         patch("game_engine.ai_decision.AIGateway.call_ai",gateway), \
         patch("game_engine.decision_rollout.monotonic", return_value=0.0), \
         patch("game_engine.local_tactical_simulation.monotonic", return_value=0.0):
        # Deterministic synthetic path; the separate zero-second budget test covers expiry.
        row = asyncio.run(match("8人身份局",2001,True,Budget(1),"offline",5,1))
    assert row["calls"] == 1 and row["invalid"] == 0
    assert row["plays"][0]["paired"]
    assert row["plays"][0]["action"] == "桃"
    assert row["plays"][0]["delta_hp_hand"][row["actor"]] == [1, -1]
    assert "offline-test" not in json.dumps(row)


def test_skill_cost_lines_bind_action_number_to_card_not_hand_index():
    from tests.test_local_tactical_simulation import scene
    e,p,_,_ = scene(hero="huatuo",hand=[("杀","club"),("朱雀羽扇","diamond")])
    p.hp=2
    menu=e.get_available_actions(p)
    msg=e.ai_decision.build_decision_turn_message(p,menu)
    for i,action in enumerate(menu):
        if action.get("skill_name")=="青囊":
            paid = p.hand[action["card_indices"][0]]
            expected = "弃黑【杀】，余牌红【朱雀羽扇】" if paid.name=="杀" else "弃红【朱雀羽扇】，余牌黑【杀】"
            assert f"选 action_index={i} 将{expected}" in msg
    assert "本阶段不能再青囊" in msg
