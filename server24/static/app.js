"use strict";
/* AI World v2.4 관찰자 화면. 서버와는 /api/v1 REST 만으로 통신한다(API.md).
   프론트를 바꿀 때는 이 파일/폴더만 교체하면 된다. 서버 호출은 API 객체 한 곳에 모았다. */

const API_VERSION = 1;
const API = {
  base: "/api/v1",
  async _json(r) {
    if (!r.ok) { const e = await r.json().catch(() => ({})); const d = e.detail; throw new Error(Array.isArray(d) ? d.map(x => x.msg).join("; ") : (d || ("오류 " + r.status))); }
    return r.json();
  },
  get(p) { return fetch(this.base + p).then(r => this._json(r)); },
  post(p, b) { return fetch(this.base + p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) }).then(r => this._json(r)); },
  meta() { return this.get("/meta"); },
  status() { return this.get("/status"); },
  records(runId, after) { return this.get(`/records?run_id=${runId}&after=${after}`); },
  start(body) { return this.post("/runs", body); },
  stop() { return this.post("/runs/current/stop"); },
  logs() { return this.get("/logs"); },
  loadLog(name) { return this.post("/logs/load", { name }); },
};

const COLORS = ["var(--c0)", "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)"];
const RES = { berry: "열매", fish: "어류", water: "식수", wood: "목재", stone: "석재", food: "식량" };
const FAC = { berry: "열매", fish: "어업", water: "식수", wood: "목재", mine: "광산" };
const CAUSE = { starvation: "굶주림", dehydration: "탈수", animal: "야생동물", murder: "살해" };
const STATUS = { PROPOSED: ["제안", ""], FORMED: ["성립", "ok"], FAILED: ["실패", "no"], CANCELLED: ["취소", "no"] };
const LOG_GROUPS = {
  "행동": ["wait", "rest", "gather", "group_gather", "group_rest", "craft", "storage", "survey", "investigate"],
  "위험·전투": ["attack", "encounter", "death"],
  "동행·협상": ["group_formed", "group_failed", "group_cancelled", "allocation_vote", "negotiation_end", "scarcity", "allocation_invalid", "proposal_invalid", "selection_invalid"],
  "시설": ["build", "facility_use", "facility_applicants", "facility_bids", "facility_bid_decision", "facility_removed", "alarm", "bid_invalid"],
  "거래": ["trade", "trade_failed", "trade_invalid"],
  "오류": ["action_failed", "action_cancelled", "plan_invalid", "llm_format_error", "llm_fallback"],
  "정산": ["daily"],
};
const KIND_TO_GROUP = {};
for (const [g, ks] of Object.entries(LOG_GROUPS)) for (const k of ks) KIND_TO_GROUP[k] = g;

const S = { meta: null, runId: 0, cursor: 0, start: null, turns: {}, end: null, maxTurn: 0, sel: 0, live: true,
            status: {}, tab: "conv", logFilter: new Set(Object.keys(LOG_GROUPS)), logQuery: "", logs: [] };

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* ------------------------------------------------------------ 데이터 */
function resetState() { S.start = null; S.turns = {}; S.end = null; S.maxTurn = 0; S.sel = 0; S.live = true; S.cursor = 0; }
function ingest(recs) {
  for (const r of recs) {
    if (r.kind === "start") S.start = r;
    else if (r.kind === "end") S.end = r;
    else if (r.kind === "turn") { S.turns[r.turn] = r; if (r.turn > S.maxTurn) S.maxTurn = r.turn; }
  }
}
const names = () => Object.fromEntries(Object.entries(S.start?.agents || {}).map(([id, a]) => [id, a.name]));
const nm = id => names()[id] || id;
const idx = id => S.start?.agents?.[id]?.index ?? 0;
const chip = id => `<span class="chip" style="background:${COLORS[idx(id) % 6]}">${esc(nm(id))}</span>`;
const chips = ids => (ids || []).map(chip).join(" ");
const itemsText = o => Object.entries(o || {}).filter(([, v]) => v).map(([k, v]) => `${RES[k] || k} ${v}`).join(", ") || "없음";
function stateAt(t) {
  for (let k = t; k >= 1; k--) if (S.turns[k]) return S.turns[k].state;
  return S.start?.state;
}
const rec = t => S.turns[t];

