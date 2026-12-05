"""Web continuation and legacy migration tests: no network or paid calls."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from aiworld24.llm_mock import MockBackend,_json_after
from aiworld24.llm_backends import PolicyError
from aiworld24.checkpoint import load_team,capture_team,restore_team
from test_regression_integration import server
from test_hierarchy import world


def interrupted(server,monkeypatch):
    class Broken(MockBackend):
        def complete(self,system,user,schema):
            obs=_json_after(user,'ORGANIZATION OBSERVATION (JSON):\n')
            if obs and obs['turn']==2 and obs['you']['id']=='G':raise PolicyError('offline simulated API failure')
            return super().complete(system,user,schema)
    monkeypatch.setattr(server,'MockBackend',Broken)
    server.start(server.StartReq(mode='mock',society_mode='hierarchy',ordinary_agents=10,
                 organization_condition='half_gpt',gpt_model='gpt-test',claude_model='claude-test',
                 turns=3,delay=0,max_tokens_total=None,max_cost=None))
    run=server.HUB.run
    assert run.end_reason=='system_error' and run.engine.world.turn==2
    monkeypatch.setattr(server,'MockBackend',MockBackend)
    return run


def test_web_resume_rolls_back_partial_turn_and_keeps_usage_models_memory(server,monkeypatch):
    old=interrupted(server,monkeypatch);directory=server.LOGS/old.saved
    source={p.name:p.read_bytes() for p in directory.iterdir()}
    data=load_team(directory)
    assert data['turn']==1 and data['end_reason']=='system_error'
    used=sum(x['runtime']['call_count'] for x in data['team'])
    assert used==sum(rt.calls for rt in old.rts) and used>1
    response=server.resume_run(server.ResumeReq(name=old.saved,delay=0,max_tokens_total=None,max_cost=None))
    run=server.HUB.run
    assert response['start_turn']==2 and run.error is None and run.end_reason=='max_turns'
    assert run.assignment==old.assignment and run.generation==old.generation
    assert run.engine.world.turn==3 and run.engine.cfg['hierarchy']['version']=='hierarchy-v3'
    assert sum(r.calls for r in run.rts)>used
    assert any(x['turn']==1 for x in run.engine.prompts)
    assert len([x for x in run.engine.events if x['type']=='turn_state'])==3
    assert source=={p.name:p.read_bytes() for p in directory.iterdir()}
    meta=json.loads((server.LOGS/run.saved/'meta.json').read_text(encoding='utf8'))
    assert meta['resumed_from']==old.saved and meta['resume_turn']==2


def test_resume_rejects_exhausted_budget_and_completed_game(server,monkeypatch):
    old=interrupted(server,monkeypatch)
    with pytest.raises(HTTPException) as exc:
        server.resume_run(server.ResumeReq(name=old.saved,max_tokens_total=None,max_cost=0))
    assert exc.value.status_code==400
    server.resume_run(server.ResumeReq(name=old.saved,delay=0,max_tokens_total=None,max_cost=None))
    completed=server.HUB.run.saved
    with pytest.raises(HTTPException) as exc:server.resume_run(server.ResumeReq(name=completed))
    assert exc.value.status_code==400


def test_paid_resume_requires_confirmation_before_creating_backend(server,monkeypatch):
    old=interrupted(server,monkeypatch);p=server.LOGS/old.saved/'meta.json'
    meta=json.loads(p.read_text(encoding='utf8'));meta['mode']='llm';p.write_text(json.dumps(meta),encoding='utf8')
    monkeypatch.setattr(server,'BACKEND_FACTORY',lambda *args:pytest.fail('must not create a paid client'))
    with pytest.raises(HTTPException) as exc:server.resume_run(server.ResumeReq(name=old.saved))
    assert exc.value.status_code==400


def test_team_checkpoint_keeps_death_notifications_and_prompt_archive():
    e,_=world();e.run_turn();e._death_announced={'J'}
    assignment={i:{'slot':'A','provider':'openai','model':'mock'} for i in e.world.agents}
    data=capture_team(e,assignment,'mock')
    restored,_,_=restore_team(json.loads(json.dumps(data)),lambda s:MockBackend(0,model=s['model']))
    assert restored._death_announced=={'J'} and restored.prompts==e.prompts


def test_legacy_mixed_replay_verifies_partial_turn_offline(server,monkeypatch):
    old=interrupted(server,monkeypatch);p=server.LOGS/old.saved
    # Use a real-provider label with stored responses. Reconstruction must not instantiate an API client.
    (p/'checkpoint.json').unlink()
    meta=json.loads((p/'meta.json').read_text(encoding='utf8'));meta['mode']='llm'
    (p/'meta.json').write_text(json.dumps(meta),encoding='utf8')
    monkeypatch.setattr(server,'BACKEND_FACTORY',lambda *args:pytest.fail('offline replay called API'))
    data=load_team(p)
    assert data['turn']==1 and data['migration']['discarded_partial_turn']==2
    assert data['assignment']==meta['agent_models']
    assert sum(r['runtime']['call_count'] for r in data['team'])==sum(r.calls for r in old.rts)
