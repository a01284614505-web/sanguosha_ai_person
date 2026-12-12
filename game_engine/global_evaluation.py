"""Incremental public position memory and private, deterministic decision support.

Only the engine owns this object. No model text, omniscient deals, or sampled
game mutations. Scores are heuristic utility units, never win probabilities.
"""
from collections import Counter, deque
from functools import lru_cache
from math import exp, tanh

from . import card_knowledge, rule_turn_resources
from .card_table import CARD_TABLE
from .card_odds import HAND_FILTERS
from .mode_registry import get_mode, identity_name
from .seats import seat_map


def enabled(engine):
    return (engine.game_config.get("ai_ablation") or {}).get("global_evaluation", True) is not False


def camp(role):
    return "lord" if role == "loyalist" else role


@lru_cache(maxsize=128)
def allocations(pool, known):
    """Unique deals respecting role counts, including unrevealed dead seats."""
    remaining = Counter(pool)
    remaining.subtract(r for r in known if r)
    if min(remaining.values()) < 0 or len(pool) != len(known):
        return ()
    row = list(known)
    def visit(i):
        if i == len(row):
            yield tuple(row)
        elif known[i]:
            yield from visit(i + 1)
        else:
            for role in remaining:
                if remaining[role]:
                    remaining[role] -= 1
                    row[i] = role
                    yield from visit(i + 1)
                    remaining[role] += 1
    return tuple(visit(0))


def affinity(a, b):
    if a == b:
        return 1
    if "spy" in (a, b):
        return 0
    return 1 if camp(a) == camp(b) else -1