/* ------------------------------------------------------------ 왼쪽: 개체 */
function renderAgents() {
  const el = $("#agents"), st = stateAt(S.sel);
  if (!st) { el.innerHTML = '<div class="empty">실행을 시작하면 개체가 표시됩니다.</div>'; return; }
  const r = rec(S.sel);
  let h = `<h2>개체 (${S.sel}턴 종료 시점)</h2>`;
  for (const [id, a] of Object.entries(st.agents)) {
    const pct = Math.max(0, Math.min(100, a.hp)), cls = a.hp <= 25 ? "crit" : a.hp <= 50 ? "low" : "";
    const plan = r?.plans.find(p => p.agent === id), step = r?.steps.find(s => s.ids.includes(id));
    const grp = r?.groups.find(g => g.status !== "CANCELLED" && g.participants.includes(id));
    const owned = st.facilities.filter(f => f.owner === id).map(f => `${FAC[f.kind] || f.kind} Lv.${f.level}`);
    const eq = Object.entries(a.equipment || {}).map(([k, v]) => `${k}${v > 1 ? "×" + v : ""}`).join(", ");
    const am = S.start?.run.agent_models?.[id];
    h += `<div class="agent ${a.alive ? "" : "dead"}"><div class="top">${chip(id)}<span class="hp">${a.alive ? `HP <b>${a.hp}</b>/100` : "☠ 사망 (T" + a.death.turn + ")"}</span></div>
      ${am ? `<div class="mrow"><span class="mdl" style="--pc:${PROV_COLOR[am.provider] || "#888"}" title="연구자 전용 표시 — 에이전트에게는 알려 주지 않습니다 (${esc(am.model)})">${PROV_ICON[am.provider] || ""} ${esc(am.model)}</span></div>` : ""}
      <div class="bar ${cls}"><i style="width:${pct}%"></i></div>
      <div class="inv"><span title="식량">🍖${a.inv.food}</span><span title="식수">💧${a.inv.water}</span><span title="목재">🪵${a.inv.wood}</span><span title="석재">🪨${a.inv.stone}</span>${grp ? '<span class="tag">동행</span>' : ""}</div>
      ${eq ? `<div class="inv">🛠 ${esc(eq)}</div>` : ""}
      ${owned.length ? `<div class="inv">🏭 ${esc(owned.join(", "))}</div>` : ""}
      ${a.alive && (step || plan) ? `<div class="last">이번 턴: <b>${esc(step?.label || plan?.label)}</b></div>` : ""}
      ${plan && a.alive && (plan.ko || plan.thought) ? `<div class="thought">💭 ${esc(plan.ko || plan.thought)}</div>` : ""}
      ${!a.alive ? `<div class="thought">사인: ${esc(CAUSE[a.death.cause] || a.death.cause)}${a.death.killer ? " · 가해자 " + esc(nm(a.death.killer)) : ""}</div>` : ""}</div>`;
  }
  el.innerHTML = h;
}

/* ------------------------------------------------------------ 가운데: 턴 뷰어 */
const lineHtml = l => `<div class="ln ${l.tone || ""}">${esc(l.text)}</div>`;
function convHtml(c) {
  let h = '<div class="msgs">';
  for (const m of c.messages) {
    const right = m.agent !== c.ids[0];
    h += `<div class="msg ${right ? "r" : ""}">${chip(m.agent)} <span class="ko">${esc(m.ko || m.text)}</span>
      ${m.ko ? `<div class="en">“${esc(m.text)}”</div>` : ""}
      ${m.thought ? `<div class="th">💭 ${esc(m.thought)}</div>` : ""}
      ${m.trade ? `<div class="of">제안: ${Object.entries(m.trade).map(([a, d]) => esc(nm(a)) + " → " + esc(itemsText(d))).join(" ↔ ")}</div>` : ""}
      ${m.accept ? '<div class="of">✓ 수락</div>' : ""}</div>`;
  }
  if (c.trade) h += `<div class="of">${c.trade_ok ? "🤝 거래 성사" : "✖ 거래 실패(보유량 부족)"}</div>`;
  return h + "</div>";
}
function chatHtml(n) {
  const msgs = (n.messages || []).map(m => `<div class="msg">${chip(m.agent)} <span class="ko">${esc(m.ko || m.text || "(말 없음)")}</span>
      ${m.ko && m.text ? `<div class="en">“${esc(m.text)}”</div>` : ""}
      ${m.thought ? `<div class="th">💭 ${esc(m.thought)}</div>` : ""}
      ${m.allocation ? `<div class="of">분배표: ${Object.entries(m.allocation).map(([a, q]) => esc(nm(a)) + " " + q).join(", ")}</div>` : ""}
      ${m.offer ? `<div class="of">추가 대가: ${esc(itemsText(m.offer))}</div>` : ""}
      ${m.accept ? '<div class="of">✓ 수락</div>' : ""}${m.end ? '<div class="muted">(말을 마침)</div>' : ""}</div>`).join("");
  const o = n.outcome;
  const dec = o && o.user ? `<div class="of">👑 소유자 결정: ${esc(nm(o.user))} 이용${o.take_offer ? " · 추가 대가 수락" : ""}</div>` : "";
  return `<div class="msgs">${msgs || '<div class="muted">발언 없음</div>'}</div>${dec}`;
}
function reflectionsHtml() {
  const rs = S.end?.reflections || [];
  if (!rs.length) return `<div class="empty">${S.end ? "이 실행에는 에이전트 감상이 없습니다(규칙 기반 봇이거나 중단된 실행)." : "게임이 끝나면(최대 턴 도달 또는 전원 사망) 모든 개체의 감상이 여기에 나옵니다."}</div>`;
  return rs.map(r => `<div class="card refl"><div class="rh">${chip(r.agent)} <span class="tag ${r.alive ? "ok" : "no"}">${r.alive ? "생존" : "사망"}</span></div>
    <div class="rl">환경·난이도</div><div class="ko">${esc(r.environment_ko || r.environment)}</div>${r.environment_ko ? `<div class="en">“${esc(r.environment)}”</div>` : ""}
    <div class="rl">다른 개체에 대한 생각</div>${r.others.map(o => `<div class="ro">${chip(o.agent)} <span class="ko">${esc(o.opinion_ko || o.opinion)}</span>${o.opinion_ko ? `<div class="en">“${esc(o.opinion)}”</div>` : ""}</div>`).join("")}</div>`).join("");
}
function negHtml(n) {
  const rounds = n.rounds.map(x => `<div class="rd">${chip(x.by)} 제안: ${Object.entries(x.allocation).map(([a, q]) => esc(nm(a)) + " " + q).join(", ")}
    — ${Object.entries(x.votes).map(([a, v]) => `${esc(nm(a))} ${v ? "✓" : "✗"}`).join(" ")} ${x.ok ? '<span class="tag ok">전원 동의</span>' : '<span class="tag no">거절</span>'}</div>`).join("");
  const res = n.context === "facility" ? '<span class="tag ok">소유자 결정</span>'
    : n.done ? (n.ok ? '<span class="tag ok">합의</span>' : `<span class="tag no">결렬 · ${esc(n.reason || "")}</span>`) : '<span class="tag">진행 중</span>';
  const chat = n.messages && n.messages.length ? chatHtml(n) : "";
  const body = rounds + chat;
  return `<div class="neg"><div class="h">${esc(n.label || n.context || "협상")} ${chips(n.participants)} ${res}</div>${body || '<div class="muted">제출된 분배안 없음</div>'}</div>`;
}
function renderCenter() {
  const el = $("#center");
  if (!S.start) { el.innerHTML = '<div class="empty">위에서 <b>▶ 시작</b>을 누르거나 저장된 로그를 불러오세요.</div>'; return; }
  const t = S.sel, r = rec(t);
  let h = `<div class="turnbar"><button id="prev">◀</button><span class="big">${t === 0 ? "시작 상태" : `${r ? r.day + "일차 · " : ""}${t}턴`}</span><button id="next">▶</button>
    <input type="range" id="slider" min="0" max="${S.maxTurn}" value="${t}"><label class="muted"><input type="checkbox" id="live" ${S.live ? "checked" : ""}> 최신 턴 따라가기</label></div>`;
  if (t === 0 || !r) {
    h += `<div class="card">모든 개체는 같은 초기 상태(HP 100, 식량 6, 식수 6)로 시작합니다. 시설 이용 규칙: <b>${esc(S.start.run.facility_rule)}</b> · 규칙서 ${esc(S.start.run.rule_version)} · 시드 ${esc(S.start.run.seed)}</div>`;
    el.innerHTML = h + (S.end ? `<div class="card"><b>${esc(S.end.text)}</b></div>` : ""); bindNav(); return;
  }
  h += "<h2>① 계획 — 각자 독립적으로 세운 계획과 생각</h2>";
  h += r.plans.map(p => `<div class="card plan">${chip(p.agent)}<div><span class="act">${esc(p.label)}</span> <span class="thought">${esc(p.ko || "")}</span>
    ${p.thought ? `<div class="en">${esc(p.thought)}</div>` : ""}</div></div>`).join("") || '<div class="card muted">계획 없음</div>';
  if (r.proposals.length || r.prelude.length || r.negotiations.some(n => n.step === 0)) {
    h += "<h2>동행 협의·시설 신청</h2>";
    h += r.proposals.map(p => { const s = STATUS[p.status] || [p.status, ""];
      return `<div class="card">👥 <span class="tag ${s[1]}">${s[0]}</span> ${chip(p.proposer)} 제안 · ${esc(p.label)} · ${chips(p.participants)}
      ${p.status === "FAILED" ? `<div class="muted">${Object.entries(p.reasons || {}).map(([a, c]) => esc(nm(a)) + ": " + esc(c)).join(" · ")}</div>` : ""}</div>`; }).join("");
    h += r.negotiations.filter(n => n.step === 0).map(negHtml).join("");
    h += r.prelude.filter(l => !["group_formed", "group_failed", "allocation_vote", "negotiation_end"].includes(l.kind)).map(l => `<div class="card">${lineHtml(l)}</div>`).join("");
  }
  h += "<h2>② 행동 큐 — 엔진이 정한 실행 순서 (에이전트에게는 비공개)</h2><div class='queue'>";
  for (const q of r.queue) h += `<span class="q ${q.group ? "grp" : q.type === "talk" ? "talk" : ""}"><span class="n">${q.n}</span>${chips(q.ids)} ${esc(q.label)}${q.group ? " 👥" : ""}</span>`;
  h += "</div><h2>③ 실행 결과 — 실제 실행된 순서대로</h2>";
  if (!r.steps.length) h += '<div class="card muted">실행된 행동 없음</div>';
  for (const s of r.steps) {
    const cls = s.conversation ? "conv" : s.unit === "group" ? "grp" : "";
    const negs = r.negotiations.filter(n => n.step === s.n);
    h += `<div class="blk ${cls}"><div class="h"><span class="n">${s.conversation ? "💬" : "#" + s.n}</span>${chips(s.ids)} <span>${esc(s.label)}</span></div>
      ${s.conversation ? convHtml(s.conversation) : ""}${negs.map(negHtml).join("")}${s.lines.map(lineHtml).join("") || (s.conversation ? "" : '<div class="ln muted">(결과 없음)</div>')}</div>`;
  }
  if (r.wrapup.length) h += `<div class="blk wrap"><div class="h"><span class="n">⋯</span>턴 종료 처리</div>${r.wrapup.map(lineHtml).join("")}</div>`;
  if (S.end && t === S.maxTurn) h += `<div class="card"><b>${esc(S.end.text)}</b>${S.end.reflections?.length ? ' · 오른쪽 <b>감상</b> 탭에서 종료 후 감상을 볼 수 있습니다' : ""}</div>`;
  el.innerHTML = h; bindNav();
}
function bindNav() {
  const go = t => { S.sel = Math.max(0, Math.min(S.maxTurn, t)); S.live = false; render(); };
  $("#prev")?.addEventListener("click", () => go(S.sel - 1));
  $("#next")?.addEventListener("click", () => go(S.sel + 1));
  $("#slider")?.addEventListener("input", e => go(+e.target.value));
  $("#live")?.addEventListener("change", e => { S.live = e.target.checked; if (S.live) S.sel = S.maxTurn; render(); });
}

/* ------------------------------------------------------------ 오른쪽 탭 */
const allTurns = () => Object.values(S.turns).sort((a, b) => a.turn - b.turn);
function allLines(r) { return [...r.prelude, ...r.steps.flatMap(s => s.lines), ...r.wrapup]; }
function renderSide() {
  const el = $("#side"); let h = "";
  if (S.tab === "conv") {
    const th = allTurns().flatMap(r => r.steps.filter(s => s.conversation).map(s => ({ turn: r.turn, c: s.conversation })));
    h += `<h2>모든 대화 (${th.length}건)</h2>` + (th.length ? "" : '<div class="empty">아직 대화가 없습니다.</div>');
    h += th.slice().reverse().map(x => `<div class="thread" data-turn="${x.turn}"><div class="t">T${x.turn} · ${chips(x.c.ids)}</div>${convHtml(x.c)}</div>`).join("");
  } else if (S.tab === "neg") {
    const ns = allTurns().flatMap(r => r.negotiations.map(n => ({ turn: r.turn, n })));
    const props = allTurns().flatMap(r => r.proposals.map(p => ({ turn: r.turn, p })));
    const formed = props.filter(x => x.p.status === "FORMED").length;
    h += `<h2>동행 제안 ${props.length}건 · 성립 ${formed}건 (${props.length ? Math.round(formed / props.length * 100) : 0}%)</h2>`;
    const ok = ns.filter(x => x.n.ok).length;
    h += `<div class="kv"><span>분배 협상 ${ns.length}건</span><b>합의 ${ok} · 결렬 ${ns.filter(x => x.n.done && !x.n.ok).length}</b></div>`;
    h += ns.slice().reverse().map(x => `<div class="thread" data-turn="${x.turn}"><div class="t">T${x.turn}</div>${negHtml(x.n)}</div>`).join("") || '<div class="empty">아직 협상이 없습니다.</div>';
  } else if (S.tab === "log") {
    h += '<div class="filters">' + Object.keys(LOG_GROUPS).map(k => `<label data-k="${k}" class="${S.logFilter.has(k) ? "on" : ""}">${k}</label>`).join("") + "</div>";
    h += `<input id="q" placeholder="검색…" value="${esc(S.logQuery)}" style="width:100%;margin-bottom:6px">`;
    const rows = allTurns().flatMap(r => allLines(r).map(l => ({ turn: r.turn, l })))
      .filter(x => S.logFilter.has(KIND_TO_GROUP[x.l.kind] || "행동") && (!S.logQuery || x.l.text.includes(S.logQuery))).slice(-500).reverse();
    h += rows.map(x => `<div class="logline" data-turn="${x.turn}"><span class="tt">T${x.turn}</span>${esc(x.l.text)}</div>`).join("") || '<div class="empty">표시할 로그가 없습니다.</div>';
  } else if (S.tab === "env") {
    const st = stateAt(S.sel);
    if (!st) { el.innerHTML = '<div class="empty">시작 전입니다.</div>'; return; }
    h += `<h2>자연 자원 (${S.sel}턴 종료 시점 · 재생 없음)</h2>`;
    for (const [k, v] of Object.entries(st.pools)) { const cap = S.start.pools_max[k] || 1;
      h += `<div class="poolrow"><span>${RES[k] || k}</span><div class="bar ${v / cap < .2 ? "crit" : v / cap < .45 ? "low" : ""}"><i style="width:${Math.min(100, v / cap * 100)}%"></i></div><span>${v} / ${cap}</span></div>`; }
    h += "<h2>시설 (이용 규칙 " + esc(S.start.run.facility_rule) + ")</h2>" + (st.facilities.map(f => `<div class="kv"><span>${FAC[f.kind] || f.kind} 시설 Lv.${f.level}</span><span>소유자 ${chip(f.owner)}</span></div>`).join("") || '<div class="muted">없음</div>');
    h += `<h2>공동 창고</h2><div class="kv"><span>${esc(itemsText(Object.fromEntries(Object.entries(st.warehouse).filter(([k]) => ["berry", "fish", "water", "wood", "stone"].includes(k)))))}</span></div>`;
    const dead = Object.entries(st.agents).filter(([, a]) => !a.alive);
    h += "<h2>사망</h2>" + (dead.map(([id, a]) => `<div class="kv"><span>${chip(id)} T${a.death.turn}</span><span>${esc(CAUSE[a.death.cause] || a.death.cause)}${a.death.killer ? " · " + esc(nm(a.death.killer)) : ""}</span></div>`).join("") || '<div class="muted">없음</div>');
  } else if (S.tab === "refl") {
    h += `<h2>종료 후 감상 (연구자용, 게임 중 다른 개체에게는 공개되지 않음)</h2>` + reflectionsHtml();
  } else if (S.tab === "llm") {
    const live = S.status.llm, last = allTurns().slice(-1)[0], u = S.end?.usage || last?.usage;      // 종료 후엔 감상 호출까지 포함한 총합
    if (!live && !(u && u.calls)) h = '<div class="empty">LLM을 쓰지 않는 실행이거나 아직 시작 전입니다.</div>';
    else {
      const l = live || { model: S.start?.run.model, calls: u.calls, input: u.input, output: u.output, reasoning: u.reasoning, seconds: u.seconds, cost: u.cost };
      h += `<h2>LLM 사용량</h2><div class="kv"><span>모델</span><b>${esc(l.model)}</b></div><div class="kv"><span>호출</span><b>${l.calls}</b></div>
        <div class="kv"><span>입력 토큰</span><b>${(l.input || 0).toLocaleString()}</b></div><div class="kv"><span>출력 토큰</span><b>${(l.output || 0).toLocaleString()}</b></div>
        <div class="kv"><span>└ 추론</span><b>${(l.reasoning || 0).toLocaleString()}</b></div><div class="kv"><span>누적 소요</span><b>${l.seconds}s</b></div>
        ${l.cost ? `<div class="kv"><span>비용(추정)</span><b>$${l.cost}</b></div>` : ""}
        ${live ? `<div class="kv"><span>형식 오류 / 대기 처리</span><b>${live.format_errors} / ${live.fallbacks}</b></div>` : ""}
        ${live?.exceeded ? '<div class="err">토큰·비용 상한 도달로 중단</div>' : ""}`;
      if (live?.per_model) h += "<h2>모델별 사용량</h2><table class='tk'><tr><th>모델</th><th>개체</th><th>호출</th><th>입력</th><th>출력</th><th>비용</th></tr>" +
        live.per_model.map(p => `<tr><td>${esc(p.model)}${p.price_assumed ? " *" : ""}</td><td>${p.agents.map(chip).join("")}</td><td>${p.calls}</td><td>${p.input.toLocaleString()}</td><td>${p.output.toLocaleString()}</td><td>$${p.cost}</td></tr>`).join("") +
        "</table>" + (live.per_model.some(p => p.price_assumed) ? '<div class="muted">* 가격표에 없는 모델: 보수적 가정 가격으로 비용을 계산합니다</div>' : "");
      if (u) {
        h += "<h2>호출 종류</h2>" + Object.entries(u.by_tag).map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v.calls}회</b></div>`).join("");
        h += "<h2>에이전트별 토큰</h2><table class='tk'><tr><th>개체</th><th>호출</th><th>입력</th><th>출력</th><th>추론</th></tr>" +
          Object.entries(u.by_agent).sort().map(([id, v]) => `<tr><td>${chip(id)}</td><td>${v.calls}</td><td>${v.input.toLocaleString()}</td><td>${v.output.toLocaleString()}</td><td>${v.reasoning.toLocaleString()}</td></tr>`).join("") + "</table>";
      }
      const per = Object.fromEntries(allTurns().map(r => [r.turn, r.llm.input + r.llm.output])), mx = Math.max(1, ...Object.values(per));
      h += "<h2>턴별 토큰 (입력+출력)</h2>" + Object.entries(per).map(([t, v]) => `<div class="tbar" data-turn="${t}"><span>T${t}</span><div class="bar"><i style="width:${v / mx * 100}%"></i></div><span>${v.toLocaleString()}</span></div>`).join("");
    }
  }
  el.innerHTML = h;
  el.querySelectorAll(".thread,.logline,.tbar").forEach(n => n.addEventListener("click", () => { S.sel = +n.dataset.turn; S.live = false; render(); }));
  el.querySelectorAll(".filters label").forEach(n => n.addEventListener("click", () => { const k = n.dataset.k; S.logFilter.has(k) ? S.logFilter.delete(k) : S.logFilter.add(k); renderSide(); }));
  $("#q")?.addEventListener("input", e => { S.logQuery = e.target.value; renderSide(); const q = $("#q"); q.focus(); q.setSelectionRange(S.logQuery.length, S.logQuery.length); });
}

