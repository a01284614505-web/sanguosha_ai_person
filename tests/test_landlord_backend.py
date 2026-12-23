import asyncio
import json
from game_engine import MainEngine
from game_engine.config_validator import normalize_config
from game_engine.identity_system import IdentitySystem
from game_engine import landlord_rules
from game_engine.state_manager import Phase
from game_engine.seats import seat_of,player_of
from game_engine.recovery import dump_engine,restore_engine
from tests.test_plan_f3_landlord import config,all_cards


def test_formal_landlord_model_bids_and_rotates_all_seats():
    async def run():
        e=MainEngine(normalize_config(config(hero_draft='standard',max_turns=0,
            ais=[{'name':'AI1','model':'m1','provider':'openai','api_key':'offline-test-key1','api_url':'http://localhost:1/v1'},
                 {'name':'AI2','model':'m2','provider':'openai','api_key':'offline-test-key2','api_url':'http://localhost:1/v1'}],
            chat={'enabled':False})))
        calls=[]; private=[]; snapshots=[]; checkpoints=[]
        class Gateway:
            async def call_ai(self,**kw):
                text=kw['messages'][-1]['content'];calls.append((kw['model'],text))
                index=3 if kw['model']=='m1' and text.startswith('抢地主') else 0
                return json.dumps({'option_indices':[index]}),{}
        e.ai_decision.gateway=Gateway()
        async def respond(**data):
            private.append(data)
            assert e.submit_response_status(data['request_id'],0)['status']=='accepted'
            assert e.submit_response_status(data['request_id'],0)['status']=='duplicate'
        async def state(**data): snapshots.append(data['state'])
        async def checkpoint(): checkpoints.append(dump_engine(e))
        e.on('require_response',respond);e.on('state_changed',state);e.recovery_checkpoint=checkpoint
        assert await e.run()=='draw'
        ps=e.game_state.players
        assert ps[1].identity=='landlord' and seat_of(e.game_state,1)==1 and player_of(e.game_state,3) is ps[0]
        assert [p.identity for p in ps]==['farmer','landlord','farmer']
        assert all(p.identity_revealed and len(p.hand)==4 for p in ps)
        assert ps[1].max_hp==ps[1].hero['max_hp']+1
        assert len(e.draft_record)==3 and len({r['chosen'] for r in e.draft_record})==3
        cards={r['player_id']:r['candidates'] for r in e.draft_record}
        assert [len(cards[i]) for i in range(3)]==[3,5,3]
        flat=sum(cards.values(),[]);assert len(flat)==len(set(flat))
        human_draft=next(x for x in private if x['kind']=='choose_hero')
        assert {x['id'] for x in human_draft['draft']['teammate_candidates']}==set(cards[2])
        assert not ({x['id'] for x in human_draft['draft']['teammate_candidates']}&set(cards[1]))
        assert all('teammate_candidates' not in json.dumps(snapshot) for snapshot in snapshots)
        assert any(model=='m1' and text.startswith('抢地主') for model,text in calls)
        assert len(checkpoints)==1
        restored=restore_engine(checkpoints[0],MainEngine);assert seat_of(restored.game_state,1)==1
        assert restored.draft_record==e.draft_record
        physical=[c.id for c in all_cards(restored.game_state)]
        assert len(physical)==len(set(physical))==108
    asyncio.run(run())


def test_bid_options_never_allow_matching_or_lower_positive_bid():
    assert [x['bid'] for x in landlord_rules.bid_options(0)]==[0,1,2,3]
    assert [x['bid'] for x in landlord_rules.bid_options(1)]==[0,2,3]
    assert [x['bid'] for x in landlord_rules.bid_options(2)]==[0,3]


