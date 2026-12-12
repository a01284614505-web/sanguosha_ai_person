"""Paired full-engine matches with a strict budget for the selected seat.

Run as python -m scripts.compare_global_decisions. Offline compares rules with
the first ranked option. --live uses the same provider for legacy and current
prompts. Other seats and all responses use the same rules AI.
"""
import argparse
import asyncio
import hashlib
import json
import logging
import os
import random
from urllib.parse import urlsplit

from game_engine import MainEngine
from game_engine.mode_registry import get_mode
from game_engine.public_situation import build_public_situation
from game_engine.seats import seat_map


class Budget:
    def __init__(self, limit):
        self.remaining = limit
        self.paired = False
        self.usage = []

    def wrap(self, gateway):
        send = gateway.call_ai
        gateway.timeout = 75
        async def counted(**kw):
            if self.remaining <= 0:
                raise RuntimeError("model call cap")
            self.remaining -= 1
            self.paired = "【配对试演】" in kw["messages"][-1]["content"]
            kw["max_tokens"] = 900
            kw["temperature"] = 0
            reply, usage = await send(**kw)
            self.usage.append(usage)
            return reply, usage
        gateway.call_ai = counted


def fingerprint(engine, player, actions):
    state = build_public_situation(engine)
    payload = [state, player.identity, [c.id for c in player.hand], actions]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


async def match(mode, seed, new, budget, model=None, turn=0, decisions=1):
    random.seed(seed)
    heroes = ["sunquan", "huatuo", "guanyu", "caocao", "zhouyu", "liubei", "lvbu", "zhenji"]
    spec = get_mode(mode)
    cfg = MainEngine.normalize_config({
        "mode": mode, "selected_hero": {"id": heroes[0]},
        "ais": [{"name": f"AI{i}", "hero":{"id": heroes[i]}, "api_key":""}
                for i in range(1, spec.player_count)],
        "deck_id":"combined", "chat_level":"quiet", "turn_delay":0, "phase_delay":0,
        "max_turns":60, "ai_ablation":{"global_evaluation":new},
    })
    e = MainEngine(cfg)
    for p in e.game_state.players:
        p.is_ai = True
        p.ai_config["api_key"] = ""
    ai = e.ai_decision
    ai.rng = random.Random(seed)
    original = ai.make_decision
    budget.wrap(ai.gateway)
    out = {"mode":mode, "seed":seed, "arm":"new" if new else "old",
           "driver":model or "offline-proxy", "invalid":0}
    start = budget.remaining
    used = len(budget.usage)

    plays = out["plays"] = []
    pending = None
    async def decide(p, actions):
        nonlocal pending
        if (e.completed_turns < turn or len(actions)<2 or len(plays)>=decisions
                or p.id != out.get("actor",p.id)):
            return ai.simple_ai_decision(p, actions)
        if not plays:
            out.update(position=fingerprint(e,p,actions), role=p.identity, actor=p.id)
        play = {"turn":e.completed_turns, "menu_size":len(actions)}
        plays.append(play)
        if model:
            prior = p.ai_config
            p.ai_config = dict(prior, provider="openai", model=model, api_key=os.environ["SANGUOSHA_TACTICS_API_KEY"],
                               api_url=os.environ["SANGUOSHA_TACTICS_API_URL"])
            try:
                choice = await original(p, actions)
            finally:
                p.ai_config = prior
            play["reason"] = ai.last_reasoning.get(p.id,"")[:180]
            play["paired"] = budget.paired
            if ai.last_failure.get(p.id):
                raise RuntimeError("provider or invalid reply; excluded fallback: "+str(ai.last_failure[p.id]))
        elif new:
            board = e.position_memory.project(e,p,build_public_situation(e))
            rows, _ = board.shortlist(actions)
            top = rows[0]
            choice = {"action":actions[top.index], "target_ids":list(top.targets)}
            play["ranking"] = board.rank(actions,seat_map(e.game_state))[:210]
        else:
            choice = ai.simple_ai_decision(p, actions)
        action = choice["action"]
        play.update(action=(action.get("card") or {}).get("name") or action.get("skill_name") or action["type"],
                    targets=choice.get("target_ids",[]), index=actions.index(action))
        if action.get("card_indices"):
            cards = list(p.hand)+list(p.treasure_cards)
            play["cost"] = [cards[i].name for i in action["card_indices"]]
        if action["type"] == "end_phase":
            play["settled"] = True
        else:
            pending = play
        return choice

    execute = e.execute_action
    async def checked(p, action, target_ids=None):
        nonlocal pending
        record, pending = pending, None
        before = [(q.hp,len(q.hand)) for q in e.game_state.players]
        accepted = await execute(p,action,target_ids)
        out["invalid"] += int(not accepted)
        if record is not None:
            record["settled"] = accepted
            record["delta_hp_hand"] = [[q.hp-h,len(q.hand)-n] for q,(h,n) in zip(e.game_state.players,before)]
        return accepted

    ai.make_decision = decide
    e.execute_action = checked
    winner = await e.run()
    if e._abort_reason or not plays or not all(p.get("settled") for p in plays):
        raise RuntimeError("match aborted or invalid first move")
    # Ground truth for evaluation only, after play has finished.
    seats = seat_map(e.game_state)
    for play in plays:
        play["target_seats"] = [seats[t] for t in play["targets"]]
        play["target_roles"] = [next(q.identity for q in e.game_state.players if q.id == t) for t in play["targets"]]
    out.update(winner=winner, turns=e.completed_turns, calls=start-budget.remaining, usage=budget.usage[used:])
    return out


async def pairs(args):
    if args.live:
        url = urlsplit(os.environ["SANGUOSHA_TACTICS_API_URL"])
        if url.scheme != "https" or not url.hostname or not os.environ.get("SANGUOSHA_TACTICS_API_KEY") or not args.model:
            raise ValueError("set HTTPS endpoint, API key and explicit --model")
    budget = Budget(args.calls)
    for i in range(args.pairs):
        if args.live and budget.remaining < 3*args.decisions:
            break
        rows = []
        for new in ((False,True) if i%2==0 else (True,False)):
            rows.append(await match(args.mode,args.seed+i,new,budget,args.model if args.live else None,args.turn,args.decisions))
        if rows[0]["position"] != rows[1]["position"]:
            raise RuntimeError("unpaired starting positions")
        print(json.dumps(rows,ensure_ascii=False), flush=True)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",default="5人身份局")
    parser.add_argument("--seed",type=int,default=1227)
    parser.add_argument("--pairs",type=int,default=1)
    parser.add_argument("--calls",type=int,choices=range(3,13),default=3)
    parser.add_argument("--turn",type=int,default=0)
    parser.add_argument("--decisions",type=int,choices=range(1,5),default=1)
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--model")
    args = parser.parse_args()
    if args.live and args.calls < args.decisions*3:
        parser.error("insufficient call budget for one complete pair")
    asyncio.run(pairs(args))
