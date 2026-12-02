"""토큰·비용 상한 기본값을 .env(MAX_TOKENS_TOTAL, MAX_COST_USD)에서 읽는다."""
import argparse
import importlib.util
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

import server24.app as srv
from aiworld24 import limits


# ---------------------------------------------------------------- 파서
def test_unset_means_none():
    assert limits.env_tokens({}) == (None, None) and limits.env_cost({}) == (None, None)
    assert limits.env_tokens({"MAX_TOKENS_TOTAL": "  "}) == (None, None)
    assert limits.server_tokens({}) == 600_000 and limits.server_cost({}) is None and limits.warnings({}) == []


def test_values_and_case_insensitive_names_and_separators():
    assert limits.env_tokens({"MAX_TOKENS_TOTAL": "2000000"}) == (2_000_000, None)
    assert limits.env_tokens({"max_tokens_total": "1,500,000"})[0] == 1_500_000
    assert limits.env_tokens({"MAX_TOKENS_TOTAL": "1_000_000"})[0] == 1_000_000
    assert limits.env_cost({"MAX_COST_USD": "2.5"}) == (2.5, None)


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "1.5", "1e6x"])
def test_bad_token_value_is_ignored_with_a_warning(raw):
    v, w = limits.env_tokens({"MAX_TOKENS_TOTAL": raw})
    assert v is None and "MAX_TOKENS_TOTAL" in w
    assert limits.server_tokens({"MAX_TOKENS_TOTAL": raw}) == 600_000


@pytest.mark.parametrize("raw", ["abc", "0", "-1"])
def test_bad_cost_value_is_ignored_with_a_warning(raw):
    v, w = limits.env_cost({"MAX_COST_USD": raw})
    assert v is None and "MAX_COST_USD" in w and limits.server_cost({"MAX_COST_USD": raw}) is None


def test_server_clamps_out_of_range_tokens_but_the_cli_does_not():
    assert limits.server_tokens({"MAX_TOKENS_TOTAL": "5000"}) == 10_000
    assert limits.server_tokens({"MAX_TOKENS_TOTAL": "99000000"}) == 3_000_000
    v, w = limits.env_tokens({"MAX_TOKENS_TOTAL": "99000000"}, (10_000, 3_000_000))
    assert v == 3_000_000 and "맞췄" in w
    assert limits.env_tokens({"MAX_TOKENS_TOTAL": "99000000"}) == (99_000_000, None)      # CLI 는 상한 제한 없음
    assert limits.env_cost({"MAX_COST_USD": "500"})[0] == 100.0


def test_warnings_lists_every_problem():
    assert len(limits.warnings({"MAX_TOKENS_TOTAL": "x", "MAX_COST_USD": "y"})) == 2


# ---------------------------------------------------------------- 서버
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "LOGS", tmp_path / "logs")
    srv.HUB.run, srv.HUB.seq = None, 0
    for k in ("MAX_TOKENS_TOTAL", "MAX_COST_USD", "max_tokens_total", "max_cost_usd"):
        monkeypatch.delenv(k, raising=False)
    c = TestClient(srv.app)
    yield c
    r = srv.HUB.run
    if r and r.running:
        r.stop.set()
        r.thread.join(timeout=30)
    srv.HUB.run = None


def wait(c, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get("/api/v1/status").json()
        if not s["running"] and s["run_id"]:
            return s
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_meta_defaults_follow_env(client, monkeypatch):
    d = client.get("/api/v1/meta").json()
    assert d["defaults"]["max_tokens_total"] == 600_000 and d["defaults"]["max_cost"] is None
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "1234567")
    monkeypatch.setenv("MAX_COST_USD", "1.25")
    d = client.get("/api/v1/meta").json()
    assert d["defaults"]["max_tokens_total"] == 1_234_567 and d["defaults"]["max_cost"] == 1.25
    assert d["limits"]["env_warnings"] == [] and d["limits"]["max_tokens_total"] == 3_000_000


