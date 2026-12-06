import asyncio

import pytest

from game_engine import rule_turn_resources as policy
from game_engine.state_manager import Card, Phase
from scripts.verify_tactical_endgame import table, take


def fixture(hero="huatuo", *, enabled=True):
    e = table(["sunquan", hero, "zhenji", "zhangfei", "lvbu"])
    s = e.game_state
    lord, actor, enemy, second, _ = s.players
    lord.hp, actor.hp = 1, 2
    s.current_player, s.current_player_index, s.current_phase = actor, 1, Phase.PLAY
    e.game_config["ai_ablation"]["rule_turn_resources"] = enabled
    return e, lord, actor, enemy, second


def choose(e, actor):
    menu = e.get_available_actions(actor)
    pick = e.ai_decision.simple_ai_decision(actor, menu)
    assert pick["action"] in menu
    return pick


def test_reserving_last_red_card_saves_lord_after_real_discard_and_damage():
    async def run(enabled):
        e, lord, hua, enemy, _ = fixture(enabled=enabled)
        hua.flags["qingnang_locked"] = True
        hua.hand.append(take(e.game_state, "杀", "heart"))
        pick = choose(e, hua)
        assert await e.execute_action(hua, pick["action"], pick["target_ids"])
        if pick["action"]["type"] != "end_phase":
            e.game_state.current_phase = Phase.DISCARD
        await e.phase_controller.discard_phase()
        e.game_state.current_player, e.game_state.current_player_index = enemy, 2
        await e.card_system.damage(enemy, lord, 1)
        return pick["action"]["type"], lord.alive
    assert asyncio.run(run(False)) == ("play_card", False)
    assert asyncio.run(run(True)) == ("end_phase", True)


def test_still_attacks_with_black_slash_when_red_rescue_is_needed():
    e, lord, hua, enemy, _ = fixture()
    hua.flags["qingnang_locked"] = True
    hua.hand += [take(e.game_state, "杀", suit) for suit in ("heart", "spade")]
    pick = choose(e, hua)
    assert pick["action"]["card"]["suit"] == "spade" and pick["target_ids"] == [enemy.id]
    assert asyncio.run(e.execute_action(hua, pick["action"], pick["target_ids"]))
    assert policy.reserve_after_discard(e, hua) == 1


def test_takes_legal_immediate_heal_without_wasting_the_peach():
    e, lord, hua, _, _ = fixture()
    peach = take(e.game_state, "桃", "heart")
    cheap = take(e.game_state, "杀", "spade")
    hua.hand += [peach, cheap]
    pick = choose(e, hua)
    assert pick["action"]["skill_name"] == "青囊"
    assert pick["action"]["card_indices"] == [1] and pick["target_ids"] == [lord.id]
    assert asyncio.run(e.execute_action(hua, pick["action"], pick["target_ids"]))
    assert lord.hp == 2 and hua.hand == [peach]


def test_discard_protects_one_rescue_but_not_every_red_card():
    async def run(enabled):
        e, lord, hua, _, _ = fixture(enabled=enabled)
        s = e.game_state
        red = take(s, "过河拆桥", "heart")
        hua.hand += [red, take(s, "无懈可击", "spade"), take(s, "杀", "spade")]
        s.current_phase = Phase.DISCARD
        await e.phase_controller.discard_phase()
        return red in hua.hand, len(hua.hand)
    assert asyncio.run(run(False)) == (False, 2)
    assert asyncio.run(run(True)) == (True, 2)


@pytest.mark.parametrize("hp,role", [(1,"loyalist"),(2,"rebel"),(2,"spy")])
def test_self_heal_and_other_roles_unchanged(hp, role):
    e, lord, actor, _, _ = fixture("zhouyu")
    actor.hp, actor.identity = hp, role
    actor.hand.append(take(e.game_state, "桃", "heart"))
    assert choose(e, actor)["action"]["card"]["name"] == "桃"


def test_native_peach_is_reserved_without_huatuo():
    e, lord, actor, _, _ = fixture("zhouyu")
    actor.hand.append(take(e.game_state, "桃", "heart"))
    assert choose(e, actor)["action"]["type"] == "end_phase"


def test_wooden_ox_storage_keeps_rescue_available():
    e, lord, hua, _, _ = fixture()
    hua.flags["qingnang_locked"] = True
    hua.hand.append(take(e.game_state, "杀", "heart"))
    hua.equipment["treasure"] = Card("ox","木牛流马","diamond",5,"equip")
    pick = choose(e, hua)
    assert pick["action"]["skill_name"] == "木牛流马"
    assert policy.reserve_after_discard(e, hua, pick["action"]) == 1
    assert asyncio.run(e.execute_action(hua,pick["action"],pick["target_ids"]))
    assert not hua.hand and len(hua.treasure_cards) == 1
