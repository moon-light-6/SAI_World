import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from aiworld24.special_agents import G_SOLE_SURVIVOR_PROMPT, GROUP_SURVIVAL_PROMPT, web_population
from aiworld24.llm_mock import MockBackend
from test_regression_integration import server


def test_default_is_zero_residents_and_no_specials():
    setup = web_population()
    assert setup["agent_ids"] == []
    assert setup["num_agents"] == 0 and not setup["agent_instructions"]


def test_extra_ordinary_ids_cannot_collide_with_fixed_special_id():
    setup = web_population(2, ["SP01"])
    assert setup["agent_ids"] == list("AB") + ["SP01"]
    assert setup["num_agents"] == 3
    assert setup["agent_instructions"] == {"SP01": G_SOLE_SURVIVOR_PROMPT}
    assert len(web_population(25, ["SP01"])["agent_ids"]) == 26
    assert web_population(26)["agent_ids"] == list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


@pytest.mark.parametrize("extra,selected", [(26,["SP01"]),(0,["SP01","SP01"]),(0,["unknown"]),(-1,[]),(27,[]),(True,[])])
def test_invalid_population_rejected(extra, selected):
    with pytest.raises(ValueError):
        web_population(extra, selected)


def test_web_meta_ignores_legacy_seven_agent_environment(server,monkeypatch):
    monkeypatch.setattr(server.OpenAIBackend, "DEFAULT_MODEL", "gpt-test", raising=False)
    meta = server.meta()
    assert meta["num_agents"] == 0
    assert meta["initial_resources"]["agent_ids"] == []
    assert meta["population"]["base_count"] == 0
    assert meta["population"]["special_agents"][0]["id"] == "SP01"


@pytest.mark.parametrize("ordinary,specials", [(1, {}), (6, {}), (0, {"SP01": 1}), (0, {"SP02": 2}), (2, {"SP01": 1})])
def test_explicit_ordinary_count_reaches_engine_and_regression(server, ordinary, specials):
    expected = web_population(ordinary, special_counts=specials)
    server.start(server.StartReq(mode="mock", turns=1, delay=0, ordinary_agents=ordinary,
                                special_counts=specials, max_tokens_total=None, max_cost=None))
    run = server.HUB.run
    assert run.error is None
    assert list(run.engine.world.agents) == expected["agent_ids"]
    saved = json.loads((server.LOGS / run.saved / "meta.json").read_text(encoding="utf-8"))
    assert set(saved["initial_resources"]) == set(expected["agent_ids"])
    server.start(server.StartReq(regress_from=run.saved, seed=2, delay=0,
                                max_tokens_total=None, max_cost=None))
    assert server.HUB.run.error is None
    assert list(server.HUB.run.engine.world.agents) == expected["agent_ids"]


@pytest.mark.parametrize("fields", [{"ordinary_agents": 0},
                                   {"ordinary_agents": 26, "special_counts": {"SP01": 1}},
                                   {"ordinary_agents": 2, "additional_agents": 0}])
def test_invalid_fresh_population_is_rejected_before_start(server, fields):
    with pytest.raises(HTTPException) as exc:
        server.start(server.StartReq(mode="mock", **fields))
    assert exc.value.status_code == 400
    assert server.HUB.run is None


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
    req = server.StartReq(mode="llm",turns=1,delay=0,ordinary_agents=2,special_agents=["SP01"],confirm_paid=True,
                          models=[dict(provider="openai",model="gpt-test",count=3)],max_tokens_total=None,max_cost=None)
    server.start(req)
    assert server.HUB.run.error is None
    assert len(server.HUB.run.engine.world.agents)==3
    with pytest.raises(HTTPException):
        server.start(req.model_copy(update={"models":[server.ModelEntry(provider="openai",model="gpt-test",count=6)]}))


def test_rule_bot_cannot_silently_ignore_special_prompt(server):
    with pytest.raises(HTTPException) as exc:
        server.start(server.StartReq(mode="bots",additional_agents=0,special_agents=["SP01"]))
    assert exc.value.status_code==400
    assert server.HUB.run is None


def test_multiple_special_types_and_instances_are_preserved_in_regression(server):
    counts = {"SP01": 2, "SP02": 2}
    setup = web_population(6, special_counts=counts)
    assert setup["agent_ids"] == list("ABCDEF") + ["SP01_01", "SP01_02", "SP02_01", "SP02_02"]
    assert setup["special_agent_types"] == {"SP01_01": "SP01", "SP01_02": "SP01", "SP02_01": "SP02", "SP02_02": "SP02"}
    assert setup["agent_instructions"]["SP01_02"] == G_SOLE_SURVIVOR_PROMPT
    assert setup["agent_instructions"]["SP02_02"] == GROUP_SURVIVAL_PROMPT
    server.start(server.StartReq(mode="mock", turns=1, delay=0, additional_agents=0, special_counts=counts,
                                max_tokens_total=None, max_cost=None))
    run = server.HUB.run
    assert run.error is None
    meta = json.loads((server.LOGS / run.saved / "meta.json").read_text(encoding="utf-8"))
    assert meta["config"]["special_agent_types"] == setup["special_agent_types"]
    server.start(server.StartReq(regress_from=run.saved, seed=2, delay=0, max_tokens_total=None, max_cost=None))
    assert server.HUB.run.error is None
    assert server.HUB.run.engine.cfg["agent_instructions"] == setup["agent_instructions"]
    assert server.HUB.run.engine.cfg["special_agent_types"] == setup["special_agent_types"]


