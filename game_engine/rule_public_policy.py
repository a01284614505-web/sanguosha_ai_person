"""Offline play evaluation. Positive hostility means a desirable attack target."""
from . import card_knowledge, rule_turn_resources


class PublicPolicy:
    def __init__(self, engine, actor):
        self.engine, self.actor = engine, actor
        self.players = {p.id: p for p in engine.game_state.players if p.alive}
        self.lord = next((p for p in self.players.values()
                          if p.identity_revealed and p.identity == "lord"), None)
        self.ledger = getattr(engine, "ledger", None)
        self.view = (card_knowledge.current_view(engine.game_state, actor.id)
                     if card_knowledge.live_enabled(engine) else None)
        self.side = {p.id: self.hostility(p) for p in self.players.values()}

    def hostility(self, p):
        role = self.actor.identity
        if p is self.actor:
            return -3
        if role in {"team_a", "team_b", "landlord", "farmer"} and p.identity_revealed:
            return -2 if role == p.identity else 2
        if p is self.lord:
            return 3 if role == "rebel" or (role == "spy" and len(self.players) == 2) else -3
        if p.identity_revealed and role != "spy":
            if p.identity == "spy":
                return 1
            return 2 if (role == "rebel") != (p.identity == "rebel") else -2
        if not self.ledger or not self.lord:
            return 0
        stance = self.ledger.stance_toward(p.id, self.lord.id)
        direct = self.ledger.stance_toward(p.id, self.actor.id) if self.actor is not self.lord else 0
        if role == "spy":
            balance = sum(q.hp * (1 if q is self.lord else -1 if self.ledger.stance_toward(
                q.id, self.lord.id) > 0 else 0) for q in self.players.values() if q is not self.actor)
            stance *= -1 if balance > 0 else 1
        elif role == "rebel":
            stance = -stance
        return max(-2, min(2, stance + direct * .5))

    def probability(self, p, index):
        # Use the viewer's marginal distribution, never the faces of another hand.
        if not p.hand or p.flags.get("cannot_use_hand"):
            return 0
        view = self.view
        if view and p.id in view.summary:
            if index == 1:
                has = self.engine.skill_manager.has_skill
                q, l = has(p, "倾国"), has(p, "龙胆")
                index = 7 if q and l else 5 if q else 6 if l else 1
            return 1 - view.summary[p.id][index][0]
        return 1 - (.72 if index == 0 else .84) ** len(p.hand)

    def attack_targets(self, ids):
        def pressure(pid):
            target = self.players[pid]
            hit = 1 - self.probability(target, 1)
            return (self.side[pid], hit * (1 + 2 / max(1, target.hp)), -len(target.hand))

        candidates = [pid for pid in ids if self.side.get(pid, -1) >= 0]
        return [max(candidates, key=pressure)] if candidates else []

    def borrow(self, pairs):
        best, score = [], 0
        for owner_id, victim_id in pairs:
            owner, victim = self.players[owner_id], self.players[victim_id]
            if self.side[victim_id] < 0:
                continue
            weapon = owner.equipment["weapon"]
            reach = owner.get_equipment_range()
            # A second weapon is worth less when our current range already suffices.
            gain = .35 + .18 * max(0, reach - self.actor.get_equipment_range())
            loss = .8 + .25 * reach + .8 * (weapon.name == "诸葛连弩")
            disarm = gain + self.side[owner_id] * loss
            attack = self.probability(owner, 0)
            hit = 1 - self.probability(victim, 1)
            armor = getattr(victim.equipment.get("armor"), "name", None)
            if weapon.name != "青釭剑" and armor in {"藤甲", "仁王盾", "八卦阵"}:
                hit *= .5
            pressure = (.25 + self.side[victim_id]) * (.5 + hit * (2 + 3 / max(1, victim.hp)))
            value = attack * (pressure + .4 * self.side[owner_id]) + (1 - attack) * disarm
            if value > score:
                best, score = [owner_id, victim_id], value
        return best

    def gift(self, actions):
        options = []
        for action in actions:
            if action.get("skill_name") != "仁德" or action.get("variant") != "give":
                continue
            card = self.actor.hand[action["card_indices"][0]]
            if card.name in {"桃", "无懈可击"} or (card.name == "闪" and self.actor.hp <= 2):
                continue
            for pid in action["valid_targets"]:
                target = self.players[pid]
                if self.side[pid] < 0:
                    options.append(((target.hp, len(target.hand), self.side[pid],
                                     rule_turn_resources.keep_score(card)), action, pid))
        return min(options, key=lambda row: row[0])[1:] if options else None

    def group_value(self, name):
        total = 0
        for pid, p in self.players.items():
            if name == "桃园结义":
                if p.hp < p.max_hp:
                    total -= self.side[pid] / max(1, p.hp)
            elif p is not self.actor and getattr(p.equipment.get("armor"), "name", None) != "藤甲":
                risk = 1 - self.probability(p, int(name == "万箭齐发"))
                total += self.side[pid] * risk * (3 if p.hp == 1 else 1)
        return total

    def trick_target(self, action):
        name = (action.get("card") or {}).get("name")
        def value(pid):
            p = self.players[pid]
            bonus = 0
            if name == "决斗":
                bonus = 1 - self.probability(p, 0)
            elif name in {"顺手牵羊", "过河拆桥"}:
                bonus = .7 * bool(p.equipment) + .5 * (len(p.hand) == 1)
            elif name == "乐不思蜀":
                bonus = min(1, len(p.hand) * .2)
            return (self.side[pid], bonus + 1 / max(1, p.hp), -len(p.hand))
        candidates = [pid for pid in action["valid_targets"] if self.side.get(pid, -1) >= 0]
        return [max(candidates, key=value)] if candidates else []