class PositionMemory:
    """Fold public changes online. Rebuild the small edge map on ledger rollback."""
    def __init__(self):
        self.last = {}
        self.trend = {}
        self.recent = deque(maxlen=5)
        self.edges = {}
        self.cursor = 0
        self.tail = None
        self.cache = {}
        self.strength = {}
        self.public_balance = {}
        self.public_key = None

    def observe(self, engine):
        state = engine.game_state
        if state.hero_draft_pending:
            return
        changes = []
        for p in state.players:
            now = (int(p.alive), p.hp, p.get_hand_count(), len(p.equipment),
                   len(p.judge_area), int(p.chained), len(p.treasure_cards))
            old = self.last.get(p.id)
            self.last[p.id] = now
            if old and now != old:
                delta = tuple(x-y for x, y in zip(now, old))
                changes.append((p.id, delta))
        if changes:
            self.recent.append(changes)
            for pid in self.trend:
                self.trend[pid] *= .80
            for pid, (alive, hp, hand, equip, judge, chain, stored) in changes:
                swing = 3*alive + hp + .35*(hand+stored) + .6*equip - .6*judge - .15*chain
                self.trend[pid] = self.trend.get(pid, 0) + swing

        entries = engine.ledger.entries
        if self.cursor and (len(entries) < self.cursor or entries[self.cursor-1] is not self.tail):
            self.edges.clear()
            self.cursor = 0
            self.cache.clear()
        for e in entries[self.cursor:]:
            sign = {"friendly": 1, "protect": 1, "hostile": -1}.get(e.kind)
            if sign:
                key = (e.source_id, e.target_id)
                # Age recent evidence in *table* time, including intervening group plays.
                total, recent, at = self.edges.get(key, (0, 0, e.seq))
                recent *= .82**(e.seq-at)
                value = sign * e.weight
                self.edges[key] = (total + value, recent + value, e.seq)
                self.cache.clear()
        if self.cursor != len(entries):
            self.cache.clear()
        self.cursor = len(entries)
        self.tail = entries[-1] if entries else None

        # Maintain a public estimate even during a long sequence of human moves.
        # Never include a viewer-private estimate in this shared projection.
        known = tuple(p.identity if p.identity_revealed else None for p in state.players)
        ids = tuple(p.id for p in state.players)
        spec = get_mode(state.mode)
        if self.public_key != (ids, known) or not self.cache or changes:
            self.public_key = ids, known
            public_roles = self.infer(spec, ids, known)
            self.strength = {}
            balance = Counter()
            for pid in ids:
                alive, hp, hand, equip, judge, _, stored = self.last[pid]
                if not alive:
                    continue
                power = max(.1, hp + .35*(hand+stored) + .6*equip - .6*judge
                            + .4*tanh(self.trend.get(pid, 0)))
                self.strength[pid] = power
                for role, prob in public_roles[pid].items():
                    bonus = spec.draw_bonus_per_phase if role == spec.draw_bonus_identity else 0
                    balance[camp(role)] += prob*(power + .5*bonus)
            self.public_balance = dict(balance)

    def dump(self):
        return {"last": list(self.last.items()), "trend": list(self.trend.items()),
                "recent": list(self.recent)}

    def load(self, data):
        self.__init__()
        self.last = {pid: tuple(row) for pid, row in data.get("last", [])}
        self.trend = dict(data.get("trend", []))
        self.recent.extend(data.get("recent", []))

    def infer(self, spec, ids, known):
        key = (spec.mode_id, ids, known)
        if key in self.cache:
            return self.cache[key]
        deals = allocations(spec.identities, known)
        if not deals:
            # Setup, custom fixtures or a partial roster: never fill gaps from actual roles.
            return {pid: {r: 1.0} if r else {} for pid, r in zip(ids, known)}
        ix = {pid: i for i, pid in enumerate(ids)}
        now = self.tail.seq if self.tail else 0
        edges = [(ix[a], ix[b], 2*tanh((.32*total+.5*recent*.82**(now-at))/2))
                 for (a, b), (total, recent, at) in self.edges.items() if a in ix and b in ix]
        logits = [sum(w*affinity(row[i], row[j]) for i, j, w in edges) for row in deals]
        peak = max(logits)
        weights = [exp(v-peak) for v in logits]
        norm = sum(weights)
        result = {pid: Counter() for pid in ids}
        for row, weight in zip(deals, weights):
            for pid, role in zip(ids, row):
                result[pid][role] += weight/norm
        self.cache[key] = result
        return result

    def evaluate(self, engine, viewer, public, actions=(), request=None):
        self.observe(engine)
        state = engine.game_state
        if state.hero_draft_pending:
            return ""
        spec = get_mode(state.mode)
        seats = seat_map(state)
        ids = tuple(p["id"] for p in public["players"])
        known = tuple(viewer.identity if p["id"] == viewer.id else p["identity"]
                      for p in public["players"])
        roles = self.infer(spec, ids, known)
        live = {p["id"]: dict(p) for p in public["players"] if p["alive"]}
        view = card_knowledge.current_view(state, viewer.id) if card_knowledge.live_enabled(engine) else None
        board = Board(engine, viewer, spec, live, roles, view, public["distances"], self.strength)
        lines = ["【全局推演】身份为行为估计，分值越高越有利，非胜率。正为友，负为敌。",
                 board.summary(seats)]
        if self.recent:
            def describe(pid, diff):
                return str(seats[pid]) + "号" + "".join(
                    f"{k}{v:+}" for k, v in zip(("存活","血","手","装","判","横置","存牌"), diff) if v)
            lines.append("近期变化（新→旧）" + "；".join(
                "、".join(describe(pid, d) for pid, d in step if pid in seats)
                for step in reversed(self.recent)))
        if actions:
            lines.append(board.rank(actions, seats))
        if request:
            lines.append(board.options(request))
        return "\n" + "\n".join(filter(None, lines)) + "\n【推演结束】\n"


