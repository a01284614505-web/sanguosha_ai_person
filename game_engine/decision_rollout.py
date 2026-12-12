"""Bounded paired continuations for the global decision aid, never networked."""
import asyncio
from copy import deepcopy
from random import Random
from statistics import fmean
from time import monotonic

from . import local_tactical_simulation as local, opponent_model
from .global_evaluation import camp
from .phase_controller import PhaseController
from .rollout_logging import silent
from .seats import seat_map
from .state_manager import Phase


class Continuation(local._Simulation):
    """All cards and roles come from one seat's projected exchangeability pools."""

    def serialize(self, *args, **kwargs):
        # UI-only snapshots (turned-over turn, public harvest pool) have no
        # consumer in a simulation and must not traverse live room adapters.
        return {}

    async def finish(self, *, end=False):
        state = self.game_state
        actor = state.current_player
        if not end:
            for _ in range(5):
                self._tick()
                if not actor.alive or self.game_aborted:
                    break
                menu = self._after_unanswered_invitation(actor, self.get_available_actions(actor))
                if len(menu) <= 1:
                    break
                if actor.id != self.viewer_id:
                    menu = opponent_model.policy_menu(actor,menu,self.pressure[actor.id])
                decision = self.ai_decision.simple_ai_decision(actor, menu)
                action = decision["action"]
                if action["type"] == "end_phase":
                    break
                if not await self.execute_action(actor, action, decision.get("target_ids", [])):
                    raise local.Unsupported
        for phase in (Phase.DISCARD, Phase.END):
            if not actor.alive or self.game_aborted:
                return
            state.current_phase = phase
            await self._execute_phase_with_ui(phase)

    async def reply(self):
        state = self.game_state
        if self.game_aborted or not any(p.alive for p in state.players):
            return
        if state.current_player.flags.pop("extra_turn", False):
            actor = state.current_player
            actor.sha_count = 0
            actor.jiu_buff = actor.jiu_used_this_turn = False
        else:
            state.next_turn()
            actor = state.current_player
        if await self._consume_turned_over_turn(actor):
            return
        await self.skill_manager.on_turn_start(actor)
        for phase in (Phase.PREPARE, Phase.JUDGE, Phase.DRAW):
            if self.game_aborted or not actor.alive:
                return
            state.current_phase = phase
            await self._execute_phase_with_ui(phase)
        if self.game_aborted or not actor.alive:
            return
        state.current_phase = Phase.PLAY
        actor.sha_count = 0
        await self.finish(end=await self._skip_play_phase_if_needed(actor))

    def utility(self, hero):
        state = self.game_state
        own = camp(hero.identity)
        if state.game_over:
            return 15 if state.winner == own else -15
        if own == "spy" and not hero.alive:
            return -15
        live = [p for p in state.players if p.alive]
        def weight(p):
            if own == "spy":
                if p.id == hero.id:
                    return 1.
                return .6 if p.identity == "lord" and len(live)>2 else -.6
            return 1 if camp(p.identity) == own else -1
        return sum(weight(p)*(1.5 + p.hp + .35*(len(p.hand)+len(p.treasure_cards))
                   + .6*len(p.equipment) - .5*len(p.judge_area)) for p in live)


async def branch(capture, zones, roles, seed, deadline, viewer_id, skip, ledger, row, actions, pressure):
    sim = Continuation(capture, viewer_id, zones, roles, seed, deadline)
    sim.viewer_id, sim.pressure = viewer_id, pressure
    sim._paused = sim._trustee_active = sim.multiplayer_mode = False
    sim.phase_controller = PhaseController(sim.game_state, sim.skill_manager, engine=sim)
    sim.phase_controller.skip_phases.update(skip)
    sim.ledger.entries = list(ledger)
    sim.ledger._seq = ledger[-1].seq if ledger else 0
    hero = sim.game_state.current_player
    action = deepcopy(actions[row.index])
    end = action["type"] == "end_phase"
    if not end and not await sim.execute_action(hero, action, list(row.targets)):
        raise local.Unsupported
    await sim.finish(end=end)
    await sim.reply()
    return sim.utility(hero), int(not hero.alive)


async def compare(engine, viewer, actions, board, *, samples=5, seconds=.12, seed=0):
    """Choose distinct action families plus passing. Only report complete paired worlds."""
    if board is None or not board.worlds or not board.view or len(actions) < 2:
        return []
    arms, baseline = board.branches(actions)
    if not baseline or not arms:
        return []
    deadline = monotonic()+min(.15, seconds)
    rng = Random(seed)
    token = silent.set(True)
    try:
        capture = local._capture(engine, viewer, allow_relaxed=True)
        # Only the viewer knows their own turn counters. Never copy arbitrary flags.
        actor = next(p for p in capture[1] if p.id == viewer.id)
        actor.jiu_used_this_turn = getattr(viewer, "jiu_used_this_turn", False)
        for k in ("rende_targets","rende_count","rende_basic_available","rende_basic_used",
                  "qingnang_targets","qingnang_locked","muniu_stored_this_turn","jijiang_unanswered"):
            if k in viewer.flags:
                actor.flags[k] = deepcopy(viewer.flags[k])
        skips = set(engine.phase_controller.skip_phases)
        ledger = tuple(engine.ledger.entries)
        deals, weights = board.worlds
        results = []
        for _ in range(min(samples, 8)):
            if monotonic() >= deadline:
                break
            deal = rng.choices(deals, weights=weights)[0]
            roles = [role for p,role in zip(capture[1],deal) if p.identity is None]
            zones = local._deal(capture[0], capture[2], rng)
            shared = rng.getrandbits(64)
            policy_rng = Random(shared)
            pressure = {p.id: policy_rng.random()<board.style.get(p.id,.5) for p in capture[1]}
            try:
                group = [await branch(capture,zones,roles,shared,deadline,viewer.id,
                                      skips,ledger,r,actions,pressure) for r in [baseline,*arms]]
            except local.BudgetExceeded:
                break
            results.append(group)
            await asyncio.sleep(0)
        if len(results) < 2:
            return []
        return [(r, len(results), fmean(g[i][0]-g[0][0] for g in results),
                 sum(g[i][1] for g in results), sum(g[0][1] for g in results))
                for i,r in enumerate(arms,1)]
    except local.Unsupported:
        return []
    finally:
        silent.reset(token)


def describe(state, rows):
    if not rows:
        return ""
    seats = seat_map(state)
    _, n, _, _, base = rows[0]
    return (f"\n【配对试演】{n}组配对暗牌与身份，代打本轮余下动作并抽样下一人进攻或保守策略。"
            f"相对立即结束的估值差，阵亡样本（结束时{base}/{n}）。小样本只作风险提示，非胜率。"
            + "；".join(f"{row.label(seats)} {value:+.2f} 阵亡{dead}/{n}"
                      for row,_,value,dead,_ in rows)+"\n")
