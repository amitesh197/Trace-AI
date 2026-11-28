import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Check, Copy, Mail, Route, ShieldCheck, Sparkles, LogIn } from "lucide-react";
import { login, fmt } from "./api.js";
import { ThemeToggle } from "./theme.jsx";
import { Marquee, Molecule3D, Parallax, Pulse, Typewriter } from "./fx.jsx";

// ---------------------------------------------------------------- tiny event bus for live server events
const subs = new Set();
export const bus = {
  on(fn) { subs.add(fn); return () => subs.delete(fn); },
  emit(e) { subs.forEach((f) => f(e)); },
};
export function useEvents(handler, deps = []) {
  useEffect(() => bus.on(handler), deps); // eslint-disable-line react-hooks/exhaustive-deps
}

export const STATUS = {
  ANSWERED: ["Answered", "ok"], ROUTED_TO_ANALYST: ["Sent to an analyst", "warn"], DENIED: ["Access denied", "drop"],
  CLARIFY: ["Needs more detail", "info"], ERROR: ["Could not trace", "drop"], HISTORY: ["From your history", "info"],
};
export function StatusPill({ status }) {
  const [label, tone] = STATUS[status] || [status || "Working", "plain"];
  return <span className={`pill ${tone}`}>{label}</span>;
}

export const STEP_ORDER = ["intake", "access", "cache", "trace", "rules", "quality", "response"];
const REP_LABELS = { intake: "Reading your question", access: "Checking your access", cache: "Looking for an earlier answer",
  memory: "Searching your history", trace: "Following the HCP through the plan", rules: "Checking the business rules",
  quality: "Double-checking the evidence", response: "Writing your answer" };

// ---------------------------------------------------------------- sign-in
export function SignIn({ site, title, pitch, demo, phrases }) {
  const [uid, setUid] = useState(""); const [pw, setPw] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState({}); const [ok, setOk] = useState(false);
  const errs = { uid: !uid.trim() ? "Enter your user ID." : "", pw: !pw ? "Enter your password." : pw.length < 6 ? "Passwords are at least 6 characters." : "" };
  const submit = async (e) => {
    e.preventDefault(); setTouched({ uid: true, pw: true });
    if (errs.uid || errs.pw) return;
    setBusy(true); setErr("");
    try { await login(site, uid.trim(), pw); setOk(true); setTimeout(() => window.location.reload(), 650); } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <div className="signin">
      <div className="signin-art">
        <div className="hex-bg" />
        <Molecule3D />
        <div className="row" style={{ position: "relative", zIndex: 1 }}><div className="brand" style={{ padding: 0 }}><div className="brand-mark"><Route size={16} color="#0b1026" /></div><div className="brand-name">TraceIQ</div></div>
          <span className="spacer" /><ThemeToggle light /></div>
        <Parallax depth={14} style={{ position: "relative", zIndex: 1 }}>
          <h1>{title}</h1>
          <Pulse />
          <p style={{ color: "#aab3d6", maxWidth: "42ch", fontSize: 15.5 }}>{pitch}</p>
          {phrases && <p style={{ fontSize: 15, marginTop: 8 }}><Typewriter phrases={phrases} /></p>}
        </Parallax>
        <div style={{ position: "relative", zIndex: 1, display: "grid", gap: 14 }}>
          <Marquee items={["Alignment refresh", "Forced inserts and deletes", "Customer status", "Specialty lists", "Kaiser affiliation", "JCPM rep changes",
            "ITCI exclusion", "Invalid Veeva", "Caplyta HCP tier", "ONC VSAP", "IMM Derm mirroring", "Under-capacity flag"]} />
          <RouteArt />
        </div>
      </div>
      <div className="signin-form">
        <form className="signin-card" onSubmit={submit} noValidate>
          <h2>Sign in</h2>
          <label className="field">User ID<input className={`input ${touched.uid && errs.uid ? "invalid" : ""}`} value={uid} autoFocus autoComplete="username"
            onChange={(e) => setUid(e.target.value)} onBlur={() => setTouched({ ...touched, uid: true })} aria-invalid={!!(touched.uid && errs.uid)} /></label>
          {touched.uid && errs.uid && <div className="field-err">{errs.uid}</div>}
          <label className="field">Password<input className={`input ${touched.pw && errs.pw ? "invalid" : ""}`} type="password" value={pw} autoComplete="current-password"
            onChange={(e) => setPw(e.target.value)} onBlur={() => setTouched({ ...touched, pw: true })} aria-invalid={!!(touched.pw && errs.pw)} /></label>
          {touched.pw && errs.pw && <div className="field-err">{errs.pw}</div>}
          {err && <div className="err" role="alert">{err}</div>}
          {ok && <motion.div className="success" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}><Check size={16} /> Signed in. Opening your workspace</motion.div>}
          <button className="btn primary" disabled={busy || ok}><LogIn size={15} /> {busy ? "Signing in" : "Sign in"}</button>
          <details className="small muted"><summary style={{ cursor: "pointer" }}>Demo accounts</summary><div style={{ marginTop: 8, lineHeight: 1.8 }}>{demo}</div></details>
        </form>
      </div>
    </div>
  );
}

