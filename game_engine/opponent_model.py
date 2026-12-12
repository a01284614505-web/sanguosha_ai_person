"""Public evidence only. No access to AI configs, sessions or chat."""
from collections import Counter, defaultdict
from math import exp

from .card_table import CARD_TABLE


def action_signal(action):
    """Approximate what a bystander sees, not whether the play is good."""
    spec = CARD_TABLE.get((action.get("card") or {}).get("name"))
    if spec and spec.ledger_kind == "hostile":
        return -spec.ledger_weight
    variant = action.get("variant")
    if variant in ("heal","give","remove_lebu","tribute"):
        return 1
    if variant in ("as_sha","basic_sha","shan_as_sha","as_lebu","as_guohe","give_reveal"):
        return -1
    return 0


def public_image(board, ids, public_worlds, actions, seats):
    """Marginalize each observer's own role instead of reading it from the game."""
    if not public_worlds or board.spec.identities_public:
        return ""
    deals, weights = public_worlds
    actor = board.me.id
    i = ids.index(actor)
    if len({row[i] for row in deals}) == 1:
        return ""
    from .global_evaluation import affinity
    from .mode_registry import identity_name
    public = Counter()
    by_observer = defaultdict(Counter)
    for row, w in zip(deals,weights):
        public[row[i]] += w
        for j, pid in enumerate(ids):
            if pid != actor and pid in board.live:
                by_observer[pid,row[j]][row[i]] += w
    true_role = board.me.identity
    prior = public[true_role]/sum(weights)
    most = max(public,key=public.get)
    estimates = []
    for pid in board.live:
        if pid == actor:
            continue
        estimate = 0.
        for role,prob in board.roles[pid].items():
            post = by_observer[pid,role]
            if post:
                estimate += prob*post[true_role]/post.total()
        estimates.append((estimate,pid))
    if not estimates:
        return ""
    high, observer = max(estimates)
    lines = [f"公开视角最像{identity_name(most)}{public[most]/sum(weights):.0%}，"
             f"真实身份权重{prior:.0%}，估计{seats[observer]}号最易识破你({high:.0%})。"]
    # One hypothetical evidence update per distinct observable play. No live writes.
    shifts = []
    for candidate in board.branches(actions)[0] if actions else ():
        sign = action_signal(actions[candidate.index])
        if not sign or not candidate.targets:
            continue
        targets = [ids.index(t) for t in candidate.targets if t != actor]
        if not targets:
            continue
        total = truth = 0.
        for row, w in zip(deals,weights):
            signal = sum(affinity(row[i],row[j])*(1.5 if row[j]=="lord" else .55)
                         for j in targets)/len(targets)
            weight = w*exp(sign*signal)
            total += weight
            if row[i] == true_role:
                truth += weight
        shifts.append(f"{candidate.label(seats)}后约{truth/total:.0%}")
    if shifts:
        lines.append("，".join(shifts)+"；收益相近可选较隐蔽的路线，争胜或争取队友信任时可亮明立场。")
    return "策略假设（非读心）"+"".join(lines)


def profile(counts):
    """Smoothed chance to favour attacks vs assistance among directed actions."""
    attacks, help_ = counts
    return (attacks+2)/(attacks+help_+4)


def policy_menu(actor, actions, pressure):
    """Sampled opponent preference. Never remove a legal target from the real game."""
    if not actor.alive or actor.hp <= 1:
        return actions
    if pressure:
        urgent = [a for a in actions if action_signal(a)<0 or
                  (a.get("card") or {}).get("name") in ("桃","无中生有")]
    else:
        urgent = [a for a in actions if action_signal(a)>0 or
                  (a.get("card") or {}).get("card_type")=="equipment" or
                  (a.get("card") or {}).get("name") in ("桃","无中生有")]
    return urgent + [{"type":"end_phase"}] if urgent else actions
