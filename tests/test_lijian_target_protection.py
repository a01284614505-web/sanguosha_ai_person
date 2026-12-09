"""A skill-created duel must respect the target's real protection before cost."""

import asyncio
from unittest.mock import AsyncMock
from game_engine import MainEngine
from game_engine.state_manager import Card, Phase


def test_lijian_does_not_offer_duel_against_empty_hand_kongcheng():
    game = MainEngine({
        "mode": "5人身份局", "player_name": "P0",
        "ais": [{"name": f"AI{i}"} for i in range(1, 5)],
    })
    actor, first, protected = game.game_state.players[:3]
    actor.hero = {"id": "diaochan"}
    first.hero = {"id": "guanyu"}
    protected.hero = {"id": "zhugeliang"}
    actor.hand[:] = [Card("lijian-cost", "闪", "club", 4, "basic")]
    protected.hand.clear()
    game.skill_manager.bind_engine(game)

    actions = game.skill_manager.get_actions(actor)
    assert not any(action.get("skill_name") == "离间"
                   and [first.id, protected.id] in action.get("valid_target_pairs", [])
                   for action in actions)

    protected.hand.append(Card("kongcheng-off", "杀", "spade", 7, "basic"))
    actions = game.skill_manager.get_actions(actor)
    assert any(action.get("skill_name") == "离间"
               and [first.id, protected.id] in action.get("valid_target_pairs", [])
               for action in actions)
    assert any(action.get("skill_name") == "离间"
               and [protected.id, first.id] in action.get("valid_target_pairs", [])
               for action in actions)


def test_lijian_accepts_ordered_targets_and_any_hand_card():
    game = MainEngine({"mode": "5人身份局", "ais": [{"name": f"AI{i}"} for i in range(4)]})
    actor, first, second = game.game_state.players[:3]
    actor.hero = {"id": "diaochan"}
    first.hero = {"id": "guanyu"}
    second.hero = {"id": "zhangfei"}
    actor.hand[:] = [Card(f"cost-{i}", "闪", "club", i + 1, "basic") for i in range(4)]
    game.skill_manager.bind_engine(game)
    game.game_state.current_player = actor
    game.game_state.current_phase = Phase.PLAY
    action = next(a for a in game.get_available_actions(actor)
                  if a.get("skill_name") == "离间" and a.get("card_indices") == [3])
    assert [second.id, first.id] in action["valid_target_pairs"]
    game.skill_manager.duel = AsyncMock()
    assert asyncio.run(game.execute_action(actor, action, [second.id, first.id]))
    game.skill_manager.duel.assert_awaited_once_with(second, first, "离间")


def test_lijian_reports_success_when_duel_ends_game_but_not_on_abort():
    async def scenario(abort):
        game = MainEngine({"mode": "5人身份局", "ais": [{"name": f"AI{i}"} for i in range(4)]})
        actor, first, second = game.game_state.players[:3]
        actor.hero = {"id": "diaochan"}
        first.hero = {"id": "guanyu"}
        second.hero = {"id": "zhangfei"}
        actor.hand[:] = [Card("cost", "闪", "club", 4, "basic")]
        game.skill_manager.bind_engine(game)
        game.game_state.current_player = actor
        game.game_state.current_phase = Phase.PLAY
        action = next(a for a in game.get_available_actions(actor) if a.get("skill_name") == "离间")

        async def finish_duel(*args):
            if abort:
                game._abort_reason = "player_end_game"
            else:
                game.game_state.game_over = True

        game.skill_manager.duel = finish_duel
        result = await game.execute_action(actor, action, [first.id, second.id])
        assert not actor.hand
        assert result is not abort

    asyncio.run(scenario(False))
    asyncio.run(scenario(True))