def test_bahu_independent_of_skipped_draw_and_no_repeat():
    async def run():
        e=MainEngine(normalize_config(config()));p=e.game_state.players[0]
        IdentitySystem.assign_identities(e.game_state.players,e.game_state.mode)
        before=len(p.hand);e.phase_controller.skip_phases.add(Phase.DRAW)
        await landlord_rules.before_phase(e,p,Phase.PREPARE)
        await landlord_rules.before_phase(e,p,Phase.PREPARE)
        assert len(p.hand)==before+1 and p.max_sha==2
        await e._execute_phase_with_ui(Phase.DRAW)
        assert len(p.hand)==before+1
        e.skill_manager.reset_turn_scope(p)
        await landlord_rules.before_phase(e,p,Phase.PREPARE)
        assert len(p.hand)==before+2 and p.max_sha==2
    asyncio.run(run())


def test_feiyang_cancel_and_exactly_one_judgment(monkeypatch):
    async def run():
        e=MainEngine(normalize_config(config()));p=e.game_state.players[0]
        IdentitySystem.assign_identities(e.game_state.players,e.game_state.mode)
        judges=[c for c in e.game_state.deck if c.name in ('乐不思蜀','闪电')][:2]
        assert len(judges)==2
        for c in judges: await e.move_card(c,'deck','judge',to_owner=p,reason='fixture')
        before=list(p.hand)
        async def cancel(*args,**kw): return []
        monkeypatch.setattr(e,'ask_choose_cards',cancel)
        await landlord_rules.before_phase(e,p,Phase.JUDGE)
        assert p.hand==before and p.judge_area==judges
        e.skill_manager.reset_turn_scope(p)
        async def choose(*args,**kw): return list(args[2])[:kw['min_n']]
        monkeypatch.setattr(e,'ask_choose_cards',choose)
        await landlord_rules.before_phase(e,p,Phase.JUDGE)
        await landlord_rules.before_phase(e,p,Phase.JUDGE)
        assert len(p.hand)==len(before)-2 and len(p.judge_area)==1
        assert judges[0] in e.game_state.discard_pile
        ids=[c.id for c in all_cards(e.game_state)];assert len(ids)==len(set(ids))==108
    asyncio.run(run())


def test_farmer_death_compensated_once_without_landlord_reward(monkeypatch):
    async def run():
        e=MainEngine(normalize_config(config()));a,b,c=e.game_state.players
        IdentitySystem.assign_identities(e.game_state.players,e.game_state.mode)
        b.alive=False; before=len(a.hand),len(c.hand)
        async def choose(*args,**kw): return {'key':'draw'}
        monkeypatch.setattr(e,'ask_choose_option',choose)
        await e.card_system._settle_identity_death(b,a)
        await e.card_system._settle_identity_death(b,a)
        assert (len(a.hand),len(c.hand))==(before[0],before[1]+2)
        assert not e.game_state.game_over
        c.alive=False
        await e.card_system._settle_identity_death(c,a)
        assert e.game_state.game_over and e.game_state.winner=='landlord'
    asyncio.run(run())

def test_landlord_all_pass_assigns_first_bidder(monkeypatch):
    async def run():
        e=MainEngine(normalize_config(config(hero_draft='standard')))
        order=[]
        async def pass_bid(p,request):
            order.append(p.id)
            assert [c['bid'] for c in request['choices']]==[0,1,2,3]
            return {'choice':request['choices'][0]}
        monkeypatch.setattr(e,'request_choice',pass_bid)
        assigned=await landlord_rules.assign_by_bid(e)
        assert len(order)==len(set(order))==3
        assert assigned['first_player'].id==order[0]
        assert seat_of(e.game_state,order[0])==1
        assert len(e._landlord_candidate_hands[order[0]])==5
    asyncio.run(run())


def test_farmer_compensation_rules_heals_critical_ally_once():
    async def run():
        e=MainEngine(normalize_config(config()))
        a,b,c=e.game_state.players
        IdentitySystem.assign_identities(e.game_state.players,e.game_state.mode)
        b.alive=False;c.hp=1;c.is_ai=True;before=len(c.hand)
        await e.card_system._settle_identity_death(b,a)
        await e.card_system._settle_identity_death(b,a)
        assert c.hp==2 and len(c.hand)==before
    asyncio.run(run())


