import asyncio

from game_engine import MainEngine
from game_engine.chat_director import ChatDirector, ChatTask
from game_engine.recovery import dump_engine, restore_engine
from game_engine.table_persona import decision_style, persona_for
from tests.test_t3a_chat_director import make_engine, seats


def test_random_draw_once_per_game_is_recovered_and_never_public(monkeypatch):
    draws = iter(["fox", "dry"])
    monkeypatch.setattr("game_engine.table_persona.secrets.choice", lambda _: next(draws))
    config = {"mode": "5人身份局", "ais": [{"persona": "random"}] + [{} for _ in range(3)]}
    e = MainEngine(config)
    e.game_id = "voice"
    p = seats(e)[1]
    assert p.ai_config["_persona_draw"] == "fox"
    e.update_ai_config(1, {"persona": "random", "temperature": 1})
    assert "_persona_draw" not in e.serialize()["players"][1]["ai_config"]
    restored = restore_engine(dump_engine(e), MainEngine)
    assert persona_for(seats(restored)[1]) == persona_for(p)
    assert seats(MainEngine(config))[1].ai_config["_persona_draw"] == "dry"


def test_custom_style_is_limited_to_chat_and_only_editable_by_owner_in_view():
    e, _, _ = make_engine()
    p = seats(e)[1]
    assert len({persona_for(ai) for ai in seats(e)[1:]}) == 4
    e.update_ai_config(1, {"persona": "custom", "persona_text": "嘴硬\n" + "哈" * 200})
    messages = e.chat_director.chat_messages(p, "接话")
    assert len(p.ai_config["persona_text"]) == 160
    assert "嘴硬" in messages[-1]["content"] and "嘴硬" not in str(messages[:-1])
    assert "嘴硬" not in str(e.serialize(viewer_id=None)) and "嘴硬" in str(e.serialize())
    assert not decision_style(p)
    e.update_ai_config(1, {"persona": "none"})
    assert not decision_style(p) and not persona_for(p).voice
    assert "嘴硬" not in str(e.chat_director.chat_messages(p, "接话"))
    e.update_ai_config(1, {"persona": "fox"})
    assert "隐藏立场" in decision_style(p)


def test_promises_and_rescues_survive_recent_chatter_only_at_this_table():
    e, _, _ = make_engine()
    async def setup():
        await e._record_table_chat(1, "P1", "ai", "我欠你一条命")
        for i in range(10):
            await e._record_table_chat(0, "P0", "human", f"闲聊{i}")
    asyncio.run(setup())
    e.ledger.record(1, 0, 1, "friendly", "桃", 3)
    for _ in range(5):
        e.ledger.record(2, 3, 4, "hostile", "杀")
    tail = e.chat_director.build_tail(seats(e)[1], "接话")
    assert "我欠你一条命" in tail and "闲聊0" not in tail and "桃→2号" in tail
    fresh, _, _ = make_engine()
    assert "我欠你一条命" not in fresh.chat_director.build_tail(seats(fresh)[1], "接话")


def test_malformed_reasoning_and_repeated_speech_are_not_published():
    for raw in ('{"intent":"秘密","say":"还', '{"say":42}', '分析：我应该装忠', '<think>秘密', '根据当前局势，建议'):
        assert ChatDirector.parse_say(raw) == ""
    assert ChatDirector.parse_say('<think>秘密</think>{"say":"猜呀"}') == "猜呀"
    e, clock, gateway = make_engine()
    task = ChatTask(1, "human", "接话", clock(), 1, 10)
    gateway.reply = "还要我怎么还？"
    assert asyncio.run(e.chat_director.execute(task))
    gateway.reply = "还要我怎么还！"
    assert not asyncio.run(e.chat_director.execute(task))
    assert len(gateway.calls) == 2 and len(e.table_chat) == 1
