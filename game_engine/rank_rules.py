"""Two-v-two local practice rules, separate from the official online ladder."""
from . import hero_draft

MODE = "2v2"
TEAMS = ("team_a", "team_b", "team_b", "team_a")
RULE_TEXT = ("2v2排位为1、4号对2、3号，按1至4号顺序行动；一号位首回合摸牌阶段少摸1张，"
             "四号位起手5张，其他座位4张。阵营公开，队友手牌私下可见；不可向对手公开队友暗牌。"
             "队友阵亡时尚存队友摸1张牌，一方全亡另一方获胜。不适用身份局杀反摸3/主公杀忠的奖惩，主公技不生效。")

def active(state):
    return getattr(state, "mode", None) == MODE

def ordered_players(state):
    players = list(state.players)
    if not active(state) or len(players) != 4:
        return players
    cfg = getattr(state, "game_config", {}) or {}
    seat = cfg.get("rank_human_seat")
    if type(seat) is int and 1 <= seat <= 4:
        # Human ID remains zero, normal turn order is unchanged; rotate the public seat origin.
        start = (1 - seat) % 4
    else:
        # Simulations may omit config; infer origin from their public faction arrangement.
        start = next((i for i in range(4)
            if tuple(p.identity for p in players[i:] + players[:i]) == TEAMS), 0)
    return players[start:] + players[:start]

def initial_bonus(state, player):
    return int(active(state) and ordered_players(state)[-1] is player)

def draw_penalty(engine, player):
    state = engine.game_state
    return int(active(state) and engine.completed_turns == 0
               and ordered_players(state)[0] is player)

def can_see_teammate_hand(state, viewer_id, owner_id):
    if (not active(state) or type(viewer_id) is not int or type(owner_id) is not int
            or viewer_id == owner_id):
        return False
    order = ordered_players(state)
    if len(order) != 4:
        return False
    team = {p.id: TEAMS[i] for i,p in enumerate(order)}
    # For already assigned parties use the roles in the retained checkpoint.
    if all(p.identity in TEAMS and p.identity_revealed for p in order):
        team = {p.id: p.identity for p in order}
    return viewer_id in team and owner_id in team and team[viewer_id] == team[owner_id]

def teammate(state, viewer):
    return next((p for p in state.players if p.alive
                 and can_see_teammate_hand(state, viewer.id, p.id)), None)

async def settle_death(cards, victim):
    state = cards.game_state
    if not active(state) or victim.alive or victim.flags.get("rank_death_settled"):
        return
    victim.flags["rank_death_settled"] = True
    partner = teammate(state, victim)
    if partner is None:
        return
    if not any(p.alive and p.identity != victim.identity for p in state.players):
        return
    if cards.engine is not None and hasattr(cards.engine, "draw_cards"):
        drawn = await cards.engine.draw_cards(partner, 1, "2v2队友阵亡补牌")
    else:
        drawn = state.draw_card(partner, 1)
    if drawn:
        await cards.trigger_manager.on_card_gained(partner, drawn, "2v2队友阵亡补牌")

def pick_hero(candidates, teammate_candidates, role, seat, rng):
    """Offline coordination using only the public/authorized team candidate pool."""
    if not candidates:
        return 0
    roles = hero_draft.HERO_ROLE
    default = hero_draft.DEFAULT_ROLE
    ally_roles = [roles.get(h.get("id"), default) for h in teammate_candidates]
    def score(hero):
        attack, defense, support = roles.get(hero.get("id"), default)
        value = hero_draft.score_hero(hero, role)
        value += .24 * (attack if seat in (1,3) else defense)
        if ally_roles:
            value += max(.12 * (attack * ally_support + support * ally_attack)
                         for ally_attack, _, ally_support in ally_roles)
        return value
    values = [score(hero) for hero in candidates]
    best = max(values)
    picks = [i for i,value in enumerate(values) if abs(value-best)<1e-9]
    return rng.choice(picks) if len(picks)>1 else picks[0]

async def draft_heroes(engine):
    import asyncio
    from .protocol import ENGINE_EVENT
    state = engine.game_state
    players = ordered_players(state)
    pool = engine._draft_pool()
    rng = state._rng
    per = hero_draft.candidates_per_player(len(pool), len(players))
    if per < 1:
        raise ValueError("将池太小，无法为四名角色发候选")
    hands = dict(zip((p.id for p in players),
                     hero_draft.deal_candidates(pool, len(players), per, rng=rng)))
    engine._draft.update(stage="team", lord_id=None, pending={p.id for p in players})
    await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))

    async def pick_one(player):
        partner = teammate(state, player)
        cards = hands[player.id]
        ally = hands[partner.id] if partner else []
        try:
            chosen = await engine._draft_pick(player, cards, "team", player,
                                              teammate_candidates=ally)
        except asyncio.CancelledError:
            raise
        except Exception:
            chosen = cards[hero_draft.pick_by_rules(cards, player.identity, None, rng)]
        engine._draft["pending"].discard(player.id)
        if not engine.game_aborted:
            await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))
        return chosen

    picks = await asyncio.gather(*(pick_one(p) for p in players))
    if engine.game_aborted:
        return
    for player, hero in zip(players, picks):
        engine.set_hero(player, hero)
        await engine._reveal_pick(player, hero, hands[player.id])
    state.deal_initial_hands()
    engine._draft = None
    await engine.emit(ENGINE_EVENT.STATE_CHANGED, state=engine.serialize(viewer_id=None))

def update_local_rank(profile, won):
    """Offline progression, deliberately NOT the commercial official ladder."""
    rank = profile.setdefault("local_rank_2v2", {"wins": 0, "losses": 0, "stars": 0})
    key = "wins" if won else "losses"
    rank[key] = int(rank.get(key, 0)) + 1
    rank["stars"] = max(0, int(rank.get("stars", 0)) + (1 if won else -1))
