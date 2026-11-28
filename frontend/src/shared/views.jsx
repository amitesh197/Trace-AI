import React, { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import { ArrowUp, Download, FileUp, Plus, RotateCcw, Search, Trash2, Trophy, Wand2 } from "lucide-react";
import { api, download, fmt, waitForJob } from "./api.js";
import { AgentRail, AnswerCard, Empty, StatusPill, useEvents } from "./components.jsx";
import { Modal } from "./fx.jsx";
import { Skeleton } from "./ui.jsx";

export function useApi(path, deps = []) {
  const [state, set] = useState({ data: null, error: null, loading: true });
  const load = () => {
    if (!path) return;
    set((s) => ({ ...s, loading: true }));
    api(path).then((data) => set({ data, error: null, loading: false })).catch((e) => set({ data: null, error: e.message, loading: false }));
  };
  useEffect(load, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return { ...state, reload: load };
}

// ---------------------------------------------------------------- chat with live agent progress
export function ChatView({ technical = true, onSteps, placeholder, initial, followUps }) {
  const [msgs, setMsgs] = useState([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const conv = useRef(`c-${Date.now()}`);
  const ex = useApi("/api/examples", []);
  const endRef = useRef(null);
  useEffect(() => { endRef.current && endRef.current.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  useEvents((e) => {
    if (!e.job_id) return;
    setMsgs((ms) => ms.map((m) => {
      if (m.job !== e.job_id) return m;
      if (e.type === "step") {
        const steps = [...m.steps.filter((s) => !(s.step === e.step && s.status === "running" && e.status === "done"))];
        const i = steps.findIndex((s) => s.step === e.step);
        if (i >= 0) steps[i] = { ...steps[i], ...e }; else steps.push(e);
        return { ...m, steps };
      }
      return m;
    }));
  }, []);
  useEffect(() => { onSteps && onSteps(msgs.length ? msgs[msgs.length - 1] : null); }, [msgs]); // eslint-disable-line

  const send = async (text) => {
    const question = (text ?? q).trim();
    if (!question || busy) return;
    setQ(""); setBusy(true);
    const local = { id: Date.now(), q: question, steps: [], status: "running" };
    setMsgs((ms) => [...ms, local]);
    try {
      const { job_id } = await api("/api/ask", { method: "POST", body: { question, conversation_id: conv.current } });
      setMsgs((ms) => ms.map((m) => (m.id === local.id ? { ...m, job: job_id } : m)));
      const j = await waitForJob(job_id);
      setMsgs((ms) => ms.map((m) => (m.id === local.id ? { ...m, status: "done", result: j.result, error: j.error,
        steps: j.result && j.result.steps && j.result.steps.length ? j.result.steps : m.steps } : m)));
    } catch (err) {
      setMsgs((ms) => ms.map((m) => (m.id === local.id ? { ...m, status: "done", error: err.message } : m)));
    } finally { setBusy(false); }
  };
  const sentInitial = useRef(null);
  useEffect(() => {
    if (initial && initial.q && sentInitial.current !== initial.t) { sentInitial.current = initial.t; send(initial.q); }
  }, [initial]); // eslint-disable-line react-hooks/exhaustive-deps
  const reset = async () => {
    await api("/api/conversation/reset", { method: "POST", body: { conversation_id: conv.current } });
    conv.current = `c-${Date.now()}`; setMsgs([]);
  };

  return (
    <div className="chat">
      {msgs.length === 0 && (
        <div className="grid" style={{ gap: 10 }}>
          <h2>{technical ? "Ask about any customer, territory or rule" : "What would you like to know about your plan?"}</h2>
          <p className="muted" style={{ margin: 0, maxWidth: "70ch" }}>
            Use a JNJ ID, a territory, or a doctor's name. You can ask several questions at once, and follow-ups like "is it still in 106-NA?" reuse the last customer.
          </p>
          <div className="starters">
            {(ex.data?.examples || []).map((s) => <button key={s} className="starter" onClick={() => send(s)}>{s}</button>)}
          </div>
        </div>
      )}
      {msgs.map((m) => (
        <div key={m.id} className="grid" style={{ gap: 10 }}>
          <div className="msg-user">{m.q}</div>
          <motion.div className="msg-ai" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            {m.status === "running" && (
              <div className="grid" style={{ gap: 8 }}>
                <div className="small muted">{technical ? "The agents are working on it" : "Looking into it"}</div>
                {!technical && <AgentRail steps={m.steps} simple running />}
                {technical && <AgentRail steps={m.steps} running />}
              </div>
            )}
            {m.error && <div className="err">{m.error}</div>}
            {m.result && <AnswerCard result={m.result} technical={technical} onAsk={send} />}
            {m.result && followUps && m.result.status === "ANSWERED" && (
              <div className="chips" style={{ marginTop: 14 }}>
                {followUps(m.result).map((f) => <button key={f.label} className="chip" onClick={() => (f.run ? f.run() : send(f.q))}>{f.label}</button>)}
              </div>)}
          </motion.div>
        </div>
      ))}
      <div ref={endRef} />
      <div className="composer">
        <form className="composer-box" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder || "Why was 12345678 dropped from 106-NR-1234567?"}
            aria-label="Your question" disabled={busy} />
          {msgs.length > 0 && <button type="button" className="btn ghost sm" onClick={reset} title="New conversation"><RotateCcw size={15} /> New chat</button>}
          <button className="btn primary" disabled={busy || !q.trim()} aria-label="Ask"><ArrowUp size={16} /></button>
        </form>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- customer search (name or ID)
export function CustomerPicker({ team, onPick }) {
  const [q, setQ] = useState(""); const [res, setRes] = useState([]);
  useEffect(() => {
    if (q.trim().length < 3) { setRes([]); return; }
    const t = setTimeout(() => api(`/api/hcp/search?q=${encodeURIComponent(q)}&team=${team || ""}`).then((d) => setRes(d.results || [])).catch(() => setRes([])), 300);
    return () => clearTimeout(t);
  }, [q, team]);
  return (
    <div style={{ position: "relative" }}>
      <Search size={15} className="muted" style={{ position: "absolute", left: 11, top: 12 }} />
      <input className="input" style={{ paddingLeft: 32 }} placeholder="Search a doctor by name or 8-digit ID" value={q}
        onChange={(e) => setQ(e.target.value)} aria-label="Search a doctor" />
      {res.length > 0 && (
        <div className="panel" style={{ position: "absolute", zIndex: 10, left: 0, right: 0, marginTop: 4, padding: 6, maxHeight: 260, overflow: "auto" }}>
          {res.map((r) => (
            <button key={r.jnj_id} className="starter" style={{ width: "100%", marginBottom: 4 }} onClick={() => { onPick(r); setQ(""); setRes([]); }}>
              <b>{r.full_name || r.jnj_id}</b> <span className="muted small">{r.jnj_id}{r.city ? `, ${r.city}` : ""}</span>
              <div className="small muted">{(r.territories || []).slice(0, 3).join(", ")}</div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function TerritorySelect({ value, onChange, hcpOnly = false }) {
  const t = useApi(`/api/territories${hcpOnly ? "?hcp_only=true" : ""}`, [hcpOnly]);
  const list = t.data?.territories || [];
  useEffect(() => { if (!value && list.length) onChange(list[0].territory); }, [list.length]); // eslint-disable-line
  return (
    <select className="select" value={value || ""} onChange={(e) => onChange(e.target.value)} aria-label="Territory">
      {list.map((x) => <option key={x.territory} value={x.territory}>{x.territory} — {x.name} ({x.targets} targets)</option>)}
    </select>
  );
}

// ---------------------------------------------------------------- what-if
const ACTION_LABEL = { add: "Add", drop: "Drop", target: "Make target", untarget: "Make non-target" };
const OUTCOME = { applied: ["Goes through", "ok"], removed: ["Would be removed", "drop"], undone: ["Would be undone", "warn"] };

export function WhatIfView({ technical = true, seed }) {
  const [territory, setTerritory] = useState("");
  const [scenarios, setScenarios] = useState([{ name: "Option A", actions: [] }, { name: "Option B", actions: [] }]);
  const [active, setActive] = useState(0);
  const [action, setAction] = useState("add");
  const [result, setResult] = useState(null);
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (seed && seed.jnj_id) {
      setTerritory(seed.territory);
      setScenarios((s) => s.map((x, i) => (i === 0 ? { ...x, actions: [...x.actions, { action: "add", jnj_id: seed.jnj_id, territory: seed.territory, name: seed.name }] } : x)));
    }
  }, [seed]);
  const addAction = (c) => {
    setScenarios((s) => s.map((x, i) => (i === active ? { ...x, actions: [...x.actions, { action, jnj_id: c.jnj_id, territory, name: c.full_name }] } : x)));
    setResult(null);
  };
  const run = async () => {
    setBusy(true); setErr("");
    try { setResult(await api("/api/whatif", { method: "POST", body: { scenarios: scenarios.filter((s) => s.actions.length) } })); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const body = { scenarios: scenarios.filter((s) => s.actions.length) };
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="panel">
        <div className="panel-head"><h2>Plan next quarter's changes</h2><span className="muted">Test adds and drops against every rule before the JCPM window, and compare options side by side.</span></div>
        <div className="grid" style={{ gridTemplateColumns: "minmax(220px, 1fr) 170px minmax(260px, 1.4fr)", gap: 10, alignItems: "end" }}>
          <label className="field">Territory<TerritorySelect value={territory} onChange={(t) => { setTerritory(t); }} /></label>
          <label className="field">Change<select className="select" value={action} onChange={(e) => setAction(e.target.value)}>
            {Object.entries(ACTION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label className="field">Customer<CustomerPicker team={territory.slice(0, 6)} onPick={addAction} /></label>
        </div>
        <div className="scenarios" style={{ marginTop: 14 }}>
          {scenarios.map((s, i) => (
            <div key={i} className="scn" style={{ borderColor: i === active ? "var(--accent)" : undefined }} onClick={() => setActive(i)}>
              <div className="row"><input className="input" style={{ fontWeight: 600 }} value={s.name}
                onChange={(e) => setScenarios((x) => x.map((y, j) => (j === i ? { ...y, name: e.target.value } : y)))} />
                {i === active && <span className="pill info">Adding here</span>}</div>
              {s.actions.length === 0 && <div className="small muted">Pick a customer above to add a change.</div>}
              {s.actions.map((a, k) => (
                <div key={k} className="act">
                  <span className="pill plain">{ACTION_LABEL[a.action]}</span>
                  <span>{a.name || a.jnj_id} <span className="muted small">{a.jnj_id} in {a.territory}</span></span>
                  <button className="btn ghost sm" aria-label="Remove" onClick={(e) => { e.stopPropagation();
                    setScenarios((x) => x.map((y, j) => (j === i ? { ...y, actions: y.actions.filter((_, n) => n !== k) } : y))); setResult(null); }}><Trash2 size={14} /></button>
                </div>
              ))}
            </div>
          ))}
          {scenarios.length < 3 && <button className="scn btn" style={{ placeItems: "center", minHeight: 90 }} onClick={() => { setScenarios((s) => [...s, { name: `Option ${String.fromCharCode(65 + s.length)}`, actions: [] }]); setActive(scenarios.length); }}><Plus size={16} /> Add an option</button>}
        </div>
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn primary" disabled={busy || !body.scenarios.length} onClick={run}><Wand2 size={15} /> {busy ? "Simulating" : "Compare options"}</button>
          {result && <>
            <button className="btn" onClick={() => download("/api/whatif/report?format=pdf", "traceiq_whatif.pdf", { method: "POST", body })}><Download size={15} /> PDF report</button>
            <button className="btn" onClick={() => download("/api/whatif/report?format=xlsx", "traceiq_whatif.xlsx", { method: "POST", body })}><Download size={15} /> Excel</button>
          </>}
          {err && <span className="err">{err}</span>}
        </div>
      </div>
      {result && (
        <div className="scenarios">
          {result.scenarios.map((s) => (
            <motion.div key={s.name} className={`scn ${result.best === s.name ? "best" : ""}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
              <div className="row"><h3>{s.name}</h3>{result.best === s.name && <span className="pill ok"><Trophy size={12} /> Best option</span>}</div>
              {s.actions.map((a, i) => (
                <div key={i} className="grid" style={{ gap: 3 }}>
                  <div className="row" style={{ gap: 6 }}><span className={`pill ${OUTCOME[a.outcome][1]}`}>{OUTCOME[a.outcome][0]}</span>
                    <b>{ACTION_LABEL[a.action]} {a.name || a.jnj_id}</b></div>
                  <div className="small muted">{a.reason}{a.rule && technical ? ` (${a.rule})` : ""}</div>
                  {(a.warnings || []).map((w, k) => <div key={k} className="small" style={{ color: "var(--warn)" }}>Next quarter: {w.text}</div>)}
                </div>
              ))}
              {s.effects.length > 0 && <div className="divider" />}
              {s.effects.map((e, i) => (
                <div key={i} className="small"><b>Other territory:</b> {e.name || e.jnj_id} {e.change} {e.label}, because of the {e.because}.</div>
              ))}
              <div className="divider" />
              <table className="t"><thead><tr><th>Territory</th><th>Targets</th>{technical && <th>Capacity</th>}</tr></thead>
                <tbody>{s.territories.map((t, i) => (
                  <tr key={i}><td>{t.label}</td><td className="num">{t.targets_before} → <b>{t.targets_after}</b></td>
                    {technical && <td>{t.capacity == null ? "–" : t.under_capacity_after ? <span className="pill warn">under {t.capacity}</span> : `ok (${t.capacity})`}</td>}</tr>))}
                </tbody></table>
            </motion.div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- next-best HCPs
export function RecsView({ onTry, technical = true }) {
  const [territory, setTerritory] = useState("");
  const recs = useApi(territory ? `/api/recommendations?territory=${territory}&n=10` : null, [territory]);
  const d = recs.data;
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="panel">
        <div className="panel-head"><h2>Next-best HCPs for next quarter</h2>
          <span className="muted">Aligned HCPs who aren't targets yet, ranked by predicted engagement and filtered by the business rules.</span></div>
        <div className="row">
          <div style={{ minWidth: 340 }}><TerritorySelect value={territory} onChange={setTerritory} hcpOnly /></div>
          {territory && <button className="btn" onClick={() => download(`/api/recommendations/report?territory=${territory}&format=pdf`, `next_best_hcps_${territory}.pdf`)}><Download size={15} /> PDF</button>}
          {territory && <button className="btn" onClick={() => download(`/api/recommendations/report?territory=${territory}&format=xlsx`, `next_best_hcps_${territory}.xlsx`)}><Download size={15} /> Excel</button>}
          {d && technical && <span className="small muted">Model AUC {d.model.auc} on held-out history; {d.candidates_scored} candidates scored. Synthetic data.</span>}
        </div>
      </div>
      {recs.loading && territory && <Empty>Scoring candidates</Empty>}
      {recs.error && <div className="err">{recs.error}</div>}
      {d && d.note && <Empty>{d.note}</Empty>}
      {d && !d.note && (
        <div className="panel">
          <table className="t">
            <thead><tr><th>HCP</th><th>Predicted engagement</th><th>Why</th><th>Now</th><th /></tr></thead>
            <tbody>{d.recommendations.map((r) => (
              <tr key={r.jnj_id}>
                <td><b>{r.name}</b><div className="small muted">{r.jnj_id}, {r.specialty}, {r.city}</div></td>
                <td><div className="row" style={{ gap: 8 }}><div className="bar-score"><i style={{ width: `${r.score * 100}%` }} /></div><span className="num">{fmt.pct(r.score)}</span></div></td>
                <td style={{ maxWidth: 420 }}>{r.ai_reason || r.reason}{(r.notes || []).map((n, i) => <div key={i} className="small" style={{ color: "var(--warn)" }}>{n}</div>)}</td>
                <td><span className="pill plain">{r.currently}</span></td>
                <td>{onTry && <button className="btn sm" onClick={() => onTry({ jnj_id: r.jnj_id, territory: d.territory, name: r.name })}>Test in what-if</button>}</td>
              </tr>))}
            </tbody>
          </table>
          {technical && d.excluded.length > 0 && (
            <details style={{ marginTop: 10 }}><summary className="small muted">{d.excluded.length} high scorers left out because a rule would remove them</summary>
              <ul className="small">{d.excluded.map((x) => <li key={x.jnj_id}>{x.name} ({x.jnj_id}): {x.excluded_because.join("; ")}</li>)}</ul></details>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- bulk questions
export function BulkView() {
  const [drag, setDrag] = useState(false); const [job, setJob] = useState(null); const [prog, setProg] = useState(null);
  const [res, setRes] = useState(null); const [err, setErr] = useState("");
  const fileRef = useRef(null);
  useEvents((e) => { if (job && e.job_id === job && e.type === "bulk") setProg(e); }, [job]);
  const upload = async (file) => {
    if (!file) return;
    setErr(""); setRes(null); setProg(null);
    const fd = new FormData(); fd.append("file", file);
    try {
      const { job_id } = await api("/api/bulk", { method: "POST", body: fd });
      setJob(job_id);
      const j = await waitForJob(job_id);
      if (j.error) setErr(j.error); else setRes(j.result);
    } catch (e) { setErr(e.message); }
  };
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className={`dropzone ${drag ? "drag" : ""}`} onClick={() => fileRef.current.click()}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files[0]); }}>
        <FileUp size={22} /><h3 style={{ marginTop: 8 }}>Drop a CSV or PDF with JNJ IDs</h3>
        <div className="small muted">Every ID is traced through the pipeline; territories are optional. Up to 300 IDs.</div>
        <input ref={fileRef} type="file" accept=".csv,.pdf,.txt" hidden onChange={(e) => upload(e.target.files[0])} />
      </div>
      {job && !res && !err && (
        <div className="panel"><div className="row"><b>Working through the file</b><span className="muted small">{prog ? `${prog.done} of ${prog.total}${prog.stage === "writing" ? ", writing explanations" : ""}` : "starting"}</span></div>
          <div className="meter-bar" style={{ marginTop: 10 }}><i style={{ width: prog ? `${(prog.done / Math.max(prog.total, 1)) * 100}%` : "4%" }} /></div></div>
      )}
      {err && <div className="err">{err}</div>}
      {res && (
        <div className="panel">
          <div className="row"><h2>Results</h2><span className="spacer" />
            <button className="btn" onClick={() => download(`/api/bulk/${job}/download?format=xlsx`, "traceiq_bulk.xlsx")}><Download size={15} /> Excel</button>
            <button className="btn" onClick={() => download(`/api/bulk/${job}/download?format=pdf`, "traceiq_bulk.pdf")}><Download size={15} /> PDF</button></div>
          <p style={{ maxWidth: "80ch" }}>{res.summary}</p>
          <table className="t"><thead><tr><th>JNJ ID</th><th>Territory</th><th>On final output</th><th>Rule</th><th>Explanation</th></tr></thead>
            <tbody>{res.rows.map((r, i) => (<tr key={i}><td className="num">{r.jnj_id}</td><td>{r.territory}</td><td>{r.in_final_output}</td><td>{r.rules}</td><td style={{ maxWidth: 520 }}>{r.answer}</td></tr>))}</tbody></table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- history and rules
export function HistoryView() {
  const [q, setQ] = useState(""); const [term, setTerm] = useState(""); const [days, setDays] = useState("");
  const h = useApi(`/api/history?q=${encodeURIComponent(term)}${days ? `&days=${days}` : ""}`, [term, days]);
  return (
    <div className="grid" style={{ gap: 16 }}>
      <form className="panel row" onSubmit={(e) => { e.preventDefault(); setTerm(q); }}>
        <input className="input" style={{ flex: 1 }} placeholder="Search your questions by meaning, e.g. Caplyta tier drops" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="select" style={{ width: 150 }} value={days} onChange={(e) => setDays(e.target.value)}>
          <option value="">Any time</option><option value="0">Today</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option></select>
        <button className="btn primary">Search</button>
      </form>
      {term && (h.data?.hits || []).map((x) => (
        <div key={x.turn_id} className="panel"><div className="small muted">{fmt.time(x.time)}, match {x.score}</div>
          <div className="answer-text" style={{ fontSize: 13.5 }}>{x.text}</div></div>))}
      <div className="panel"><h3>All your questions</h3>
        <table className="t" style={{ marginTop: 8 }}><thead><tr><th>When</th><th>Question</th><th>Status</th><th>Time</th></tr></thead>
          <tbody>{(h.data?.recent || []).map((r, i) => <tr key={i}><td className="small">{fmt.time(r.time)}</td><td>{r.question}</td><td><StatusPill status={r.status} /></td><td className="num small">{fmt.secs(r.seconds)}</td></tr>)}</tbody></table>
        {h.data && !h.data.recent.length && <div className="muted small">Nothing yet. Questions you ask appear here.</div>}
      </div>
    </div>
  );
}

const STAGE_LABEL = { OVERVIEW: "Overview", INPUT: "Input processing", JCPM: "JCPM window", OUTPUT: "Output processing", DOCUMENT: "SOP documents" };

export function RulesView({ onAsk }) {
  const [q, setQ] = useState(""); const [term, setTerm] = useState(""); const [stage, setStage] = useState("");
  const [open, setOpen] = useState(null);
  useEffect(() => { const t = setTimeout(() => setTerm(q.trim()), 280); return () => clearTimeout(t); }, [q]);   // instant search
  const r = useApi(`/api/rules?q=${encodeURIComponent(term)}`, [term]);
  const all = r.data?.rules || [];
  const rules = all.filter((x) => !stage || x.stage === stage);
  const specific = rules.filter((x) => x.scope !== "every team"), general = rules.filter((x) => x.scope === "every team");
  const f = r.data?.filter || {};
  const stages = [...new Set(all.map((x) => x.stage))];
  const card = (x, i) => (
    <motion.button key={x.id} className="rule-card" onClick={() => setOpen(x)} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 12) * 0.025 }}>
      <div className="row" style={{ gap: 8 }}><b>{x.title}</b><span className="pill plain">{STAGE_LABEL[x.stage] || x.stage}</span>
        <span className={`pill ${x.scope === "every team" ? "info" : "ai"}`}>{x.scope}</span>{x.score != null && <span className="small muted">match {x.score}</span>}</div>
      <div className="small" style={{ color: "var(--ink-2)" }}>{x.text.replace(`${x.title}. `, "")}</div>
      <div className="small" style={{ color: "var(--primary)", fontWeight: 650 }}>Open the full rule and an example</div>
    </motion.button>);
  return (
    <div className="grid" style={{ gap: 14 }}>
      <div className="panel grid" style={{ gap: 10 }}>
        <div style={{ position: "relative" }}><Search size={15} className="muted" style={{ position: "absolute", left: 12, top: 12 }} />
          <input className="input" style={{ paddingLeft: 34 }} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search the rules"
            placeholder="A team (106-KS), an area (106), or a question (what happens to NR targets with tier 2?)" /></div>
        <div className="chips">
          <button className={`chip ${!stage ? "on" : ""}`} onClick={() => setStage("")}>All steps</button>
          {stages.map((s2) => <button key={s2} className={`chip ${stage === s2 ? "on" : ""}`} onClick={() => setStage(stage === s2 ? "" : s2)}>{STAGE_LABEL[s2] || s2}</button>)}
        </div>
        {(f.teams?.length > 0 || f.areas?.length > 0) && <div className="small muted">Showing rules for {f.teams?.length ? f.teams.join(", ") : `every ${f.areas.join(", ")} team`}
          {f.text ? `, ranked for "${f.text}"` : ""}, plus the rules that apply to every team.</div>}
      </div>
      {r.loading && <Skeleton h={200} />}
      {specific.length > 0 && <><div className="section-title" style={{ margin: "6px 0 0" }}><h2>{f.teams?.length ? `Specific to ${f.teams.join(", ")}` : "Team-specific rules"}</h2><span>{specific.length}</span></div>
        <div className="grid" style={{ gap: 8 }}>{specific.map(card)}</div></>}
      {general.length > 0 && <><div className="section-title" style={{ margin: "10px 0 0" }}><h2>Rules for every team</h2><span>{general.length}</span></div>
        <div className="grid" style={{ gap: 8 }}>{general.map(card)}</div></>}
      {r.data && !rules.length && <Empty>No rules match. Try a team code like 106-KS, an area like 106, or other words.</Empty>}
      <Modal open={!!open} onClose={() => setOpen(null)} title={open?.title || ""} subtitle={open ? `${STAGE_LABEL[open.stage] || open.stage}, applies to ${open.scope}` : ""}
        actions={onAsk && open ? <button className="btn primary" onClick={() => { const t = open; setOpen(null); onAsk(`Explain the ${t.title} rule`); }}>Ask about this rule</button> : null}>
        {open && (<>
          <div className="pill plain" style={{ justifySelf: "start" }}>{open.rule}</div>
          <h3>What the rule does</h3>
          <div style={{ lineHeight: 1.65 }}>{open.detail || open.text}</div>
          {open.example && (<div className="panel ai-card" style={{ padding: 14 }}><div className="row" style={{ gap: 8, marginBottom: 6 }}><span className="pill ai">Example</span></div>
            <div style={{ lineHeight: 1.6 }}>{open.example}</div></div>)}
          <div className="small muted">Source: {open.stage === "DOCUMENT" ? "rule documents in knowledge/docs" : "knowledge/rules_Q3_26.yaml and the reference tables"}.</div>
        </>)}
      </Modal>
    </div>
  );
}
