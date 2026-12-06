import asyncio

import pytest

from game_engine.state_manager import Card
from test_local_tactical_simulation import scene


@pytest.mark.parametrize("armor,hand,old_loss,new_loss,new_hp", [
    ("仁王盾",[("杀","spade"),("杀","heart")],0,1,2),
    ("藤甲",[("杀","heart"),("杀","club","fire")],0,2,1),
    ("藤甲",[("杀","spade","thunder"),("杀","heart","fire")],1,2,1),
])
def test_slash_choice_has_measurable_damage_gain(armor, hand, old_loss, new_loss, new_hp):
    async def play(enabled):
        e, a, lord, *_ = scene(armor=armor, hand=hand)
        e.game_config["ai_ablation"]={"rule_slash_pairs":enabled}
        menu=e.get_available_actions(a)
        output=e.ai_decision.simple_ai_decision(a, menu)
        assert output["action"] in menu and output["target_ids"]==[lord.id]
        assert await e.execute_action(a,output["action"],output["target_ids"])
        return lord.hp
    old, new = (asyncio.run(play(flag)) for flag in (False, True))
    assert (3-old,3-new,new)==(old_loss,new_loss,new_hp)


def test_blocked_lord_redirects_to_an_effective_enemy_candidate():
    e, a, lord, _ = scene(armor="仁王盾",hand=[("杀","spade")])
    menu=e.get_available_actions(a)
    e.game_config["ai_ablation"]={"rule_slash_pairs":False}
    original=e.ai_decision.simple_ai_decision(a,menu)
    assert original["target_ids"]==[lord.id]
    e.game_config["ai_ablation"]["rule_slash_pairs"]=True
    chosen=e.ai_decision.simple_ai_decision(a,menu)
    assert chosen["action"] in menu
    assert chosen["target_ids"]!=[lord.id]
    target=next(p for p in e.game_state.players if p.id==chosen["target_ids"][0])
    hp=target.hp
    assert asyncio.run(e.execute_action(a,chosen["action"],chosen["target_ids"]))
    assert target.hp==hp-1 and lord.hp==3


def test_all_targets_immune_reserves_slash():
    e, a, lord, _=scene(armor="仁王盾", hand=[("杀","spade")])
    menu=e.get_available_actions(a)
    attack=next(x for x in menu if x.get("card",{}).get("name")=="杀")
    for p in e.game_state.players:
        if p.id in attack["valid_targets"]:
            p.equipment["armor"]=lord.equipment["armor"]
    chosen=e.ai_decision.simple_ai_decision(a,menu)
    assert chosen["action"]["type"]=="end_phase" and len(a.hand)==1


@pytest.mark.parametrize("weapon,armor,suit,expected_hp",[
    ("青釭剑","仁王盾","spade",2),
    ("朱雀羽扇","藤甲","heart",1),
])
def test_weapon_override_still_allows_candidate(weapon,armor,suit,expected_hp):
    e,a,lord,_=scene(armor=armor,hand=[("杀",suit)])
    a.equipment["weapon"]=Card("weapon",weapon,"heart",1,"equip")
    menu=e.get_available_actions(a)
    chosen=e.ai_decision.simple_ai_decision(a,menu)
    assert chosen["target_ids"]==[lord.id]
    assert asyncio.run(e.execute_action(a,chosen["action"],chosen["target_ids"]))
    assert lord.hp==expected_hp


def test_swap_hidden_cards_and_roles_does_not_change_choice():
    e,a,lord,p3=scene(armor="仁王盾",hand=[("杀","spade"),("杀","heart")],
                     enemy=[("杀","diamond")],rescuer=[("闪","club")])
    def decision():
        return e.ai_decision.simple_ai_decision(a,e.get_available_actions(a))
    old=decision()
    p3.hand,lord.hand=lord.hand,p3.hand
    p3.identity,e.game_state.players[3].identity=e.game_state.players[3].identity,p3.identity
    assert decision()==old

def test_chain_does_not_trigger_special_fire_preference():
    e,a,lord,_=scene(armor="藤甲",hand=[("杀","spade","thunder"),("杀","heart","fire")])
    lord.chained=True
    menu=e.get_available_actions(a)
    chosen=e.ai_decision.simple_ai_decision(a,menu)
    assert chosen["action"]["card"]["nature"]=="thunder"


def test_punish_empty_handed_lord_with_lethal_fire():
    async def play(enabled):
        e,a,lord,_=scene(armor="藤甲",hand=[("杀","heart"),("杀","club","fire")],hp=2)
        e.game_config["ai_ablation"]={"rule_slash_pairs":enabled}
        menu=e.get_available_actions(a)
        result=e.ai_decision.simple_ai_decision(a,menu)
        assert await e.execute_action(a,result["action"],result["target_ids"])
        return lord.alive,lord.hp
    assert asyncio.run(play(False))==(True,2)
    alive,hp=asyncio.run(play(True))
    assert not alive and hp==0