function RouteArt() {
  const stops = ["iConnect", "Input rules", "JCPM UI", "Rep changes", "Output rules", "Final plan"];
  const reduce = useReducedMotion();
  return (
    <div style={{ position: "relative", height: 70 }} aria-hidden>
      <div style={{ position: "absolute", left: 8, right: 8, top: 14, height: 3, background: "rgba(255,255,255,.12)", borderRadius: 3 }} />
      <motion.div initial={{ width: 0 }} animate={{ width: "calc(100% - 16px)" }} transition={{ duration: reduce ? 0 : 2.4, ease: "easeInOut" }}
        style={{ position: "absolute", left: 8, top: 14, height: 3, background: "linear-gradient(90deg,#818cf8,#22d3ee)", borderRadius: 3 }} />
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${stops.length}, 1fr)`, position: "relative" }}>
        {stops.map((s) => (
          <div key={s} style={{ display: "grid", justifyItems: "center", gap: 8 }}>
            <div style={{ width: 14, height: 14, borderRadius: 7, background: "#0b1026", border: "3px solid #22d3ee", marginTop: 8 }} />
            <span style={{ fontSize: 11, color: "#aab3d6" }}>{s}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the pipeline route (signature element)
const SHORT = { lnd: "Sent by iConnect", stg: "Staging", inp_cppa_srchb_univ: "Input universe", pre_proc_cppa_srchb_univ: "Alignment",
  proc_cppa_srchb_univ: "Processed", post_proc_cppa_srchb_univ: "Input rules", mstr_cppa_srchb_univ: "JCPM UI",
  iconnect_cp_out: "After JCPM", iconnect_final_call_plan_out: "Final output" };

export function PipelineRoute({ path }) {
  const reduce = useReducedMotion();
  if (!path || !path.length) return null;
  const n = path.length;
  const first = path.findIndex((s) => s.present);
  const last = path.reduce((acc, s, i) => (s.present ? i : acc), -1);
  const pos = (i) => `calc(18px + (100% - 36px) * ${i / (n - 1)})`;
  const onFinal = path[n - 1] && path[n - 1].present;
  return (
    <div className="route-wrap">
      <div className="row" style={{ gap: 8, marginBottom: 2 }}>
        <span className={`pill ${onFinal ? "ok" : "drop"}`}>{onFinal ? "On the final iConnect Output" : "Not on the final iConnect Output"}</span>
      </div>
      <div className="route" aria-label="Where the customer was at each pipeline step">
      <div className="route-line" />
      {first >= 0 && <motion.div className="route-fill" style={{ left: pos(first) }} initial={{ width: 0 }}
        animate={{ width: `calc((100% - 36px) * ${(last - first) / (n - 1)})` }} transition={{ duration: reduce ? 0 : 1.1, ease: "easeInOut" }} />}
      {first >= 0 && <motion.div className="token" initial={{ left: pos(first) }} animate={{ left: pos(last) }}
        transition={{ duration: reduce ? 0 : 1.1, ease: "easeInOut" }} style={{ marginLeft: -9 }} />}
      <div className="stations">
        {path.map((s) => {
          const ev = s.event;
          const cls = ev ? `event ${ev.kind === "ADDED" ? "add" : ""}` : s.present ? "in" : "out";
          return (
            <div key={s.stage} className={`station ${cls}`} title={s.label}>
              <div className="dot" />
              <div className="st-name">{SHORT[s.stage] || s.stage}</div>
              <div className="small muted">{s.present ? (s.target ? "target" : "non-target") : (s.stage === "lnd" ? "not sent" : "not present")}</div>
              {ev && <div className="st-why">{ev.kind === "ADDED" ? "Added" : ev.kind === "DROPPED" ? "Dropped" : "Changed"}: {(ev.rules || []).join(", ") || "unexplained"}</div>}
            </div>
          );
        })}
      </div>
    </div></div>
  );
}

// ---------------------------------------------------------------- live agent rail
export function AgentRail({ steps, simple = false, running = false }) {
  const byName = {};
  (steps || []).forEach((s) => { byName[s.step] = { ...(byName[s.step] || {}), ...s }; });
  const names = STEP_ORDER.filter((n) => byName[n]);
  if (byName.memory) names.splice(2, 0, "memory");
  if (running && names.length === 0) names.push("intake");
  return (
    <div className="rail" aria-live="polite">
      {names.map((n) => {
        const s = byName[n] || { status: "running" };
        return (
          <motion.div key={n} className={`rail-step ${s.status}`} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
            <div className="rail-dot">{s.status === "done" && <Check size={13} />}</div>
            <div>
              <div className="rail-title">{simple ? REP_LABELS[n] : s.label || n}</div>
              {!simple && s.status === "done" && (
                <div className="rail-meta">{fmt.int(s.rows_read)} record{s.rows_read === 1 ? "" : "s"} read{s.tool_calls ? `, ${s.tool_calls} tool call${s.tool_calls > 1 ? "s" : ""}` : ""}</div>
              )}
            </div>
            <div className="rail-time">{s.status === "done" ? fmt.secs(s.seconds) : "…"}</div>
          </motion.div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------- answer card
export function Confidence({ level }) {
  if (!level) return null;
  return <span className={`conf ${level}`} title={`Confidence ${level}`}><span className="bars"><i /><i /><i /></span>{level.toLowerCase()} confidence</span>;
}

// Reveals the answer word by word (purely visual; respects reduced motion).
export function Reveal({ text }) {
  const reduce = useReducedMotion();
  const words = useMemo(() => (text || "").split(/(\s+)/), [text]);
  const [n, setN] = useState(reduce ? words.length : 0);
  useEffect(() => {
    if (reduce) { setN(words.length); return; }
    setN(0); let i = 0;
    const id = setInterval(() => { i += 6; setN(Math.min(i, words.length)); if (i >= words.length) clearInterval(id); }, 16);
    return () => clearInterval(id);
  }, [text, reduce, words.length]);
  return <div className="answer-text">{words.slice(0, n).join("")}{n < words.length && <span style={{ opacity: 0.4 }}>▍</span>}</div>;
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, l]) => (
        <button key={k} role="tab" aria-selected={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>
          {l}{value === k && <motion.span layoutId={`tab-${tabs.map((t) => t[0]).join("")}`} className="tab-ind" />}
        </button>))}
    </div>
  );
}

const SOURCES = { check_alignment_refresh: "mstr_cust_terr_zip", check_forced_delete: "lnd_ce_forced_del", check_forced_insert: "lnd_ce_forced_ins",
  check_customer_status: "post_proc_cppa_srchb_univ", check_specialty: "spec_incl_excl", check_kaiser_affiliation: "jnj_affiliation",
  check_jcpm_changes: "iconnect_cp_out", check_itci_exclusion: "itci_jnj_exclusion", check_invalid_veeva: "mstr_jcpm_employee_veeva",
  check_caplyta_tier: "caplyta_hcp_tier", check_onc_vsap: "onc_vsap_q326", check_derm_mirroring: "imm_derm_mapping",
  check_under_capacity: "under_capacity_terr", check_not_in_iconnect: "lnd_iconnect_call_plan_hcp",
  locate_change: "all nine pipeline tables", trace_customer: "all nine pipeline tables", find_customer: "jnj_territory_index",
  find_hcp_by_name: "hcp_master", territory_summary: "iconnect_final_call_plan_out" };
const STAGE_ORDER = { INPUT: 0, JCPM: 1, OUTPUT: 2 };

function RuleTimeline({ checks }) {
  const sorted = [...(checks || [])].sort((a, b) => (a.result === "MATCH" ? -1 : 0) - (b.result === "MATCH" ? -1 : 0));
  return (
    <div className="tl">
      {sorted.map((c, i) => {
        const cls = c.result === "MATCH" ? `MATCH-${c.action || "FLAG"}` : c.result;
        const verdict = c.result === "MATCH" ? ({ DROP: "removed it", ADD: "added it", UPDATE: "changed it", FLAG: "flagged" }[c.action] || "applies")
          : c.result === "NO_MATCH" ? "checked, did not apply" : "not applicable here";
        return (
          <motion.div key={i} className={`tl-item ${cls}`} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.04 * i }}>
            <div className="row" style={{ gap: 8 }}><b className="small">{c.rule}</b>
              <span className={`small ${c.result === "MATCH" ? `r-act-${c.action || "INFO"}` : `r-${c.result}`}`}>{verdict}</span></div>
            <div className="small muted">{c.explanation}</div>
          </motion.div>);
      })}
    </div>
  );
}

function Evidence({ items }) {
  if (!items || !items.length) return <div className="small muted">No tool calls were needed.</div>;
  return (
    <div className="grid" style={{ gap: 8 }}>
      {items.map((e, i) => (
        <details key={i} className="ev">
          <summary><span className="pill ai">{e.tool}</span><span className="small muted">{Object.values(e.args || {}).join(", ")}</span>
            <span className="spacer" />{e.result && e.result.result && <span className="small">{String(e.result.result).replace(/_/g, " ").toLowerCase()}</span>}</summary>
          <pre>{JSON.stringify(e.result, null, 2)}</pre>
        </details>))}
    </div>
  );
}

export function AnswerCard({ result, technical = true, onAsk }) {
  const [tab, setTab] = useState(technical ? "timeline" : "email");
  const r = result;
  const m = r.metrics || {};
  const sources = useMemo(() => [...new Set((r.evidence || []).map((e) => SOURCES[e.tool]).filter(Boolean))], [r.evidence]);
  const meta = [r.written_by ? `written by ${r.written_by}` : null, m.seconds != null ? fmt.secs(m.seconds) : null, r.cached ? "from the answer cache" : null].filter(Boolean);
  const tabs = technical
    ? [["timeline", "Rule timeline"], ["evidence", "Evidence"], ["agents", "Agent steps"], ["email", "Draft email"], ["kb", "Rules consulted"], ["metrics", "Quality and cost"]]
    : [["email", "Draft email"]];
  return (
    <div>
      <div className="row" style={{ gap: 10 }}>
        <StatusPill status={r.status} />
        {r.status !== "HISTORY" && <Confidence level={r.confidence} />}
        {technical && <span className="small muted">{meta.join(", ")}</span>}
      </div>
      {(r.memory_note || r.name_note) && <div className="small" style={{ color: "var(--primary)", marginTop: 6 }}>{[r.name_note, r.memory_note].filter(Boolean).join(" ")}</div>}
      {r.parts && r.parts.length > 0 ? (
        <div className="grid" style={{ marginTop: 10 }}>
          {r.parts.map((p, i) => (
            <div key={i} className="panel" style={{ padding: 14 }}>
              <div className="row"><h3>{i + 1}. {p.question}</h3><StatusPill status={p.status} /></div>
              <div className="answer-text" style={{ marginTop: 8 }}>{p.answer}</div>
              <PipelineRoute path={p.trace_path} />
            </div>))}
        </div>
      ) : (
        <>
          <div style={{ marginTop: 10 }}><Reveal text={r.answer} /></div>
          {r.candidates && r.candidates.length > 0 && (
            <div className="grid" style={{ marginTop: 10 }}>
              {r.candidates.map((c) => (
                <button key={c.jnj_id} className="starter" onClick={() => onAsk && onAsk(`Why was ${c.jnj_id} dropped from ${c.territories[0]}?`)}>
                  <b>{c.full_name}</b> <span className="muted">{c.jnj_id}, {c.city}</span><div className="small muted">{c.territories.join(", ")}</div>
                </button>))}
            </div>)}
          <PipelineRoute path={r.trace_path} />
        </>
      )}
      {technical && sources.length > 0 && (
        <div className="row" style={{ gap: 6, marginTop: 12 }}><span className="small muted">Sources:</span>{sources.map((x) => <span key={x} className="src">{x}</span>)}</div>)}
      {r.status !== "HISTORY" && r.status !== "DENIED" && (r.email_body || (r.checks || []).length > 0) && (
        <>
          <Tabs tabs={tabs} value={tab} onChange={setTab} />
          <AnimatePresence mode="wait">
            <motion.div key={tab} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
              {tab === "timeline" && <RuleTimeline checks={r.checks} />}
              {tab === "evidence" && <Evidence items={r.evidence} />}
              {tab === "agents" && <AgentRail steps={r.steps} />}
              {tab === "email" && r.email_body && <EmailDraft subject={r.email_subject} body={r.email_body} />}
              {tab === "kb" && (
                <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                  {(r.knowledge || []).map((k, i) => <li key={i}>{k.title} <span className="muted">({k.rule}, match {k.score})</span></li>)}
                  {(!r.knowledge || !r.knowledge.length) && <li className="muted">No knowledge-base rules were needed.</li>}
                </ul>)}
              {tab === "metrics" && <MetricsGrid m={m} />}
            </motion.div>
          </AnimatePresence>
          {technical && r.fact_check && r.fact_check.length > 0 && <div className="small muted" style={{ marginTop: 8 }}>Fact check: {r.fact_check.join(" | ")}</div>}
        </>
      )}
    </div>
  );
}

function MetricsGrid({ m }) {
  const items = [
    ["Groundedness", m.groundedness == null ? "–" : fmt.pct(m.groundedness)], ["Invented facts caught", m.hallucinated ? "yes, fixed" : "none"],
    ["Right rule retrieved", m.retrieval_hit == null ? "not needed" : m.retrieval_hit ? "yes" : "no"],
    ["AI calls", fmt.int(m.llm_calls)], ["Cache hits", fmt.int(m.cache_hits)],
    ["Tokens", fmt.int((m.prompt_tokens || 0) + (m.completion_tokens || 0))], ["Estimated cost", `$${(m.est_cost || 0).toFixed(4)}`],
    ["Safety-net checks", (m.safety_net_checks || []).length ? m.safety_net_checks.join(", ") : "none"],
  ];
  return (
    <div className="kpis" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))" }}>
      {items.map(([l, v]) => <div key={l} className="kpi" style={{ padding: 10 }}><div style={{ fontWeight: 650 }}>{v}</div><div className="l">{l}</div></div>)}
    </div>
  );
}

export function EmailDraft({ subject, body }) {
  const [copied, setCopied] = useState(false);
  const [text, setText] = useState(body);
  useEffect(() => setText(body), [body]);
  return (
    <div className="grid" style={{ gap: 8 }}>
      <input className="input" defaultValue={subject} aria-label="Subject" />
      <textarea className="textarea" rows={9} value={text} onChange={(e) => setText(e.target.value)} aria-label="Email body" />
      <div className="row">
        <button className="btn sm" onClick={() => { navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>
          {copied ? <Check size={14} /> : <Copy size={14} />} {copied ? "Copied" : "Copy email"}
        </button>
        <a className="btn sm" href={`mailto:?subject=${encodeURIComponent(subject || "")}&body=${encodeURIComponent(text)}`}><Mail size={14} /> Open in email</a>
      </div>
    </div>
  );
}

export function Meter({ item }) {
  return (
    <div className={`meter ${item.status}`} title={`${item.used} of ${item.limit} ${item.unit}`}>
      <div className="meter-l"><span>{item.name}</span><span className="num">{item.used}/{item.limit}</span></div>
      <div className="meter-bar"><i style={{ width: `${Math.min(100, item.pct * 100)}%` }} /></div>
    </div>
  );
}

export function Kpi({ v, l, s }) {
  return <div className="kpi"><div className="v num">{v}</div><div className="l">{l}</div>{s && <div className="s">{s}</div>}</div>;
}

export function Empty({ children }) {
  return <div className="panel muted" style={{ textAlign: "center", padding: 28 }}>{children}</div>;
}

export function Badge({ icon: Icon = ShieldCheck, children }) {
  return <span className="pill plain"><Icon size={12} /> {children}</span>;
}
export { Sparkles };
