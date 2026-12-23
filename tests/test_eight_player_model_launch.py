"""Eight-seat model play is exercised offline through the real engine and gateway contract."""
import asyncio
import json
import random
from copy import deepcopy

import pytest

from game_engine import MainEngine
from game_engine.config_validator import normalize_config
from game_engine.seats import player_of, seat_of
from game_engine.public_situation import build_public_situation
from game_engine.strategy_library import load_examples
from tests.test_plan_f3_eight_player import all_cards, config


def model_config(**overrides):
    return config(ais=[
        {"name": f"P{i}", "provider": "openai", "apiUrl": "http://localhost:1/v1",
         "apiKey": f"offline-test-key-{i}", "model": f"mock-seat-{i}"}
        for i in range(1, 8)
    ], **overrides)


def test_eight_model_prompt_has_composition_and_does_not_read_other_hidden_roles_or_hands():
    e = MainEngine(normalize_config(model_config()))
    state = e.game_state
    # Lord is internal player 3; public seat labels must rotate, not expose internal IDs as seats.
    roles = ["loyalist", "rebel", "rebel", "lord", "rebel", "spy", "loyalist", "rebel"]
    for p, role in zip(state.players, roles):
        p.identity, p.identity_revealed = role, role == "lord"
    state._public_seats = None
    viewer = state.players[1]
    ai = e.ai_decision
    ai.reset_session(viewer.id)
    before_static = ai.get_session(viewer)["messages"][1]["content"]
    assert "本局模式：8人身份局" in before_static
    assert all(s in before_static for s in ("主公1名", "忠臣2名", "反贼4名", "内奸1名"))
    assert all(f"{i}号 " in before_static for i in range(1, 9))
    assert "1号 P3（主公）" in before_static
    assert seat_of(state, viewer.id) == 7
    assert player_of(state, 8).id == 2
    public_before = build_public_situation(e)
    a = {"type": "play_card", "card": {"name": "杀"}, "requires_target": True,
         "valid_targets": [2], "card_index": 0}
    prompt_before = ai.build_decision_turn_message(viewer, [a], reflection_only=True)
    # Permute two non-viewers' hidden roles/cards. Same publicly known facts, same private viewer.
    old, new = state.players[5], state.players[6]
    old.identity, new.identity = new.identity, old.identity
    old.hand[0], new.hand[0] = new.hand[0], old.hand[0]
    ai.reset_session(viewer.id)
    assert ai.get_session(viewer)["messages"][1]["content"] == before_static
    assert build_public_situation(e) == public_before
    assert ai.build_decision_turn_message(viewer, [a], reflection_only=True) == prompt_before
    assert ai.parse_ai_response('{"action_index":0,"target_ids":[8]}', viewer, [a])["target_ids"] == [2]
    assert ai.last_failure[viewer.id] is None
    ai.parse_ai_response('{"action_index":0,"target_ids":[9]}', viewer, [a])
    assert ai.last_failure[viewer.id] == "ValueError"
    assert all("唯一忠臣" not in row["condition"] for row in load_examples("loyalist"))