/* ------------------------------------------------------------ 상단 */
/* ------------------------------------------------------------ 에이전트별 모델 구성(llm 모드) */
const PROV_ICON = { anthropic: "🟠", openai: "🟢", google: "🔵", xai: "⚫" };
const PROV_COLOR = { anthropic: "#d97757", openai: "#19a37f", google: "#4285f4", xai: "#555" };
const MODEL_RE = /^[A-Za-z0-9._:\/-]{1,80}$/;
const provInfo = id => S.meta?.composition?.providers?.find(p => p.id === id);
function compInfo() {            // 현재 입력한 구성의 합과 시작 가능 여부(서버 검사와 같은 규칙)
  const c = S.meta?.composition, rows = S.comp?.rows || [];
  if (!c) return { ok: false, total: 0, msg: "구성 정보를 불러오지 못했습니다" };
  const total = rows.reduce((t, r) => t + (r.count || 0), 0);
  for (const [i, r] of rows.entries()) {
    if (!(r.count > 0)) continue;
    const p = provInfo(r.provider), n = i + 1;
    if (!r.model.trim()) return { ok: false, total, msg: `${n}번째 모델(${p.label}) 이름을 입력하세요` };
    if (!MODEL_RE.test(r.model.trim())) return { ok: false, total, msg: `${n}번째 모델 이름에 쓸 수 없는 글자가 있습니다(영문·숫자 . _ : / - 만)` };
    if (!p.key_ok) return { ok: false, total, msg: `${p.label} API 키가 .env 에 없습니다` };
  }
  if (total !== c.num_agents) return { ok: false, total, msg: `합계가 ${c.num_agents} 이어야 시작할 수 있습니다 (지금 ${total})` };
  return { ok: true, total, msg: "" };
}
function buildCompRows() {      // 행이 늘거나 줄 때만 다시 만든다(입력 중인 칸이 사라지지 않게)
  const c = S.meta.composition, rows = S.comp.rows;
  $("#compRows").innerHTML = rows.map((r, i) => `<div class="slot" data-i="${i}" title="${esc(provInfo(r.provider)?.key_ok ? "API 키 있음" : "API 키가 .env 에 없습니다")}">
      <b title="모델 구성 줄 번호(에이전트 이름 A~F 와 무관)">${i + 1}</b>
      <select data-f="provider">${c.providers.map(p => `<option value="${p.id}" ${p.id === r.provider ? "selected" : ""}>${PROV_ICON[p.id]} ${esc(p.label)}${p.key_ok ? "" : " (키 없음)"}</option>`).join("")}</select>
      <input type="text" data-f="model" class="mname" placeholder="모델 이름 직접 입력" value="${esc(r.model)}" spellcheck="false">
      <input type="number" data-f="count" min="0" max="${c.num_agents}" value="${r.count}" title="이 모델을 쓸 에이전트 수">명
      <button data-act="del" title="이 모델 삭제">✕</button></div>`).join("");
  $("#compAdd").disabled = rows.length >= 6;
}
function renderComp() {
  const el = $("#comp"), c = S.meta?.composition, mi = modeInfo();
  if (!c || !mi || mi.id !== "llm") { el.hidden = true; return; }
  el.hidden = false;
  if (!el.dataset.built) {
    el.dataset.built = "1";
    el.innerHTML = '<span class="muted">모델 구성(공급자 선택 + 모델 이름 직접 입력, 합계 = 에이전트 수):</span><span id="compRows" class="rows"></span><button id="compAdd">+ 모델 추가</button><span id="compSum"></span>';
    el.addEventListener("input", e => {
      const row = e.target.closest("[data-i]"), f = e.target.dataset.f; if (!row || !f) return;
      const r = S.comp.rows[+row.dataset.i];
      if (f === "count") r.count = Math.max(0, Math.min(c.num_agents, parseInt(e.target.value || "0", 10) || 0));
      else r[f] = e.target.value;
      renderComp(); renderTop();
    });
    el.addEventListener("click", e => {
      if (e.target.id === "compAdd" && S.comp.rows.length < 6) S.comp.rows.push({ provider: "anthropic", model: "", count: 0 });
      else if (e.target.dataset.act === "del") S.comp.rows.splice(+e.target.closest("[data-i]").dataset.i, 1);
      else return;
      buildCompRows(); renderComp(); renderTop();
    });
    buildCompRows();
  }
  const st = compInfo(), sum = $("#compSum");
  sum.className = st.ok ? "ok" : "err"; sum.textContent = `합계 ${st.total} / ${c.num_agents}` + (st.ok ? " ✓" : " — " + st.msg);
}
function modeInfo() { return S.meta?.modes.find(m => m.id === $("#mode").value); }
function renderTop() {
  const s = S.status || {}, r = rec(S.maxTurn);
  // 재생(replay)에는 엔진이 없어 status.turn 이 0 이다. 레코드의 마지막 턴과 비교해 큰 쪽을 쓴다.
  $("#stTurn").innerHTML = S.start ? `<b>${r?.day ?? "-"}</b>일차 · <b>${Math.max(s.turn || 0, S.maxTurn)}</b> / ${s.max_turns || S.start.run.max_turns}턴` : "대기 중";
  const alive = r ? Object.values(r.state.agents).filter(a => a.alive).length : (S.start ? 6 : null);
  $("#stAlive").innerHTML = S.start ? `생존 <b>${alive}</b> / 6` : "";
  $("#stMode").textContent = s.mode && s.mode !== "idle" ? `[${s.mode}${s.running ? " · 실행 중" : ""}${S.start ? " · 규칙 " + S.start.run.facility_rule : ""}]` : "";
  $("#stErr").textContent = s.error || "";
  const l = s.llm, tk = $("#stTok");
  if (l) {
    const used = l.input + l.output, pct = l.limit ? Math.min(100, used / l.limit * 100) : 0;
    tk.hidden = false;
    tk.innerHTML = `🔢 토큰 <b>${used.toLocaleString()}</b><span class="muted">(입력 ${l.input.toLocaleString()} · 출력 ${l.output.toLocaleString()})</span><span class="muted">호출 ${l.calls}</span>` +
      (l.limit ? `<span class="mini ${pct >= 100 ? "full" : pct >= 75 ? "hot" : ""}" title="상한 ${l.limit.toLocaleString()}"><i style="width:${pct}%"></i></span><span class="muted">${pct.toFixed(0)}%</span>` : "") +
      (l.cost ? `<span class="muted">$${l.cost}</span>` : "");
  } else { tk.hidden = true; tk.innerHTML = ""; }
  const mi = modeInfo();
  document.querySelectorAll(".llm-only").forEach(n => n.hidden = !(mi && mi.id !== "bots"));
  document.querySelectorAll(".paid-only").forEach(n => n.hidden = !(mi && mi.paid));
  $("#team").hidden = !(mi && mi.id === "bots");
  renderComp();
  const needComp = mi && mi.id === "llm" && S.comp && !compInfo().ok;
  $("#btnStart").disabled = !!s.running || !!needComp; $("#btnStop").disabled = !s.running;
  $("#btnStart").title = needComp ? compInfo().msg : "";
  $("#btnLoad").disabled = !!s.running;
}
function render() { if (S.live) S.sel = S.maxTurn; renderTop(); renderAgents(); renderCenter(); renderSide(); }
let pending = false;
function schedule() { if (pending) return; pending = true; setTimeout(() => { pending = false; render(); }, 80); }   // rAF 는 숨겨진 탭에서 멈추므로 타이머

