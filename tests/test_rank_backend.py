import asyncio
import random
from collections import Counter

import pytest

from game_engine import MainEngine
from game_engine.config_validator import normalize_config
from game_engine.card_knowledge import current_view, face_of
from game_engine.public_situation import build_private_situation, build_public_situation
from game_engine.rank_rules import ordered_players, settle_death
from game_engine.seats import seat_of
from game_engine.game_history import GameHistoryStore
from tests.test_plan_f3_two_v_two import config, all_cards

def engine_for(seat=1, **kwargs):
    from game_engine.identity_system import IdentitySystem
    e=MainEngine(normalize_config(config(rank_human_seat=seat, **kwargs)))
    order=ordered_players(e.game_state)
    IdentitySystem.assign_identities(order, "2v2")
    e.game_state.current_player = order[0]
    e.game_state.current_player_index = e.game_state.players.index(order[0])
    e.game_state.round_anchor_index = e.game_state.current_player_index
    return e

@pytest.mark.parametrize("seat", [1,2,3,4])
def test_all_seats_rotation_first_draw_and_private_views(seat):
    e=engine_for(seat)
    s=e.game_state
    order=ordered_players(s)
    assert seat_of(s,0)==seat
    assert [p.identity for p in order]==["team_a","team_b","team_b","team_a"]
    assert [len(p.hand) for p in order]==[4,4,4,5]
    assert [e.phase_draw_count(p,2) for p in order]==[1,2,2,2]
    assert e.phase_draw_count(order[0],3)==2
    e.completed_turns=4
    assert e.phase_draw_count(order[0],2)==2
    assert e.serialize(viewer_id=None).get("teammate_hand") is None
    assert e.serialize(viewer_id=999).get("teammate_hand") is None
    for p in order:
        partner=next(q for q in order if q is not p and q.identity==p.identity)
        snap=e.serialize(viewer_id=p.id)["teammate_hand"]
        assert snap["player_id"]==partner.id
        assert {c["id"] for c in snap["cards"]}=={c.id for c in partner.hand}
        private=build_private_situation(e,p)["teammate_hand"]
        assert private==snap
        assert "teammate_hand" not in build_public_situation(e)
        v=current_view(s,p.id)
        assert v is not None
        assert v.fixed[partner.id,"hand"]==Counter(map(face_of,partner.hand))
    partner=order[-1]; own=order[0]; opponent=order[1]
    drawn=s.draw_card(partner,1)[0]
    for p in (partner,own):
        assert current_view(s,p.id).fixed[partner.id,"hand"]==Counter(map(face_of,partner.hand))
    ov=current_view(s,opponent.id)
    assert ov is not None and ov.fixed.get((partner.id,"hand"),Counter()).total()<len(partner.hand)

@pytest.mark.parametrize("bad", [0,5,True,"2"])
def test_invalid_seat_rejected(bad):
    with pytest.raises(ValueError):
        normalize_config(config(rank_human_seat=bad))

def test_team_death_reward_is_once_and_no_kill_prize():
    async def scenario():
        e=engine_for()
        a,b,c,d=ordered_players(e.game_state)
        b.alive=False
        old=[len(p.hand) for p in (a,c,d)]
        # use the actual settlement hook following death; test duplicate call
        await e.card_system._settle_identity_death(b,a)
        assert [len(p.hand) for p in (a,c,d)]==[old[0],old[1]+1,old[2]]
        await settle_death(e.card_system,b)
        assert len(c.hand)==old[1]+1
        c.alive=False
        await e.card_system._settle_identity_death(c,d)
        assert e.game_state.game_over and e.game_state.winner=="team_a"
    asyncio.run(scenario())

def test_standard_draft_all_candidates_unique_and_team_only():
    async def scenario():
        random.seed(20261223)
        e=engine_for(3,hero_draft="standard")
        s=e.game_state
        e._draft={"stage":"team","lord_id":None,"pending":set()}
        seen={}
        async def choose(player,request):
            seen[player.id]=request
            return {"choice":request["choices"][0]}
        e.request_choice=choose
        await e._draft_heroes()
        chosen=[p.hero["id"] for p in s.players]
        assert len(set(chosen))==4
        assert sum(len(r["choices"]) for r in seen.values())==20
        assert len({h["id"] for r in seen.values() for h in r["choices"]})==20
        for p in s.players:
            ally=next(q for q in s.players if q is not p and q.identity==p.identity)
            r=seen[p.id]
            assert [x["id"] for x in r["draft"]["teammate_candidates"]]==[x["id"] for x in seen[ally.id]["choices"]]
            assert r["draft"]["lord_hero"] is None
        assert [len(p.hand) for p in ordered_players(s)]==[4,4,4,5]
        assert len(all_cards(s))==108
    asyncio.run(scenario())

def test_local_rank_progress_persists_idempotently_without_cheat(tmp_path):
    store=GameHistoryStore(tmp_path/"history.json")
    def end(winner,cheat=False):
        return {"winner":winner,"cheat":cheat,"state":{"mode":"2v2","round":5,"players":[
            {"is_ai":False,"identity":"team_a","alive":True}]}}
    first=store.record_result("test","g1",end("team_a"))
    assert first["profile"]["local_rank_2v2"]=={"wins":1,"losses":0,"stars":1}
    assert store.record_result("test","g1",end("team_a"))==first
    store.record_result("test","g2",end("team_b",True))
    final=store.record_result("test","g3",end("team_b"))
    assert final["profile"]["local_rank_2v2"]=={"wins":1,"losses":1,"stars":0}

