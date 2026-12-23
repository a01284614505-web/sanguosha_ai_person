"""Local ordinary three-player landlord rules; no currencies or event variants."""
import asyncio
import copy
from . import hero_draft
from .protocol import ENGINE_EVENT
from .seats import seat_of

MODE = '斗地主'
RULE_TEXT = ('斗地主为地主1人对农民2人；地主先行动且体力上限+1。初始手牌各4张。'
             '跋扈：准备阶段立即摸1张，本回合出杀上限+1（不是摸牌阶段额外摸）。'
             '飞扬：判定阶段开始可弃两张手牌及自己判定区的一张牌。'
             '共苦：首位农民阵亡后存活队友可摸2牌或回复1体力；无击杀反贼奖惩。'
             '地主死亡农民胜，农民全亡地主胜；农民同队且身份公开，不可当隐藏身份局判断。')


def is_mode(engine):
    return engine.game_state.mode == MODE


def scene_skills(player):
    if player.identity == 'landlord':
        return [{'name':'跋扈','type':'locked','description':'准备阶段摸1张牌，本回合出杀次数+1。'},
                {'name':'飞扬','type':'trigger','description':'判定阶段开始可弃两张手牌，弃置自己判定区一张牌。'}]
    if player.identity == 'farmer':
        return [{'name':'共苦','type':'trigger','description':'队友阵亡后可摸2张牌或回复1体力。'}]
    return []


def bid_options(high):
    return [{'key':str(n), 'bid':n, 'label':'不叫' if n == 0 else f'叫{n}分'}
            for n in [0, *range(high+1, 4)]]


def bid_by_rules(request):
    heroes = request.get('bid_heroes') or []
    scores = [hero_draft.score_hero(hero, 'landlord') for hero in heroes]
    score = max(scores, default=0)
    willing = 3 if score >= 16 else 2 if score >= 13 else 1 if score >= 10 else 0
    return [max((i for i,c in enumerate(request.get('choices') or []) if c.get('bid',0)<=willing),default=0)]


