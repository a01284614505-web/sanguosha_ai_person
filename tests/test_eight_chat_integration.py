"""Eight-player source launch: actual chat entry, public seats and bounded continuation."""
import asyncio
import random

from game_engine import MainEngine
from game_engine.config_validator import normalize_config
from game_engine.seats import seat_of, player_of
from tests.test_plan_f3_eight_player import config
from tests.test_t3a_chat_director import Clock, settle


def test_eight_player_named_then_implicit_conversation_with_seat_specific_model():
    async def scenario():
        engine = MainEngine(normalize_config(config(
            chat_level="normal",
            ais=[{"name": f"P{i}", "provider": "openai", "model": f"mock-{i}",
                  "apiKey": f"offline-chat-key-{i}", "apiUrl": "http://localhost:1/v1"}
                 for i in range(1, 8)],
        )))
        roles = ["loyalist", "rebel", "rebel", "lord", "rebel", "spy", "loyalist", "rebel"]
        for p, role in zip(engine.game_state.players, roles):
            p.identity, p.identity_revealed = role, role == "lord"
        engine.game_state._public_seats = None
        clock = Clock()
        engine.time_source = clock
        d = engine.chat_director
        d.rng = random.Random(23)
        d.human_debounce_seconds = 0
        engine.ai_spectate = False
        calls = []
        class Gateway:
            async def call_ai(self, **kwargs):
                calls.append(kwargs)
                reply = "我还真想喝杯热茶" if len(calls) == 1 else "给我也倒一杯呗"
                return '{"say":"' + reply + '"}', {"prompt_tokens": 30, "completion_tokens": 8}
        d.gateway = Gateway()
        ai = engine.ai_decision
        original_sessions = set(ai._sessions)
        try:
            eighth = player_of(engine.game_state, 8)
            assert eighth.id != 0 and eighth.is_ai
            await engine.submit_chat(0, "八号，打完要不要喝茶？")
            await settle()
            assert len(calls) == 1
            assert calls[0]["model"] == f"mock-{eighth.id}"
            assert "热茶" in engine.table_chat[-1]["text"]
            # No explicit seat/name was said in the reply: only the new implicit continuation can create this call.
            clock.t += 7
            d.tick()
            await settle()
            assert len(calls) == 2
            assert calls[1]["model"] != calls[0]["model"]
            assert "打完要不要喝茶" in calls[1]["messages"][-1]["content"]
            assert "我还真想喝杯热茶" in calls[1]["messages"][-1]["content"]
            board = next(s for s in calls[1]["messages"][-1]["content"].splitlines() if s.startswith("公开桌面："))
            assert all(f"{i}号" in board for i in range(1, 9))
            assert all(role not in board for role in ("反贼", "忠臣", "内奸"))
            clock.t += 7
            d.tick()
            await settle()
            assert len(calls) == 2  # normal mode permits only one extra reply per topic
            assert set(ai._sessions) == original_sessions
            assert [e["kind"] for e in engine.table_chat] == ["human", "ai", "ai"]
        finally:
            d.shutdown()
    asyncio.run(scenario())