def test_rank_recovery_preserves_rotation_and_private_hand():
    from game_engine.recovery import dump_engine, restore_engine
    e=engine_for(4)
    restored=restore_engine(dump_engine(e),MainEngine)
    assert seat_of(restored.game_state,0)==4
    for p in restored.game_state.players:
        assert restored.serialize(viewer_id=p.id)["teammate_hand"]==e.serialize(viewer_id=p.id)["teammate_hand"]
        assert current_view(restored.game_state,p.id) is not None

@pytest.mark.parametrize("draft", ["free","standard"])
def test_rank_three_fake_model_seats_full_game(monkeypatch,tmp_path,draft):
    import json
    async def scenario():
        random.seed(20261223)
        e=MainEngine(normalize_config(config(
            rank_human_seat=4, hero_draft=draft, chat={"enabled":False},
            ai_ablation={"paired_rollout":False},
            ais=[{"name":f"P{i}","provider":"openai","apiKey":f"offline-rank-key-{i}",
                  "apiUrl":"http://localhost:1/v1","model":f"mock-{i}"} for i in range(1,4)])))
        ai=e.ai_decision
        ai.cache_stats_path=str(tmp_path/"cache-rank.jsonl")
        pending={}; calls=[]; failures=[]
        class FakeGateway:
            async def call_ai(self,**kw):
                pid=int(kw["model"].split("-")[-1])
                assert kw["api_key"]==f"offline-rank-key-{pid}"
                kind,data=pending[pid]
                calls.append((pid,kind))
                prompt=kw["messages"][-1]["content"]
                if kind=="hero":
                    assert "【选将】2v2" in prompt
                    assert "你的队友备选武将" in prompt
                else:
                    assert "【引擎权威当前公开状态】" in prompt
                    assert "本局模式：2v2" in kw["messages"][1]["content"]
                return json.dumps(data),{}
        ai.gateway=FakeGateway()
        def checked(kind, method, choose):
            async def f(player,arg):
                if player.id==0:
                    return await method(player,arg)
                key="hero" if kind=="choice" and arg.get("kind")=="choose_hero" else kind
                pending[player.id]=(key,choose(player,arg))
                try:
                    ret=await method(player,arg)
                    if ai.last_failure.get(player.id): failures.append((player.id,kind,ai.last_failure[player.id]))
                    return ret
                finally:
                    pending.pop(player.id,None)
            return f
        def play(p,actions):
            picked=ai.simple_ai_decision(p,actions)
            return {"action_index":actions.index(picked["action"]),
                    "target_ids":[seat_of(e.game_state,i) for i in picked["target_ids"]],
                    "reasoning":"模拟合法操作"}
        def respond(p,request):
            index=ai.simple_response_decision(p,request)
            return {"option_index":index if index is not None else len(request["options"])-1}
        def choose(p,request):
            return {"option_indices":ai.simple_choice_decision(p,request)}
        monkeypatch.setattr(ai,"make_decision",checked("play",ai.make_decision,play))
        monkeypatch.setattr(ai,"make_response_decision",checked("response",ai.make_response_decision,respond))
        monkeypatch.setattr(ai,"make_choice_decision",checked("choice",ai.make_choice_decision,choose))
        e.set_trustee(True,source="rules")
        original=e.execute_action; invalid=[]; ends=[]
        async def checked_action(p,action,targets=None):
            result=await original(p,action,targets)
            if not result and not (action.get("skill_name")=="激将" and action.get("variant")=="borrow_sha"):
                invalid.append((p.id,action))
            return result
        e.execute_action=checked_action
        e.on("game_end",lambda **event: ends.append(event))
        winner=await e.run()
        assert winner in {"team_a","team_b","draw"} and len(ends)==1
        assert not failures and not invalid
        assert any(kind=="play" for _,kind in calls)
        assert any(kind=="response" for _,kind in calls)
        if draft=="standard":
            assert {pid for pid,kind in calls if kind=="hero"}=={1,2,3}
        assert seat_of(e.game_state,0)==4
        ids=[c.id for c in all_cards(e.game_state)]
        assert len(ids)==len(set(ids))==108
    asyncio.run(scenario())



def test_public_team_rule_ai_protects_ally_and_not_enemy():
    e=engine_for(1)
    a,b,c,d=ordered_players(e.game_state)
    ai=e.ai_decision
    req={"kind":"wuxie","options":[{"available":True}],
         "context":{"card_name":"过河拆桥","targets":[d],"layer":1}}
    assert ai.simple_response_decision(a,req)==0
    req["context"]["targets"]=[b]
    assert ai.simple_response_decision(a,req) is None
    req["context"]["card_name"]="无中生有"
    assert ai.simple_response_decision(a,req)==0
    req["context"]["layer"]=2
    assert ai.simple_response_decision(a,req) is None
    req={"kind":"choose_players","candidate_ids":[d.id,b.id],
         "min_n":1,"max_n":1,"context":{"all_players":[a,b,c,d],"intent":"harm"}}
    assert ai.simple_choice_decision(a,req)==[1]
    req["context"]["intent"]="benefit"
    assert ai.simple_choice_decision(a,req)==[0]
