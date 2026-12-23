"""Use the actual server's single-player routing, selection ACK and persistence."""
import asyncio
import json
import random

import pytest

from game_engine.mode_registry import get_mode
from game_engine.seats import seat_of
from game_server import GameServer, GameLogStore


@pytest.mark.parametrize('mode', ['2v2','斗地主'])
def test_formal_mode_server_entry_and_history(mode, tmp_path):
    async def scenario():
        random.seed(20261223)
        server = GameServer(history_path=tmp_path / 'history.json', recovery_path=tmp_path / 'recovery')
        server.game_logs = GameLogStore(tmp_path / 'logs')
        selections=[]; messages=[]
        class Socket:
            async def send(self, raw):
                row=json.loads(raw);messages.append(row)
                gid=server.ws_map.get(self)
                engine=server.engines.get(gid)
                if row.get('animation_id'):
                    await server.do_animation_done(row)
                if row['type']=='require_response':
                    assert row['player_id']==0
                    selections.append(row)
                    assert engine.submit_response_status(row['request_id'],0,player_id=0)['status']=='accepted'
                if row['type']=='game_state' and row.get('state',{}).get('hero_draft',{}).get('active') is False:
                    if engine and not engine.game_state.game_over and not engine._trustee_active:
                        engine.set_trustee(True,source='rules')
        s=Socket(); spec=get_mode(mode)
        cfg={'mode':mode,'hero_draft':'standard','rank_human_seat':4,'deck_id':'standard',
             'profile_id':'entry','ais':[{'name':f'AI{i}','api_key':''} for i in range(spec.ai_count)],
             'chat':{'enabled':False}}
        await server.do_create(s,cfg)
        gid=server.ws_map[s];engine=server.engines[gid]
        engine.game_config['phase_delay']=0
        engine.game_config['turn_delay']=0
        engine.max_turns=100
        try:
            await asyncio.wait_for(server.tasks[gid],timeout=20)
            ends=[r for r in messages if r['type']=='game_end']
            assert len(ends)==1 and ends[0]['winner'] in spec.identities+('draw',)
            assert any(r['kind']=='choose_hero' for r in selections)
            assert not any(r['type']=='error' for r in messages)
            assert server.history.profile('entry')['history'][0]['mode']==mode
            if mode=='2v2':
                assert seat_of(engine.game_state,0)==4
                pick=next(r for r in selections if r['kind']=='choose_hero')
                assert len(pick['draft']['teammate_candidates'])==5
            else:
                bids=[r for r in selections if r.get('selection',{}).get('skill_name')=='叫地主']
                assert bids and len(bids[0]['bid_heroes'])==3
                assert all('bid_heroes' not in r.get('state',{}) for r in messages)
                own=next(r for r in engine.draft_record if r['player_id']==0)
                assert {h['id'] for h in bids[0]['bid_heroes']} <= set(own['candidates'])
                assert seat_of(engine.game_state,next(p.id for p in engine.game_state.players if p.identity=='landlord'))==1
        finally:
            task=server.tasks.get(gid)
            if task and not task.done():
                task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(scenario())
