"""嘲讽沿用聊天预算，不参与决策或触发无限接话。"""
import asyncio

import pytest

from game_engine.state_manager import Card
from tests.test_t3a_chat_director import make_engine, seats, settle


@pytest.mark.parametrize("level,banter,enabled", [
    ("quiet", "spicy", True), ("normal", "off", True), ("normal", "normal", False),
])
def test_no_automatic_taunt_when_disabled(level, banter, enabled):
    e, _, gateway = make_engine(level)
    e.game_config["banter_level"] = banter
    e.chat_enabled = enabled

    async def scenario():
        e.chat_director.on_slash_stopped(*seats(e)[:2], "被闪掉", dramatic=True)
        e.ledger.record(1, 1, 0, "friendly", "救援", 3)
        e.ledger.record(1, 0, 1, "hostile", "杀")
        await settle()

    asyncio.run(scenario())
    assert not gateway.calls


def test_armor_event_uses_actual_target_and_does_not_start_another_chain():
    e, _, gateway = make_engine(keyed=(1, 2))
    src, dst = seats(e)[:2]
    dst.equipment["armor"] = Card("shield", "仁王盾", "club", 2, "equipment")
    gateway.reply = "三号你看他"
    event = dict(player=src, target=dst, card=Card("c", "杀", "club", 4, "basic"),
                 baseDamage=1, shanRequired=1)

    async def scenario():
        assert await e.card_system._sha_effect(event)
        await settle()
        assert not e.chat_director._queue

    asyncio.run(scenario())
    assert len(gateway.calls) == 1 and gateway.calls[0]["model"] == "m1"
    assert "被防具挡住" in gateway.calls[0]["messages"][-1]["content"]


def test_banter_budgets_and_reversal():
    e, clock, gateway = make_engine(keyed=(1, 2, 3))
    d = e.chat_director
    human, a, b, c = seats(e)[:4]

    async def scenario():
        d.on_slash_stopped(human, a, "被闪掉")
        assert not d._inflight
        await e._record_table_chat(0, human.name, "human", "你没闪了吧")
        d.on_slash_stopped(human, a, "被闪掉")
        await settle()
        tail = gateway.calls[0]["messages"][-1]["content"]
        assert tail.count("你没闪了吧") == 1 and "回敬1号" in tail
        clock.t += 20
        d.on_slash_stopped(human, b, "被闪掉", dramatic=True)
        assert len(gateway.calls) == 1 and not d._inflight
        e.game_config["banter_level"] = "spicy"
        d.on_slash_stopped(a, human, "被闪掉")
        assert not d._inflight
        d.on_slash_stopped(b, human, "被闪掉")
        await settle()
        assert "翻车的是你自己" in gateway.calls[1]["messages"][-1]["content"]
        clock.t += 20
        d.on_slash_stopped(c, human, "被闪掉")
        assert not d._inflight
        e.game_state.round_number += 1
        e.ledger.record(2, c.id, a.id, "friendly", "救援", 3)
        e.ledger.record(2, a.id, c.id, "hostile", "杀")
        await settle()
        assert "4号救过2号" in gateway.calls[2]["messages"][-1]["content"]
        assert len(gateway.calls) == 3

    asyncio.run(scenario())


def test_pending_human_boast_and_dodge_share_one_reply():
    e, clock, gateway = make_engine("lively", keyed=(1, 2))
    d = e.chat_director
    d.human_debounce_seconds = 3

    async def scenario():
        await e.submit_chat(0, "没闪了吧？")
        d.on_slash_stopped(seats(e)[0], seats(e)[2], "被闪掉")
        assert not d._inflight
        clock.t += 3
        d.tick()
        await settle()
        d.shutdown()

    asyncio.run(scenario())
    assert len(gateway.calls) == 1 and gateway.calls[0]["model"] == "m2"
    assert "被闪掉" in gateway.calls[0]["messages"][-1]["content"]
