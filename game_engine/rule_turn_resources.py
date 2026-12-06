"""One-turn rescue resources for local policy, using only own cards and the public lord."""
from .card_table import CARD_TABLE
from .state_manager import Phase

RED = {"heart", "diamond"}


def enabled(engine):
    config = getattr(engine, "game_config", {}) or {}
    return (config.get("ai_ablation") or {}).get("rule_turn_resources", True) is not False


def critical_lord(engine, player):
    if not enabled(engine) or player.identity != "loyalist":
        return None
    return next((p for p in engine.game_state.players
                 if p.alive and p.identity_revealed and p.identity == "lord"
                 and p.hp == 1), None)


def keep_score(card):
    spec = CARD_TABLE.get(card.name)
    return (spec.discard_keep_score if spec else 20, card.rank)


def _can_rescue(card, has_jijiu):
    return card.name == "桃" or (has_jijiu and card.suit in RED)


def _has_jijiu(engine, player):
    return engine.skill_manager is not None and engine.skill_manager.has_skill(player, "急救")


def _treasure(player):
    if getattr(player.equipment.get("treasure"), "name", None) != "木牛流马":
        return []
    return list(player.treasure_cards)


def _order(engine, player, hand, treasure, protect):
    ordered = sorted(hand, key=keep_score)
    if not protect or player.flags.get("cannot_use_hand"):
        return ordered
    jijiu = _has_jijiu(engine, player)
    if any(_can_rescue(card, jijiu) for card in treasure):
        return ordered
    reserve = next((card for card in reversed(ordered) if _can_rescue(card, jijiu)), None)
    if reserve is not None:
        ordered = [card for card in ordered if card is not reserve] + [reserve]
    return ordered


def discard_order(engine, player, hand):
    if engine is None:
        return sorted(hand, key=keep_score)
    return _order(engine, player, hand, _treasure(player),
                  protect=critical_lord(engine, player) is not None)


def keep_wooden_ox(engine, player):
    """Decline an optional transfer when the Ox holds the rescue reserve."""
    return (critical_lord(engine, player) is not None
            and any(_can_rescue(card, _has_jijiu(engine, player)) for card in _treasure(player)))


def reserve_after_discard(engine, player, action=None):
    """Known rescue cards after paying a legal menu option and ending play.

    Do not count draws or possible skill rewards before they happen. Hand and
    Wooden Ox cards use the same combined indices as the engine's menu.
    """
    hand, treasure = list(player.hand), _treasure(player)
    action = action or {}
    if action.get("type") in ("play_card", "recast"):
        indices = {action.get("card_index")}
    elif action.get("type") == "use_skill":
        indices = set(action.get("card_indices") or [])
    else:
        indices = set()
    if action.get("skill_name") == "木牛流马" and action.get("variant") == "store":
        treasure = treasure + [card for i, card in enumerate(hand) if i in indices]
        hand = [card for i, card in enumerate(hand) if i not in indices]
    else:
        offset = len(hand)
        hand = [card for i, card in enumerate(hand) if i not in indices]
        treasure = [card for i, card in enumerate(treasure, start=offset) if i not in indices]
    phase = getattr(engine, "phase_controller", None)
    if Phase.DISCARD not in getattr(phase, "skip_phases", ()):
        hp = player.hp + int((action.get("card") or {}).get("name") == "桃" and player.hp < player.max_hp)
        limit = max(0, hp)
        if engine.skill_manager is not None:
            limit = max(0, engine.skill_manager.hand_limit(player, limit))
        order = _order(engine, player, hand, treasure, protect=True)
        hand = order[max(0, len(order) - limit):]
    if player.flags.get("cannot_use_hand"):
        hand = []
    jijiu = _has_jijiu(engine, player)
    return sum(_can_rescue(card, jijiu) for card in hand + treasure)


def check_turn(engine, player, actions):
    """Return (immediate healing, permitted options, reservation in effect)."""
    lord = critical_lord(engine, player)
    if lord is None:
        return None, actions, False
    # Healing the public lord now is stronger than reserving the same one point.
    # Don't make a one-HP loyalist give up his only chance to heal himself.
    if player.hp > 1:
        healing = [a for a in actions if a.get("type") == "use_skill"
                   and a.get("skill_name") == "青囊" and lord.id in a.get("valid_targets", [])
                   and len(a.get("card_indices", ())) == 1
                   and 0 <= a["card_indices"][0] < len(player.hand)]
        if healing:
            chosen = max(healing, key=lambda a: (reserve_after_discard(engine, player, a),
                           -keep_score(player.hand[a["card_indices"][0]])[0]))
            return (chosen, lord.id), actions, False
    # A loyalist at one HP can use an actual Peach on himself as before.
    if player.hp <= 1 or not reserve_after_discard(engine, player):
        return None, actions, False
    permitted = [a for a in actions if a.get("type") == "end_phase"
                 or reserve_after_discard(engine, player, a)]
    return None, permitted, len(permitted) != len(actions)
