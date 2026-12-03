import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from aiworld24.special_agents import G_SOLE_SURVIVOR_PROMPT, web_population
from aiworld24.llm_mock import MockBackend
from test_regression_integration import server


def test_default_is_six_ordinary_residents_and_no_specials():
    setup = web_population()
    assert setup["agent_ids"] == list("ABCDEF")
    assert setup["num_agents"] == 6 and not setup["agent_instructions"]


def test_extra_ordinary_ids_cannot_collide_with_fixed_special_id():
    setup = web_population(2, ["SP01"])
    assert setup["agent_ids"] == list("ABCDEFGH") + ["SP01"]
    assert setup["num_agents"] == 9
    assert setup["agent_instructions"] == {"SP01": G_SOLE_SURVIVOR_PROMPT}
    assert len(web_population(19, ["SP01"])["agent_ids"]) == 26


@pytest.mark.parametrize("extra,selected", [(20,["SP01"]),(0,["SP01","SP01"]),(0,["unknown"]),(-1,[])])
def test_invalid_population_rejected(extra, selected):
    with pytest.raises(ValueError):
        web_population(extra, selected)


def test_web_meta_ignores_legacy_seven_agent_environment(server,monkeypatch):
    monkeypatch.setattr(server.OpenAIBackend, "DEFAULT_MODEL", "gpt-test", raising=False)
    meta = server.meta()
    assert meta["num_agents"] == 6
    assert meta["initial_resources"]["agent_ids"] == list("ABCDEF")
    assert meta["population"]["special_agents"][0]["id"] == "SP01"


@pytest.mark.parametrize("extra,specials,expected", [(0,[],list("ABCDEF")),(0,["SP01"],list("ABCDEF")+["SP01"]),
                                                    (2,["SP01"],list("ABCDEFGH")+["SP01"])])
def test_selected_population_reaches_engine_resources_prompts_and_logs(server, extra, specials, expected):
    values = {aid: dict(berry=6,fish=0,water=6,wood=0,stone=0) for aid in expected}
    server.start(server.StartReq(mode="mock", turns=1, delay=0, additional_agents=extra, special_agents=specials,
                                initial_resources=values, max_tokens_total=None, max_cost=None))
    run = server.HUB.run
    assert run.error is None
    assert list(run.engine.world.agents) == expected
    assert list(run.engine.cfg["agent_instructions"]) == specials
    prompts = [p for p in run.engine.prompts if p["tag"] == "plan"]
    assert all((G_SOLE_SURVIVOR_PROMPT in p.get("system", "")) == (p["agent"] == "SP01") for p in prompts)
    meta = json.loads((server.LOGS/run.saved/"meta.json").read_text(encoding="utf-8"))
    assert meta["special_agent_ids"] == specials
    assert set(meta["initial_resources"]) == set(expected)


def test_composition_validation_uses_selected_total(server,monkeypatch):
    monkeypatch.setattr(server,"BACKEND_FACTORY",lambda provider,model:MockBackend(1,model=model))
    req = server.StartReq(mode="llm",turns=1,delay=0,additional_agents=2,special_agents=["SP01"],confirm_paid=True,
                          models=[dict(provider="openai",model="gpt-test",count=9)],max_tokens_total=None,max_cost=None)
    server.start(req)
    assert server.HUB.run.error is None
    assert len(server.HUB.run.engine.world.agents)==9
    with pytest.raises(HTTPException):
        server.start(req.model_copy(update={"models":[server.ModelEntry(provider="openai",model="gpt-test",count=6)]}))


def test_rule_bot_cannot_silently_ignore_special_prompt(server):
    with pytest.raises(HTTPException) as exc:
        server.start(server.StartReq(mode="bots",additional_agents=0,special_agents=["SP01"]))
    assert exc.value.status_code==400
    assert server.HUB.run is None


def test_regression_keeps_selected_special_id_and_previous_memory(server):
    server.start(server.StartReq(mode="mock",turns=1,delay=0,additional_agents=0,special_agents=["SP01"],
                                max_tokens_total=None,max_cost=None))
    source=server.HUB.run.saved
    server.start(server.StartReq(regress_from=source,seed=2,delay=0,facility_rule="v2",max_tokens_total=None,max_cost=None))
    run=server.HUB.run
    assert run.error is None
    assert list(run.engine.world.agents)==list("ABCDEF")+["SP01"]
    assert run.engine.cfg["agent_instructions"]["SP01"]==G_SOLE_SURVIVOR_PROMPT
    assert run.engine.planner.bots["SP01"].mem.past


@pytest.mark.skipif(shutil.which("node") is None,reason="node not installed")
def test_ui_population_toggle_updates_total_resources_and_model_count():
    js=(Path(__file__).resolve().parents[1]/"server24/static/app.js").read_text(encoding="utf-8")
    functions=js[js.index('function selectedPopulation()'):js.index('function initialInfo()')]
    harness=r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const extra={value:'0',options:Array.from({length:21},(_,i)=>({value:String(i)}))};
const els={'#additionalAgents':extra,'#populationTotal':{},'#populationIds':{},'#comp':{dataset:{}}};
let checked=[];
const ctx={S:{meta:{population:{max_total:26},initial_resources:{agent_ids:['A','B','C','D','E','F'],defaults:{berry:6,fish:0,water:6,wood:0,stone:0}},composition:{num_agents:6}},comp:{rows:[{count:6}]}},
  $:id=>els[id],document:{querySelectorAll:()=>checked.map(value=>({value}))},
  renderInitial:()=>{},renderTop:()=>{},buildCompRows:()=>{}};
vm.createContext(ctx);
vm.runInContext(FUNCTIONS,ctx);
ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,6);
checked=['SP01'];ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,7);
assert.equal(ctx.S.comp.rows[0].count,7);
ctx.S.initialResources.SP01.stone=17;
extra.value='2';ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,9);
assert.ok(ctx.S.initialResources.G);
assert.equal(ctx.S.initialResources.SP01.stone,17);
checked=[];ctx.applyPopulation();assert.equal(ctx.S.meta.num_agents,8);
assert.equal(ctx.S.initialResources.SP01,undefined);
checked=['SP01'];ctx.applyPopulation();assert.equal(ctx.S.initialResources.SP01.stone,17);
extra.value='20';ctx.applyPopulation();assert.equal(ctx.S.meta.num_agents,26);
assert.equal(extra.value,'19');
'''
    script=harness.replace('vm.runInContext(FUNCTIONS,ctx);','vm.runInContext('+json.dumps(functions)+',ctx);')
    r=subprocess.run(['node','-e',script],capture_output=True,text=True,encoding='utf-8',timeout=15)
    assert r.returncode==0,r.stderr