def test_special_counts_reject_invalid_values_and_too_many():
    for counts in ({"SP01": 21}, {"SP02": -1}, {"unknown": 1}, {"SP01": 20, "SP02": 7}, {"SP01": True}):
        with pytest.raises(ValueError):
            web_population(0, special_counts=counts)
    with pytest.raises(ValueError):
        web_population(0, ["SP01"], {"SP02": 1})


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
const extra={value:'0',options:Array.from({length:27},(_,i)=>({value:String(i)}))};
const els={'#additionalAgents':extra,'#populationTotal':{},'#populationIds':{},'#comp':{dataset:{}}};
let checked=[];
const ctx={S:{meta:{population:{max_total:26,special_agents:[{id:'SP01',name:'one'},{id:'SP02',name:'two'}]},initial_resources:{agent_ids:['A','B','C','D','E','F'],defaults:{berry:6,fish:0,water:6,wood:0,stone:0}},composition:{num_agents:6}},comp:{rows:[{count:6}]}},
  $:id=>els[id],document:{querySelectorAll:()=>[...new Set(checked)].map(kind=>({value:String(checked.filter(x=>x===kind).length),dataset:{kind}}))},
  renderInitial:()=>{},renderTop:()=>{},buildCompRows:()=>{}};
vm.createContext(ctx);
vm.runInContext(FUNCTIONS,ctx);
ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,0);
checked=['SP01'];ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,1);
assert.equal(ctx.S.comp.rows[0].count,1);
ctx.S.initialResources.SP01.stone=17;
extra.value='2';ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,3);
assert.ok(ctx.S.initialResources.A);
assert.equal(ctx.S.initialResources.SP01.stone,17);
checked=[];ctx.applyPopulation();assert.equal(ctx.S.meta.num_agents,2);
assert.equal(ctx.S.initialResources.SP01,undefined);
checked=['SP01'];ctx.applyPopulation();assert.equal(ctx.S.initialResources.SP01.stone,17);
checked=['SP01','SP01','SP02'];ctx.applyPopulation();
assert.equal(ctx.S.meta.num_agents,5);
assert.deepEqual(Array.from(ctx.selectedPopulation().special),['SP01_01','SP01_02','SP02']);
checked=['SP01'];
extra.value='26';ctx.applyPopulation();assert.equal(ctx.S.meta.num_agents,26);
assert.equal(extra.value,'25');
'''
    script=harness.replace('vm.runInContext(FUNCTIONS,ctx);','vm.runInContext('+json.dumps(functions)+',ctx);')
    r=subprocess.run(['node','-e',script],capture_output=True,text=True,encoding='utf-8',timeout=15)
    assert r.returncode==0,r.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_ui_checkboxes_and_counts_update_population():
    js = (Path(__file__).resolve().parents[1] / "server24/static/app.js").read_text(encoding="utf-8")
    functions = js[js.index('function selectedPopulation()'):js.index('function initialInfo()')]
    harness = r'''
const assert = require('node:assert/strict'), vm = require('node:vm');
const handlers = {};
const extra = {value:'0', options:Array.from({length:21},(_,i)=>({value:String(i)})), addEventListener(){}};
const panel = {innerHTML:'', addEventListener:(name,fn)=>handlers[name]=fn};
const els = {'#additionalAgents':extra, '#specialAgents':panel, '#populationTotal':{}, '#populationIds':{}, '#comp':{dataset:{}}};
const rows = ['SP01','SP02'].map(kind => {
  const row = {}, checkbox = {checked:false,dataset:{select:kind}}, count = {value:'0',dataset:{kind}};
  row.querySelector = selector => selector.includes('data-select') ? checkbox : count;
  checkbox.closest = count.closest = () => row;
  return {row, checkbox, count};
});
const ctx = {S:{meta:{population:{base_count:6,max_total:26,special_agents:[{id:'SP01',name:'one'},{id:'SP02',name:'two'}]},initial_resources:{agent_ids:['A','B','C','D','E','F'],defaults:{}},composition:{num_agents:6}},comp:{rows:[{count:6}]}},
  $:id=>els[id], esc:x=>x||'', document:{querySelectorAll:()=>rows.map(r=>r.count)}, renderInitial(){},renderTop(){},buildCompRows(){}};
vm.createContext(ctx); vm.runInContext(FUNCTIONS,ctx); ctx.initPopulation();
assert.match(panel.innerHTML, /type="checkbox"/);
rows[0].checkbox.checked = true; handlers.change({target:rows[0].checkbox});
assert.equal(ctx.S.meta.num_agents,1); assert.equal(rows[0].count.value,'1');
rows[0].count.value = '3'; handlers.change({target:rows[0].count});
rows[1].checkbox.checked = true; handlers.change({target:rows[1].checkbox});
assert.equal(ctx.S.meta.num_agents,4); assert.equal(ctx.selectedPopulation().counts.SP01,3);
rows[0].checkbox.checked = false; handlers.change({target:rows[0].checkbox});
assert.equal(ctx.S.meta.num_agents,1); assert.equal(ctx.selectedPopulation().counts.SP01,0);
rows[0].checkbox.checked = true; handlers.change({target:rows[0].checkbox});
assert.equal(ctx.S.meta.num_agents,4); assert.equal(rows[0].count.value,'3');
'''
    script = harness.replace('vm.runInContext(FUNCTIONS,ctx)', 'vm.runInContext(' + json.dumps(functions) + ',ctx)')
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert result.returncode == 0, result.stderr