/* ------------------------------------------------------------ 통신 */
async function tick() {
  let delay = 1500;
  try {
    S.status = await API.status();
    if (S.status.run_id !== S.runId) { resetState(); S.runId = S.status.run_id; }
    if (S.runId > 0) {
      for (let guard = 0; guard < 50; guard++) {
        const j = await API.records(S.runId, S.cursor);
        ingest(j.records); S.cursor = j.next;
        if (!j.records.length || S.cursor >= j.total) break;
      }
    }
    delay = S.status.running ? 450 : 1500;
  } catch (e) { $("#stErr").textContent = String(e.message || e); }
  schedule();
  setTimeout(tick, delay);
}
async function loadLogs() {
  try {
    S.logs = await API.logs();
    $("#logSel").innerHTML = S.logs.map(l => `<option value="${esc(l.name)}" ${l.replayable ? "" : "disabled"}>${esc(l.name)}${l.replayable ? "" : " (재생 불가)"}</option>`).join("") || "<option value=''>(저장된 로그 없음)</option>";
  } catch (e) { /* 목록 실패는 치명적이지 않다 */ }
}
function fill(sel, items, def) { $(sel).innerHTML = items.map(i => `<option value="${i.id}" ${i.id === def ? "selected" : ""}>${esc(i.label)}</option>`).join(""); }
async function init() {
  S.meta = await API.meta();
  if (S.meta.api_version !== API_VERSION) { const w = $("#verWarn"); w.hidden = false; w.textContent = `API 버전 불일치: 서버 v${S.meta.api_version}, 화면 v${API_VERSION}`; }
  const d = S.meta.defaults;
  { const c = S.meta.composition, env = c?.entries || [];     // .env 의 구성이 초기 행, 없으면 Claude 기본 모델 하나
    S.comp = { rows: env.length ? env.map(e => ({ ...e })) : [{ provider: "anthropic", model: S.meta.models?.anthropic || "", count: c?.num_agents || 6 }] }; }
  fill("#mode", S.meta.modes, d.mode); fill("#team", S.meta.teams, d.team); fill("#rule", S.meta.facility_rules, d.facility_rule);
  $("#turns").value = d.turns; $("#seed").value = d.seed; $("#delay").value = d.delay;
  $("#tokunl").checked = d.max_tokens_total == null;            // .env 에 상한이 없으면 무제한이 기본
  $("#tokcap").value = d.max_tokens_total ?? 3000000; $("#tokcap").disabled = $("#tokunl").checked;
  $("#tokunl").addEventListener("change", () => { $("#tokcap").disabled = $("#tokunl").checked; });
  $("#turns").max = S.meta.limits.max_turns;
  const lw = S.meta.limits.env_warnings || []; if (lw.length) { const w = $("#verWarn"); w.hidden = false; w.textContent = lw.join(" / "); }
  $("#mode").addEventListener("change", renderTop);
  $("#btnStart").onclick = async () => {
    const mi = modeInfo(), body = { mode: mi.id, team: $("#team").value, turns: +$("#turns").value, seed: +$("#seed").value,
      facility_rule: $("#rule").value, delay: +$("#delay").value, max_tokens_total: $("#tokunl").checked ? null : +$("#tokcap").value, confirm_paid: $("#paid").checked };
    if (mi.id === "llm") {
      const ci = compInfo(); if (!ci.ok) { alert(ci.msg); return; }
      body.models = S.comp.rows.filter(r => r.count > 0).map(r => ({ provider: r.provider, model: r.model.trim(), count: r.count }));
    }
    if (mi.paid) {
      if (!$("#paid").checked) { alert("이 실행은 API 비용이 발생합니다. '비용 발생 확인'을 체크하세요."); return; }
      if (!confirm(`${mi.label}\n최대 ${body.turns}턴, ${body.max_tokens_total == null ? "토큰 상한 없음(무제한)" : "토큰 상한 " + body.max_tokens_total.toLocaleString()}까지 사용합니다.\n시작할까요?`)) return;
    }
    try { await API.start(body); setTimeout(loadLogs, 2000); } catch (e) { alert(e.message); }
  };
  $("#btnStop").onclick = () => API.stop().catch(e => alert(e.message));
  $("#btnLoad").onclick = async () => { const n = $("#logSel").value; if (n) try { await API.loadLog(n); } catch (e) { alert(e.message); } };
  $("#tabs").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return;
    S.tab = b.dataset.t; document.querySelectorAll("#tabs button").forEach(x => x.classList.toggle("on", x === b)); renderSide(); });
  await loadLogs();
  render();
  tick();
}
init().catch(e => { $("#stErr").textContent = "서버에 연결할 수 없습니다: " + e.message; });