async def assign_by_bid(engine):
    state = engine.game_state
    players = state.players
    pool = engine._draft_pool()
    extras = min(2,max(0,len(pool)-len(players)))
    n = min(3,(len(pool)-extras)//len(players))
    if n < 1:
        raise ValueError('斗地主将池不足')
    hands = dict(zip((p.id for p in players),hero_draft.deal_candidates(pool,len(players),n,rng=state._rng)))
    start = state._rng.randrange(len(players))
    order = players[start:]+players[:start]
    high = 0
    winner = order[0]
    engine._draft = {'stage':'landlord_bid','lord_id':None,'pending':set()}
    for p in order:
        if engine.game_aborted:
            return {}
        engine._draft['pending']={p.id}
        await engine.emit(ENGINE_EVENT.STATE_CHANGED,state=engine.serialize(viewer_id=None))
        choices=bid_options(high)
        cards=hands[p.id]
        prompt='抢地主：你可以不叫，或选择高于当前最高分的叫分（3分立即成为地主）。当前最高分：'+str(high)+'。\n你的候选：\n'+'\n'.join(hero_draft.hero_text(hero) for hero in cards)
        request={'kind':'choose_option','skill_name':'叫地主','prompt':prompt,'context':{'highest_bid':high},
                 'choices':choices,'options':[{'label':c['label'],'key':c['key']} for c in choices],
                 'min_n':1,'max_n':1,'cancelable':False,'human_timeout':engine.human_action_timeout,
                 'bid_heroes':copy.deepcopy(cards)}
        result=await engine.request_choice(p,request)
        if engine.game_aborted:
            return {}
        choice=result.get('choice') or choices[0]
        bid=choice.get('bid',0)
        if bid not in [c['bid'] for c in choices]:
            bid=0
        await engine.log_event(f'{p.name}'+('不叫地主' if bid==0 else f'叫{bid}分'),event_kind='landlord_bid',actor_id=p.id,bid=bid)
        if bid > high:
            winner,high=p,bid
        if high==3:
            break
    high=max(1,high)
    used={h.get('id') for cards in hands.values() for h in cards}
    if extras:
        hands[winner.id].extend(hero_draft.deal_candidates(pool,1,extras,exclude_ids=used,rng=state._rng)[0])
    for p in players:
        p.identity='landlord' if p is winner else 'farmer'
        p.identity_revealed=True
        engine.ai_decision.reset_session(p.id)
    state._public_seats=None
    seat_of(state,winner.id)
    engine._landlord_candidate_hands=hands
    await engine.log_event(f'{winner.name}成为地主（{high}分）',event_kind='landlord_assigned',actor_id=winner.id,bid=high)
    return {'first_player':winner,'landlord':[winner],'farmer':[p for p in players if p is not winner]}


async def draft(engine):
    state=engine.game_state
    landlord=state.current_player
    hands=engine._landlord_candidate_hands
    engine._draft.update(stage='landlord_heroes',lord_id=landlord.id,pending={p.id for p in state.players})
    await engine.emit(ENGINE_EVENT.STATE_CHANGED,state=engine.serialize(viewer_id=None))
    async def pick(p):
        cards=hands[p.id]
        teammates=[other for other in state.players if other is not p and other.identity==p.identity]
        partner=[hero_draft.public_hero_card(h) for teammate in teammates for h in hands[teammate.id]]
        request={'kind':'choose_hero','prompt':'请选择你的武将','context':{},'min_n':1,'max_n':1,'cancelable':False,
                 'choices':copy.deepcopy(cards),'options':[{'label':h.get('name',''),'key':h.get('id')} for h in cards],
                 'human_timeout':engine.human_action_timeout,'hero_cards':[hero_draft.public_hero_card(h) for h in cards],
                 'draft':{'stage':'landlord_heroes','identity':p.identity,'seat':seat_of(state,p.id),'mode':MODE,
                          'lord_hero':None,'hp_bonus':int(p is landlord),'teammate_candidates':partner}}
        try:
            answer=await engine.request_choice(p,request)
        except asyncio.CancelledError:
            raise
        except Exception:
            answer={}
        chosen=answer.get('choice')
        if not isinstance(chosen,dict) or chosen.get('id') not in {h.get('id') for h in cards}:
            chosen=cards[hero_draft.pick_by_rules(cards,p.identity,None,state._rng)]
        engine._draft['pending'].discard(p.id)
        if not engine.game_aborted:
            await engine.emit(ENGINE_EVENT.STATE_CHANGED,state=engine.serialize(viewer_id=None))
        return chosen
    picks=await asyncio.gather(*(pick(p) for p in state.players))
    if engine.game_aborted:
        return
    for p,h in zip(state.players,picks):
        engine.set_hero(p,h)
        await engine._reveal_pick(p,h,hands[p.id])
    for p in state.players:
        engine.ai_decision.reset_session(p.id)
    del engine._landlord_candidate_hands
    state.deal_initial_hands()
    engine._draft=None
    await engine.emit(ENGINE_EVENT.STATE_CHANGED,state=engine.serialize(viewer_id=None))


async def before_phase(engine,player,phase):
    if not is_mode(engine) or player.identity!='landlord' or not player.alive or engine.game_aborted:
        return
    name=getattr(phase,'value',phase)
    if name=='prepare' and not player.flags.get('landlord_bahu_prepared'):
        player.flags['landlord_bahu_prepared']=True
        if player.max_sha<999:
            player.max_sha+=1
        engine.skill_manager.record(player,'跋扈','activate')
        await engine.skill_manager.draw_cards(player,1,'跋扈')
        await engine.log_event(f'{player.name}发动【跋扈】',actor_id=player.id,skill_name='跋扈')
    if name!='judge' or player.flags.get('landlord_feiyang_checked'):
        return
    player.flags['landlord_feiyang_checked']=True
    if len(player.hand)<2 or not player.judge_area:
        return
    cost=await engine.ask_choose_cards(player,'【飞扬】：可弃置两张手牌，清除判定区一张牌；取消则不发动',list(player.hand),min_n=2,max_n=2,cancelable=True,skill_name='飞扬')
    if len(cost)!=2 or engine.game_aborted or not player.alive:
        return
    target=await engine.ask_choose_cards(player,'【飞扬】：请选择要弃置的一张判定区牌',list(player.judge_area),zone='judge',min_n=1,max_n=1,cancelable=True,skill_name='飞扬判定')
    if (len(target)!=1 or target[0] not in player.judge_area or engine.game_aborted or not player.alive
            or len({c.id for c in cost})!=2 or not all(c in player.hand for c in cost)):
        return
    engine.skill_manager.begin_loss_batch(player,'飞扬')
    try:
        for c in cost:
            if not await engine.skill_manager.discard_card(player,c,'飞扬'):
                return
        await engine.move_card(target[0],'judge','discard',from_owner=player,reason='飞扬',actor_id=player.id)
    finally:
        await engine.skill_manager.finish_loss_batch(player)
    engine.skill_manager.record(player,'飞扬','activate')
    await engine.log_event(f'{player.name}发动【飞扬】',actor_id=player.id,skill_name='飞扬')


async def compensate(engine,victim):
    if not is_mode(engine) or victim.identity!='farmer' or victim.alive or engine.game_aborted:
        return
    if victim.flags.get('landlord_death_compensated'):
        return
    partner=next((p for p in engine.game_state.players if p is not victim and p.alive and p.identity=='farmer'),None)
    if partner is None:
        return
    victim.flags['landlord_death_compensated']=True
    choices=[{'key':'draw','label':'摸两张牌'}]
    if partner.hp<partner.max_hp:
        choices.append({'key':'recover','label':'回复一点体力'})
    choices.append({'key':'pass','label':'不发动'})
    picked=await engine.ask_choose_option(partner,'【共苦】：农民队友已经阵亡，请选择补偿',choices,skill_name='共苦')
    if engine.game_aborted or not partner.alive or not picked:
        return
    if picked.get('key')=='draw':
        engine.skill_manager.record(partner,'共苦','activate')
        await engine.skill_manager.draw_cards(partner,2,'共苦')
    elif picked.get('key')=='recover' and partner.hp<partner.max_hp:
        engine.skill_manager.record(partner,'共苦','activate')
        await engine.skill_manager.recover(partner,1,reason='共苦')
