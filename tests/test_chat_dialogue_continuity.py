"""对话延续：只使用假网关和假时钟，不消费真实模型额度。"""
import json

import pytest

from tests.test_t3a_chat_director import FakeGateway, ai_lines, make_engine, run, settle


class ScriptedGateway(FakeGateway):
    def __init__(self, scripted):
        super().__init__()
        self.scripted = iter(scripted)
        self.on_call = lambda: setattr(self, "reply", json.dumps({"say": next(self.scripted)}, ensure_ascii=False))


def test_ordinary_unnamed_reply_has_a_natural_followup_and_keeps_the_topic():
    e, clock, gateway = make_engine("normal", keyed=(1, 2, 3), gateway=ScriptedGateway([
        "这手打得有点狠", "还好我留了一张闪",
    ]))
    d = e.chat_director
    e.ledger.record(d._round(), 1, 2, "hostile", "杀")
    e.notes.ensure(3)
    e.notes.update(3, {"4": {"guess": "rebel", "conf": "高", "why": "别人私有笔记哨兵"}})

    async def scenario():
        await e.submit_chat(0, "二号，你觉得刚才那手怎么样")
        await settle()
        assert len(gateway.calls) == 1
        assert len(d._queue) == 1
        assert d._queue[0].speaker_id == 2
        clock.t += 6
        d.tick()
        await settle()
        assert [v["from_id"] for v in ai_lines(e)] == [1, 2]
        assert len(gateway.calls) == 2
        tail = gateway.calls[-1]["messages"][-1]["content"]
        assert "没有点名" in tail
        assert tail.count("这手打得有点狠") == 1
        assert tail.count("你觉得刚才那手怎么样") == 1
        assert "别人私有笔记哨兵" not in tail
        assert not d._queue
        d.shutdown()

    run(scenario())


def test_multiple_initial_replies_share_a_strict_lively_budget():
    e, clock, gateway = make_engine("lively", keyed=(1, 2, 3, 4), gateway=ScriptedGateway([
        "这局怎么这么难打", "我连着两轮没摸到桃", "谁叫你们都不让我出杀", "那你下轮来试试",
    ]))
    d = e.chat_director

    async def scenario():
        await e.submit_chat(0, "二号 三号，今天手气怎么样？")
        await settle()
        assert len(gateway.calls) == 2
        for _ in range(6):
            clock.t += 8
            d.tick()
            await settle()
        assert len(gateway.calls) == 4
        assert len(ai_lines(e)) == 4
        assert not d._queue
        d.shutdown()

    run(scenario())


def test_new_human_topic_discards_pending_old_AI_followup():
    e, clock, gateway = make_engine("normal", keyed=(1, 2, 3), gateway=ScriptedGateway([
        "这局怎么这么难打", "好",
    ]))
    d = e.chat_director

    async def scenario():
        await e.submit_chat(0, "二号上一轮怎么想的")
        await settle()
        assert len(d._queue) == 1
        await e.submit_chat(0, "二号，换个话题")
        await settle()
        clock.t += 8
        d.tick()
        await settle()
        assert len(gateway.calls) == 2
        assert not d._queue
        assert [v["text"] for v in ai_lines(e)] == ["这局怎么这么难打", "好"]
        d.shutdown()

    run(scenario())


def test_new_human_topic_discards_late_inflight_AI_followup():
    e, clock, gateway = make_engine("normal", keyed=(1, 2, 3), gateway=FakeGateway())
    d = e.chat_director

    # 管理旧接话链的测试不把新的人类请求交给同一假回复。
    async def precise_scenario():
        gateway.reply = '{"say":"这局怎么这么难打"}'
        await e.submit_chat(0, "二号说说")
        await settle()
        gateway.delay = .15
        gateway.reply = '{"say":"我来答你的上一个问题"}'
        clock.t += 6
        d.tick()
        await settle()
        assert d._inflight
        d.human_debounce_seconds = 3
        await e.submit_chat(0, "换个话题")
        await settle(.2)
        assert [v["text"] for v in ai_lines(e)] == ["这局怎么这么难打"]
        d.shutdown()

    run(precise_scenario())


@pytest.mark.parametrize("level,reply", [("quiet", "这手打得有点狠"), ("normal", "知道了")])
def test_quiet_and_acknowledgment_do_not_start_followups(level, reply):
    e, clock, gateway = make_engine(level, keyed=(1, 2), gateway=FakeGateway(reply=reply))
    d = e.chat_director

    async def scenario():
        await e.submit_chat(0, "二号你说")
        await settle()
        clock.t += 8
        d.tick()
        await settle()
        assert len(gateway.calls) == 1
        assert not d._queue
        d.shutdown()

    run(scenario())


def test_direct_question_without_mention_gets_a_response_even_if_model_returns_empty():
    e, _, gateway = make_engine("normal", keyed=(1,), gateway=FakeGateway(reply='{"say":""}'))
    async def scenario():
        await e.submit_chat(0, "你觉得怎么样？")
        await settle()
        assert len(gateway.calls) == 1
        assert ai_lines(e) and ai_lines(e)[0]["text"]
        assert "真人期待你回应" in gateway.calls[0]["messages"][-1]["content"]
        e.chat_director.shutdown()
    run(scenario())