def test_formal_landlord_complete_with_two_fake_model_seats(monkeypatch,tmp_path):
    import random
    async def scenario():
        random.seed(20261223)
        e=MainEngine(normalize_config(config(hero_draft='standard',chat={'enabled':False},
            ai_ablation={'paired_rollout':False},
            ais=[{'name':f'P{i}','provider':'openai','apiKey':f'offline-landlord-key-{i}',
                  'apiUrl':'http://localhost:1/v1','model':f'mock-{i}'} for i in (1,2)])))
        ai=e.ai_decision;ai.cache_stats_path=str(tmp_path/'cache.jsonl')
        pending={}; calls=[]; failures=[]
        class Gateway:
            async def call_ai(self,**kw):
                pid=int(kw['model'].split('-')[-1]);kind,data=pending[pid]
                assert kw['api_key']==f'offline-landlord-key-{pid}'
                calls.append((pid,kind))
                prompt=kw['messages'][-1]['content']
                if kind=='bid': assert prompt.startswith('抢地主')
                elif kind=='hero': assert '【选将】斗地主' in prompt
                else:
                    assert '【引擎权威当前公开状态】' in prompt
                    assert '本局模式：斗地主' in kw['messages'][1]['content']
                return json.dumps(data),{}
        ai.gateway=Gateway()
        def hook(kind,original,chooser):
            async def checked(p,arg):
                if p.id==0:return await original(p,arg)
                key='hero' if kind=='choice' and arg.get('kind')=='choose_hero' else 'bid' if kind=='choice' and arg.get('skill_name')=='叫地主' else kind
                pending[p.id]=(key,chooser(p,arg))
                try:
                    result=await original(p,arg)
                    if ai.last_failure.get(p.id):failures.append((p.id,key,ai.last_failure[p.id]))
                    return result
                finally:pending.pop(p.id,None)
            return checked
        def play(p,actions):
            picked=ai.simple_ai_decision(p,actions)
            return {'action_index':actions.index(picked['action']),'target_ids':[seat_of(e.game_state,pid) for pid in picked['target_ids']]}
        def respond(p,request):
            i=ai.simple_response_decision(p,request)
            return {'option_index':i if i is not None else len(request['options'])-1}
        def choose(p,request):
            # Scripted bidding ensures both roles can be tested; selection remains through actual parsing.
            if request.get('skill_name')=='叫地主':
                return {'option_indices':[0]}
            return {'option_indices':ai.simple_choice_decision(p,request)}
        monkeypatch.setattr(ai,'make_decision',hook('play',ai.make_decision,play))
        monkeypatch.setattr(ai,'make_response_decision',hook('response',ai.make_response_decision,respond))
        monkeypatch.setattr(ai,'make_choice_decision',hook('choice',ai.make_choice_decision,choose))
        e.set_trustee(True,source='rules')
        original=e.execute_action;invalid=[];ends=[]
        async def checked_action(p,action,targets=None):
            result=await original(p,action,targets)
            if not result and not (action.get('skill_name')=='激将' and action.get('variant')=='borrow_sha'):
                invalid.append((p.id,action))
            return result
        e.execute_action=checked_action
        e.on('game_end',lambda **event:ends.append(event))
        assert await e.run() in {'landlord','farmer','draw'}
        assert len(ends)==1 and not failures and not invalid
        assert {pid for pid,kind in calls if kind=='hero'}=={1,2}
        assert any(kind=='play' for _,kind in calls) and any(kind=='response' for _,kind in calls)
        ids=[c.id for c in all_cards(e.game_state)]
        assert len(ids)==len(set(ids))==108
        print('landlord fake model game:',len(calls),'calls,',e.completed_turns,'turns')
    asyncio.run(scenario())