def install_fake_gateway(engine, monkeypatch, tmp_path):
    """Use the rules AI as a deterministic oracle, returning model-shaped JSON.
    The consumer still builds, submits, parses and validates every model request.
    No actual network; no new model-quality claims.
    """
    ai = engine.ai_decision
    ai.cache_stats_path = str(tmp_path / "model-cache.jsonl")
    pending = {}
    calls = []
    errors = []

    class FakeGateway:
        async def call_ai(self, **kw):
            pid = int(kw["model"].rsplit("-", 1)[-1])
            assert kw["api_key"] == f"offline-test-key-{pid}"
            assert kw["base_url"] == "http://localhost:1/v1"
            messages = deepcopy(kw["messages"])
            kind, payload = pending[pid]
            calls.append((pid, kind))
            if kind == "hero":
                assert "【选将】8人身份局" in messages[-1]["content"]
                assert "忠臣2" in messages[-1]["content"]
            else:
                # Per-seat static prefix follows the actual mode; own role known only locally.
                assert "本局模式：8人身份局" in messages[1]["content"]
                assert "【引擎权威当前公开状态】" in messages[-1]["content"]
            return json.dumps(payload), {}

    ai.gateway = FakeGateway()
    def checked(kind, original, chooser):
        async def method(player, arg):
            if player.id not in range(1, 8):
                return await original(player, arg)
            chosen = chooser(player, arg)
            pending[player.id] = (("hero" if kind == "choice" and arg.get("kind") == "choose_hero" else kind), chosen)
            try:
                output = await original(player, arg)
                if ai.last_failure.get(player.id):
                    errors.append((player.id, kind, ai.last_failure[player.id]))
                return output
            finally:
                pending.pop(player.id)
        return method

    def play(player, actions):
        picked = ai.simple_ai_decision(player, actions)
        action = picked["action"]
        index = actions.index(action)
        return {"action_index": index, "target_ids": [seat_of(engine.game_state, pid) for pid in picked["target_ids"]],
                "reasoning": "mock legal response"}

    def respond(player, request):
        picked = ai.simple_response_decision(player, request)
        if picked is None:
            picked = len(request["options"]) - 1
        return {"option_index": picked}

    def choose(player, request):
        return {"option_indices": ai.simple_choice_decision(player, request)}

    monkeypatch.setattr(ai, "make_decision", checked("play", ai.make_decision, play))
    monkeypatch.setattr(ai, "make_response_decision", checked("respond", ai.make_response_decision, respond))
    monkeypatch.setattr(ai, "make_choice_decision", checked("choice", ai.make_choice_decision, choose))
    return calls, errors


@pytest.mark.parametrize("draft", ["free", "standard"])
def test_eight_player_mixed_human_trustee_and_seven_model_seats_complete(monkeypatch, tmp_path, draft):
    async def scenario():
        random.seed(20261020)
        e = MainEngine(normalize_config(model_config(
            hero_draft=draft, chat={"enabled": False}, ai_ablation={"paired_rollout": False},
            identity_card={"use": True, "identity": "loyalist"},
        )))
        calls, errors = install_fake_gateway(e, monkeypatch, tmp_path)
        assert e.game_state.players[1].ai_config["api_key"] == "offline-test-key-1"
        assert e.game_state.players[7].ai_config["api_key"] == "offline-test-key-7"
        assert all(e.chat_director.eligible(p) for p in e.game_state.players[1:])
        e.set_trustee(True, source="rules")
        invalid, ends = [], []
        original = e.execute_action

        async def checked(player, action, target_ids=None):
            result = await original(player, action, target_ids)
            if not result and not (action.get("skill_name") == "激将" and action.get("variant") == "borrow_sha"):
                invalid.append((player.id, action, target_ids))
            return result

        e.execute_action = checked
        e.on("game_end", lambda **data: ends.append(data))
        winner = await e.run()
        assert winner in {"lord", "rebel", "spy", "draw"}
        assert len(ends) == 1 and not invalid and not errors
        assert {p for p, kind in calls if kind == "play"} == set(range(1, 8))
        assert any(kind == "respond" for _, kind in calls)
        assert any(kind == "choice" for _, kind in calls)
        if draft == "standard":
            assert {p for p, kind in calls if kind == "hero"} == set(range(1, 8))
            assert len(e.draft_record) == 8
            assert len({row["chosen"] for row in e.draft_record}) == 8
            assert all(len(row["candidates"]) == 3 for row in e.draft_record if row["identity"] != "lord")
        else:
            assert not any(kind == "hero" for _, kind in calls)
        ids = [card.id for card in all_cards(e.game_state)]
        assert len(ids) == len(set(ids)) == 108
        print("model fixture", draft, winner, e.completed_turns, len(calls))
    asyncio.run(scenario())
