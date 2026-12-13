import asyncio

from game_engine import MainEngine
from game_engine.state_manager import Card, Phase


def position():
    engine = MainEngine({"ais": [{"name": str(i)} for i in range(4)]})
    s = engine.game_state
    lord, actor, ally, enemy, other = s.players
    for p, role in zip(s.players, ("lord", "loyalist", "loyalist", "rebel", "spy")):
        p.identity, p.identity_revealed = role, p is lord
        p.hand.clear()
        p.equipment.clear()
        p.hp = 3
        p.hero = {}
    s.current_player, s.current_phase = actor, Phase.PLAY
    lord.hp = 1
    actor.ai_config["api_key"] = ""
    actor.hand.append(Card("jd", "借刀杀人", "club", 2, "trick"))
    ally.equipment["weapon"] = Card("a", "青龙偃月刀", "club", 3, "equip")
    other.equipment["weapon"] = Card("b", "麒麟弓", "heart", 5, "equip")
    engine.ledger.record(1, ally.id, lord.id, "friendly", "桃")
    for p in (enemy, other):
        engine.ledger.record(1, p.id, lord.id, "hostile", "杀")
    return engine, actor, ally, enemy, other


def decide(e, a):
    actions = e.get_available_actions(a)
    result = asyncio.run(e.ai_decision.make_decision(a, actions))
    assert result["action"] in actions
    if result["action"].get("valid_target_pairs"):
        assert result["target_ids"] in result["action"]["valid_target_pairs"]
    return result["target_ids"]


def test_disarm_hostile_owner_without_hitting_lord():
    e, a, ally, enemy, other = position()
    assert decide(e, a) == [other.id, enemy.id]
    ally.identity, enemy.identity = enemy.identity, ally.identity
    assert decide(e, a) == [other.id, enemy.id]


def test_two_empty_enemies_take_more_valuable_weapon():
    e, a, ally, enemy, other = position()
    enemy.equipment["weapon"] = other.equipment["weapon"]
    other.equipment["weapon"] = Card("c", "青釭剑", "club", 3, "equip")
    assert decide(e, a) == [enemy.id, other.id]


def test_no_free_disarm_of_friend():
    e, a, ally, enemy, other = position()
    other.equipment.clear()
    assert decide(e, a) == []


def test_attack_probability_changes_pair_without_reading_hidden_faces():
    e, a, ally, enemy, other = position()
    enemy.hp = 1
    for i in range(7):
        ally.hand.append(Card(str(i), "闪", "heart", 5, "basic"))
    assert decide(e, a) == [ally.id, enemy.id]
    for c in ally.hand:
        c.name = "杀"
    assert decide(e, a) == [ally.id, enemy.id]


def test_rende_protects_peach_and_supplies_lord():
    e = MainEngine(MainEngine.normalize_config({"ais": [{"name": str(i), "hero": {"id": hero}}
        for i, hero in enumerate(("liubei", "guanyu", "zhangfei", "machao"))]}))
    lord, a = e.game_state.players[:2]
    for p in e.game_state.players:
        p.identity_revealed = p is lord
    lord.identity, lord.hp, a.identity = "lord", 1, "loyalist"
    e.game_state.current_player, e.game_state.current_phase = a, Phase.PLAY
    a.ai_config["api_key"] = ""
    a.hp = a.max_hp
    a.hand = [Card("peach", "桃", "heart", 2, "basic"), Card("d", "闪", "club", 3, "basic")]
    actions = e.get_available_actions(a)
    result = asyncio.run(e.ai_decision.make_decision(a, actions))
    assert result["action"]["skill_name"] == "仁德"
    assert result["action"]["card_indices"] == [1]
    assert result["target_ids"] == [0]


def test_counterspell_does_not_restore_hostile_trick_on_self():
    e, a, *_ = position()
    ctx = {"targets": [a], "card_name": "决斗", "layer": 1}
    request = {"kind": "wuxie", "context": ctx, "options": [{"available": True}]}
    assert asyncio.run(e.ai_decision.make_response_decision(a, request)) == 0
    ctx["layer"] = 2
    assert asyncio.run(e.ai_decision.make_response_decision(a, request)) is None


def test_same_board_old_policy_and_new_policy():
    e, a, ally, enemy, other = position()
    e.game_config["ai_ablation"] = {"public_policy": False}
    assert decide(e, a) == [ally.id, 0]
    e.game_config["ai_ablation"]["public_policy"] = True
    assert decide(e, a) == [other.id, enemy.id]


def test_virtual_slash_refuses_to_hit_only_confirmed_ally():
    e, actor, ally, _, _ = position()
    skill = {"type": "use_skill", "skill_name": "武圣", "variant": "as_sha",
             "valid_targets": [ally.id], "requires_target": True}
    end = {"type": "end_phase"}
    assert e.ai_decision.simple_ai_decision(actor, [skill, end])["action"] == end


def test_disabling_armor_pair_ranking_still_keeps_hostile_slash_target():
    e = MainEngine(MainEngine.normalize_config({"mode": "2v2", "ais": [{}, {}, {}]}))
    actor, enemy, ally, _ = e.game_state.players
    actor.identity = ally.identity = "team_a"
    enemy.identity = "team_b"
    ally.identity_revealed = enemy.identity_revealed = True
    ally.hp = 1  # The generic fallback would pick this low-HP ally.
    e.game_config["ai_ablation"] = {"rule_slash_pairs": False}
    slash = {"type": "play_card", "card": {"name": "杀"}, "requires_target": True,
             "valid_targets": [ally.id, enemy.id]}
    assert e.ai_decision.simple_ai_decision(actor, [slash, {"type": "end_phase"}])["target_ids"] == [enemy.id]


def test_rule_ai_uses_peach_on_public_teammate_not_enemy_or_hidden_role():
    for mode, n, role, hostile in (("2v2", 3, "team_a", "team_b"),
                                   ("斗地主", 2, "farmer", "landlord")):
        e = MainEngine(MainEngine.normalize_config({"mode": mode, "ais": [{} for _ in range(n)]}))
        actor, teammate, enemy = e.game_state.players[:3]
        actor.identity = teammate.identity = role
        enemy.identity = hostile
        teammate.identity_revealed = enemy.identity_revealed = True
        req = {"kind": "dying", "context": {"target": teammate}, "options": [{"available": True}]}
        assert e.ai_decision.simple_response_decision(actor, req) == 0
        teammate.identity_revealed = False
        assert e.ai_decision.simple_response_decision(actor, req) is None
        req["context"]["target"] = enemy
        assert e.ai_decision.simple_response_decision(actor, req) is None