class Board:
    """Per-view projection. Same scoring kernel for every registered mode."""
    def __init__(self, engine, viewer, spec, live, roles, view, distances, strength):
        self.me, self.spec, self.live, self.roles = viewer, spec, live, roles
        for p in live.values():
            p["equipment_names"] = {e["name"] for e in p["equipment"]}
        self.engine = engine
        self.power, self.side, self.lack = {}, {}, {}
        self.protect = rule_turn_resources.critical_lord(engine, viewer)
        self.reserve = self.protect and rule_turn_resources.reserve_after_discard(engine, viewer)
        self.approx = view is None or view.degraded
        self.exposed = {}
        self.double = engine.skill_manager.has_skill(viewer, "无双")
        totals = Counter()
        for pid, p in live.items():
            bonus = spec.draw_bonus_per_phase * roles[pid].get(spec.draw_bonus_identity, 0)
            self.power[pid] = strength[pid] + .5*bonus
            for role, prob in roles[pid].items():
                totals[camp(role)] += prob*self.power[pid]
        own = camp(viewer.identity)
        self.totals = totals
        for pid, p in live.items():
            def alignment(r):
                if own == "spy":
                    if r == "lord":
                        return 1 if len(live) > 2 else -1
                    return -.5 - .45*tanh((totals[camp(r)]-totals["rebel" if camp(r)=="lord" else "lord"])/3)
                return 1 if camp(r) == own else -1
            self.side[pid] = 1 if pid == viewer.id else sum(
                prob*alignment(r) for r, prob in roles[pid].items())
            self.lack[pid] = self.defence(engine, pid, view, p)
        self.risk = {pid: 0.0 for pid in live}
        self.pressure = {pid: 0.0 for pid in live}
        # One full rotation of possible attacks, with nearer seats weighted more.
        order = list(live)
        current = getattr(engine.game_state.current_player, "id", None)
        start = order.index(current) if current in order else 0
        for i, src in enumerate(order[start:]+order[:start]):
            p = live[src]
            reachable = [t for t in live if t != src and
                         distances[str(src)][str(t)] <= p["attack_range"]]
            for t in reachable:
                hostility = (1-self.side[src]*self.side[t])/2
                share = hostility/max(1, len(reachable))
                self.risk[t] += share*(1-.4*i/len(order)) * (1-self.lack[src][0]*.65) * (
                    .25+.75*self.lack[t][1])
                # Later rotations regress towards a fresh hand. Keep attack reach and
                # draw advantage, without projecting today's exact cards forever.
                bonus = roles[src].get(spec.draw_bonus_identity, 0)*spec.draw_bonus_per_phase
                self.pressure[t] += share*(.45+.08*bonus)
        self.future = {t: self.continuation(t, p["hp"]) for t,p in live.items()}
        for target in engine.game_state.players:
            if target.id not in live or not view:
                continue
            # The same hand must fail BOTH dodge and self-rescue. Multiplying
            # independent marginals double-counts cards usable for either purpose.
            if live[target.id]["hp"] <= 2:
                self.exposed[target.id] = view.hand_branch(target.id, HAND_FILTERS[self.dodge_index(engine, target)])[1]

    def continuation(self, pid, hp):
        """Discounted future action share under constant attrition.

        V(h) = (1-d) + d*((1-q)*V(h) + q*V(h-1)), V(0)=0.
        Solve analytically over all later rotations. q is a pressure proxy.
        """
        q = min(1., self.pressure[pid])
        d = .82
        return 1 - (d*q/(1-d+d*q))**max(0, hp)

    @staticmethod
    def dodge_index(engine, target):
        has = engine.skill_manager.has_skill
        q, l = has(target, "倾国"), has(target, "龙胆")
        return 7 if q and l else 5 if q else 6 if l else 1

    @staticmethod
    def defence(engine, pid, view, p):
        if not p["hand_count"]:
            return 1., 1., 1.
        stats = view.summary.get(pid) if view else None
        if not stats:
            return .65, .65, .9
        target = next(q for q in engine.game_state.players if q.id == pid)
        d = stats[Board.dodge_index(engine, target)]
        return stats[0][0], d[0], sum(d[:2])

    def summary(self, seats):
        rows = []
        for pid, p in self.live.items():
            dist = self.roles[pid]
            guess = ""
            if len(dist) > 1 and max(dist.values())-min(dist.values()) > .01:
                role = max(dist, key=dist.get)
                guess = f"倾向{identity_name(role)}{dist[role]:.0%}"
            rows.append(f"{seats[pid]}号{guess}{self.side[pid]:+.2f}/威胁承受{self.risk[pid]:.2f}")
        outlook = sum(self.side[t]*self.power[t]*self.future[t] for t in self.live)
        return (f"持续消耗下折现资源差{outlook:+.1f}（固定射程假设）。"
                + ("牌账不足或降级，防御含粗估。" if self.approx else "")
                + "阵营资源 " + " ".join(f"{identity_name(r)}方{v:.1f}" for r,v in self.totals.items())
                + "。下一圈按射程估算，未计全部技能。\n" + " ".join(rows))

    def value(self, pid):
        p = self.live[pid]
        key = sum(self.roles[pid].get(r, 0) for r in ("lord", "landlord"))
        lost = self.future[pid] - self.continuation(pid, p["hp"]-1)
        return self.side[pid]*(1 + .8*key + .35*self.risk[pid] + (p["hp"] <= 1)*.8
                               + .5*self.power[pid]*lost)

    def knockout(self, target):
        """Extra value if a hit removes a seat. Other rescuers may still intervene."""
        roles = self.roles[target]
        swing = -.65*self.side[target]
        if self.spec.victory == "identity":
            swing += .35*self.spec.rebel_kill_draw*roles.get("rebel", 0)
            if self.me.identity == "lord" and self.spec.lord_kills_loyalist_discards:
                swing -= .35*(max(0, len(self.me.hand)-1)+len(self.me.equipment))*roles.get("loyalist", 0)
            swing -= 3*self.side[target]*roles.get("lord", 0)
        elif not any(t != target and self.side[t] == self.side[target] for t in self.live):
            swing -= 3*self.side[target]
        return swing

    def score(self, action, targets):
        kind = action.get("type")
        card = action.get("card") or {}
        name = card.get("name") or action.get("skill_name")
        variant = action.get("variant")
        name = {"basic_sha":"杀", "basic_tao":"桃", "as_guohe":"过河拆桥",
                "as_lebu":"乐不思蜀", "as_wanjian":"万箭齐发"}.get(variant, name)
        spec = CARD_TABLE.get(name)
        me = self.me
        if kind == "end_phase":
            limit = self.engine.skill_manager.hand_limit(me, max(0, me.hp))
            return -.35*max(0, me.get_hand_count()-limit), "留牌/溢出"
        if kind == "recast":
            return .05, "换牌"
        cost = .35*max(int(kind == "play_card"), len(action.get("card_indices") or ()))
        if variant in ("give", "tribute", "remove_lebu") and targets:
            return .55*self.value(targets[0])-cost, "支援"
        if variant in ("reveal", "take_heart") and targets:
            return -.45*self.value(targets[0])-.2, "限制"
        if variant == "store":
            return .35*int(me.get_hand_count()>me.hp), "存牌"
        if variant == "choose_discard":
            return (.35 if me.hand else 0.), "换牌上限收益"
        if variant == "lose_hp":
            return .7-self.value(me.id)-cost, "失血换牌"
        if name == "酒":
            return max((self.lack[t][1]*-self.value(t) for t in self.slash_targets), default=0)-cost, "后续杀增伤"
        if name == "闪电":
            return -.08*self.value(me.id)*3-cost, "首判风险"
        if targets and (name == "决斗" or variant in ("duel_pair", "target_duel_self")):
            a,b = targets if len(targets)==2 else ((targets[0],me.id) if variant=="target_duel_self" else (me.id,targets[0]))
            return -self.value(b)*self.lack[b][0]-self.value(a)*(1-self.lack[b][0])*self.lack[a][0]-cost, "决斗首轮"
        if name == "无中生有":
            return .7-cost, "补牌"
        if name in ("桃", "青囊", "结姻"):
            return sum(self.value(t) for t in targets or [me.id]
                       if self.live[t]["hp"] < self.live[t]["max_hp"])-cost, "恢复"
        if spec and spec.equipment_slot:
            return (.1 if spec.equipment_slot in me.equipment else .6)-cost, "装备"
        if name in ("南蛮入侵", "万箭齐发", "桃园结义", "五谷丰登"):
            if spec.group_benefit:
                return sum(.35*self.side[t] if name=="五谷丰登" else
                           self.value(t)*(p["hp"] < p["max_hp"]) for t,p in self.live.items())-cost, "全桌收益"
            return -sum(self.value(t)*self.lack[t][int(name=="万箭齐发")] for t in self.live
                        if t != me.id and "藤甲" not in self.live[t]["equipment_names"])-cost, "群伤含友伤"
        if name in ("杀", "丈八蛇矛", "武圣", "龙胆") or action.get("variant") == "as_sha":
            gain = -cost
            for t in targets:
                miss = self.lack[t][2 if self.double else 1]
                armor = self.live[t]["equipment_names"]
                nature = card.get("nature")
                if getattr(me.equipment.get("weapon"), "name", None) == "青釭剑":
                    armor = set()
                if "仁王盾" in armor and card.get("suit") in ("spade", "club"):
                    continue
                if "八卦阵" in armor and not self.double:
                    miss *= .5
                if "藤甲" in armor and nature not in ("fire","thunder"):
                    continue
                dmg = 1 + int(bool(getattr(me, "jiu_buff", False))) + int("藤甲" in armor and nature=="fire")
                if "白银狮子" in armor:
                    dmg = 1
                gain -= self.value(t)*(miss*dmg + .25*(1-miss))
                if dmg >= self.live[t]["hp"] and t in self.exposed:
                    # A conservative lower bound when two dodges are needed.
                    joint = min(miss, self.exposed[t])
                    if "八卦阵" in armor and not self.double:
                        joint = self.exposed[t]*.5
                    gain += joint*self.knockout(t)
                if nature in ("fire","thunder") and self.live[t]["chained"]:
                    gain -= miss*dmg*sum(self.value(u) for u,p in self.live.items() if u!=t and p["chained"])
            return gain, "伤害/耗闪"
        if name == "借刀杀人" and len(targets)==2:
            a,b = targets
            return -self.value(b)*(1-self.lack[a][0])*self.lack[b][1] + (.35-.5*self.side[a])*self.lack[a][0]-cost, "借刀/交装"
        if name == "铁索连环":
            return sum(self.side[t]*(.4 if self.live[t]["chained"] else -.4) for t in targets)-cost, "连环"
        if spec and spec.ledger_kind == "hostile":
            return -sum(self.value(t)*(.7 if name=="顺手牵羊" else .5) for t in targets)-cost, "压制"
        return None, "效果待判断"

    def rank(self, actions, seats):
        best, other = [], []
        self.slash_targets = {t for a in actions if (a.get("card") or {}).get("name")=="杀"
                              for t in a.get("valid_targets", []) if t in self.live}
        for index, action in enumerate(actions):
            groups = (action.get("valid_target_groups") or action.get("valid_target_pairs")
                      or [[t] for t in action.get("valid_targets", [])]
                      or [action.get("fixed_target_ids") or ()])
            spends_last = self.reserve and not rule_turn_resources.reserve_after_discard(self.engine, self.me, action)
            scores = []
            for group in groups:
                if any(t not in self.live for t in group):
                    continue
                score, why = self.score(action, group)
                if score is not None:
                    if spends_last and not (action.get("skill_name") == "青囊" and self.protect.id in group):
                        score -= 1.2
                        why += "/耗尽救主牌"
                    scores.append((score, group, why))
            if scores:
                score, group, why = max(scores, key=lambda row: row[0])
                label = "→"+",".join(str(seats[t]) for t in group) if group else ""
                best.append((score, f"#{index}{label} {score:+.2f}{why}"))
            else:
                # Unknown DSL effects still get explicit cost and reserve analysis.
                paid = len(action.get("card_indices") or ())
                other.append(f"{index}(付{paid}牌{'/耗尽救主牌' if spends_last else ''})")
        best.sort(key=lambda r: -r[0])
        return ("候选最佳目标（#操作索引→座位）" + "；".join(s for _,s in best[:6])
                + ("。未建模勿视为低分 #" + ",".join(other[:8]) if other else ""))

    def options(self, request):
        context = request.get("context") or {}
        intent = context.get("intent")
        hidden = set(request.get("hidden_indices") or ())
        rows = []
        for i, opt in enumerate(request.get("options") or []):
            if i in hidden or opt.get("hidden"):
                continue
            pid = opt.get("player_id")
            if pid in self.live:
                v = self.value(pid)
                if intent in ("harm","discard"):
                    v = -v
                rows.append(f"#{i} {v:+.2f}")
            elif opt.get("card") is not None:
                card = opt["card"]
                name = card.get("name") if isinstance(card, dict) else getattr(card, "name", None)
                spec = CARD_TABLE.get(name)
                if spec:
                    rows.append(f"#{i} 保留值{spec.discard_keep_score}")
        target = context.get("dying")
        pid = target.get("id") if isinstance(target, dict) else getattr(target, "id", target)
        if pid in self.live:
            rows.insert(0, f"救援价值{self.value(pid):+.2f}")
        if request.get("requested_name") == "无懈可击":
            spec = CARD_TABLE.get(context.get("card_name"))
            if spec and (spec.group_benefit or spec.ledger_kind in ("hostile", "group") or context.get("card_name")=="无中生有"):
                targets = [t.get("id") if isinstance(t, dict) else getattr(t, "id", t)
                           for t in context.get("targets") or ()]
                effect = sum(self.value(t) for t in targets if t in self.live)
                if spec.group_benefit or context.get("card_name")=="无中生有":
                    effect *= -1
                if (context.get("layer") or 1) % 2 == 0:
                    effect *= -1
                rows.insert(0, f"本层抵消净值{effect-.35:+.2f}")
        elif request.get("requested_name") in ("杀","闪") and self.me.id in self.live:
            rows.insert(0, f"若能免伤，响应净值{self.value(self.me.id)-.35:+.2f}")
        label = "伤害目标" if intent in ("harm","discard") else "帮助目标"
        return ("选项参考（按"+label+"计）" + "；".join(rows[:10])) if rows else ""