def test_meta_reports_env_warnings_and_still_works(client, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "oops")
    monkeypatch.setenv("MAX_COST_USD", "-2")
    d = client.get("/api/v1/meta").json()
    assert d["defaults"]["max_tokens_total"] == 600_000 and len(d["limits"]["env_warnings"]) == 2


def test_run_without_explicit_limit_uses_env_values(client, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "50000")
    r = client.post("/api/v1/runs", json={"mode": "mock", "turns": 40, "seed": 1, "delay": 0})
    assert r.status_code == 201
    s = wait(client)
    assert s["llm"]["limit"] == 50_000 and s["end_reason"] == "budget_exceeded" and s["turn"] < 40


def test_explicit_request_value_beats_env(client, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "50000")
    r = client.post("/api/v1/runs", json={"mode": "mock", "turns": 3, "seed": 1, "delay": 0, "max_tokens_total": 900_000})
    assert r.status_code == 201
    s = wait(client)
    assert s["llm"]["limit"] == 900_000 and s["end_reason"] == "max_turns"


def test_env_cost_limit_applies_when_request_gives_none(client, monkeypatch):
    monkeypatch.setenv("MAX_COST_USD", "0.0001")
    r = client.post("/api/v1/runs", json={"mode": "mock", "turns": 5, "seed": 1, "delay": 0})
    assert r.status_code == 201
    assert wait(client)["llm"]["max_cost"] == 0.0001


def test_out_of_range_env_value_is_clamped_not_rejected(client, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "999999999")
    r = client.post("/api/v1/runs", json={"mode": "mock", "turns": 2, "seed": 1, "delay": 0})
    assert r.status_code == 201 and wait(client)["llm"]["limit"] == 3_000_000


# ---------------------------------------------------------------- CLI / 문서 / 프론트
def load_cli():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("run_llm_cli2", os.path.join(root, "scripts", "run_llm.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cli_args(tmp_path, **kw):
    base = dict(turns=2, seed=1, provider="openai", model=None, effort=None, mock=True, mock_error_rate=0.0, max_cost=None,
                max_tokens_total=None, price_in=None, price_out=None, out=str(tmp_path / "o"), quiet=True,
                facility_rule="v1", counts=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_cli_defaults_then_env_then_explicit(tmp_path, monkeypatch):
    cli = load_cli()
    for k in ("MAX_TOKENS_TOTAL", "MAX_COST_USD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(cli, "load_env", lambda p: None)            # 실제 .env 가 섞이지 않게
    a = cli_args(tmp_path)
    cli.run(a)
    assert a.max_tokens_total == 2_500_000 and a.max_cost is None
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "777000")
    monkeypatch.setenv("MAX_COST_USD", "0.5")
    a = cli_args(tmp_path, out=str(tmp_path / "o2"))
    cli.run(a)
    assert a.max_tokens_total == 777_000 and a.max_cost == 0.5
    a = cli_args(tmp_path, out=str(tmp_path / "o3"), max_tokens_total=123_456, max_cost=9.0)
    cli.run(a)
    assert a.max_tokens_total == 123_456 and a.max_cost == 9.0


def test_cli_env_token_limit_really_stops_the_run(tmp_path, monkeypatch):
    cli = load_cli()
    monkeypatch.setattr(cli, "load_env", lambda p: None)
    monkeypatch.setenv("MAX_TOKENS_TOTAL", "30000")
    monkeypatch.delenv("MAX_COST_USD", raising=False)
    res = cli.run(cli_args(tmp_path, turns=40))
    assert res["end_reason"] == "budget_exceeded"


def test_env_example_documents_the_limits_and_frontend_warns():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    txt = open(os.path.join(root, ".env.example"), encoding="utf-8").read()
    assert "MAX_TOKENS_TOTAL=" in txt and "MAX_COST_USD=" in txt
    js = open(os.path.join(root, "server24", "static", "app.js"), encoding="utf-8").read()
    assert "env_warnings" in js and "d.max_tokens_total" in js
