import React, { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Activity, AlertTriangle, ArrowRight, CalendarDays, BarChart3, BookOpen, ClipboardCheck, Compass, FlaskConical, History, LayoutDashboard, LogOut,
  MessageSquare, Route, Sparkles, Upload } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, clearSession, connectEvents, fmt, session, setSite } from "../shared/api.js";
import { AgentRail, AnswerCard, Empty, Kpi, Meter, SignIn, StatusPill, bus, useEvents } from "../shared/components.jsx";
import { BulkView, ChatView, HistoryView, RecsView, RulesView, WhatIfView, useApi } from "../shared/views.jsx";
import { Count, PageHead, Skeleton, fadeUp } from "../shared/ui.jsx";
import { ThemeToggle, Toasts, toast, useChart } from "../shared/theme.jsx";
import { IntelPage } from "../shared/intel.jsx";
import { WindowCard, ZsWindowPage } from "../shared/windowui.jsx";
import { Carousel, FX, FlipCard, InView, Marquee, Molecule3D, Parallax, Preloader, Pulse, Typewriter } from "../shared/fx.jsx";
import { Menu } from "lucide-react";

setSite("zs");

const NAV = [
  ["Overview", [["home", "Command center", LayoutDashboard], ["window", "JCPM window", CalendarDays], ["ask", "Investigate", MessageSquare], ["live", "Live activity", Activity]]],
  ["Intelligence", [["intel", "Territory and HCP intel", Compass], ["whatif", "Scenarios", FlaskConical], ["recs", "Next-best HCPs", Sparkles], ["bulk", "Bulk questions", Upload]]],
  ["Quality", [["review", "Review queue", ClipboardCheck], ["rules", "Knowledge base", BookOpen], ["history", "My history", History]]],
];
const TITLES = Object.fromEntries(NAV.flatMap(([, items]) => items.map(([k, l]) => [k, l])));
const SUBTITLES = {
  window: "Day-by-day activity in the 10-day JCPM refinement window, for every TA, team and rep, with daily and window-to-date reports.",
  ask: "Ask about any customer, territory or rule. The agents trace every pipeline step and show their evidence.",
  live: "Every question from reps and analysts, as it happens, with each agent step.",
  intel: "Compare territories, explore any HCP's coverage and history, and find overlaps and conflicts.",
  whatif: "Test hypothetical adds, drops and target changes against every rule, and compare options.",
  recs: "Aligned HCPs who aren't targets yet, ranked by predicted engagement and filtered by the rules.",
  bulk: "Upload a CSV or PDF of JNJ IDs and get every answer in one file.",
  review: "Verify or correct answers. Verified answers become examples for the AI; corrections become new test cases.",
  rules: "The Q3'26 business rules and SOPs the agents read before checking.",
  history: "Your own questions, searchable by meaning.",
};

export default function App() {
  const s = session();
  if (!s) return <SignIn site="zs" title="The intelligence center for every call plan question."
    pitch="Trace any HCP through the Q3'26 pipeline in seconds, watch the agents work, and review rep questions the moment they arrive."
    phrases={["Why was this HCP dropped from my territory?", "Which rule removed it, and at which step?", "What happens if the rep adds it next quarter?"]}
    demo={<><code>cor_analyst</code> / <code>cor-demo-2026</code> (all teams)<br /><code>ns_team_member</code> / <code>ns-demo-2026</code><br /><code>imm_team_member</code> / <code>imm-demo-2026</code></>} />;
  return <Console user={s.user} />;
}

function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; }

function Console({ user }) {
  const [view, setView] = useState("home");
  const [jobs, setJobs] = useState({});
  const [unseen, setUnseen] = useState(0);
  const [online, setOnline] = useState(false);
  const [seed, setSeed] = useState(null);
  const [askSeed, setAskSeed] = useState(null);
  const usage = useApi("/api/usage", [jobs.__n]);
  const me = useApi("/api/me", []);
  useEffect(() => connectEvents((e) => {
    if (e.type === "connected") setOnline(true);
    if (e.type === "disconnected") setOnline(false);
    bus.emit(e);
    if (!e.job_id) return;
    setJobs((js) => {
      const j = js[e.job_id] || { id: e.job_id, steps: [], started: Date.now() };
      const nj = { ...j, user_id: e.user_id ?? j.user_id, user_name: e.user_name ?? j.user_name, role: e.role ?? j.role,
        question: e.question ?? j.question, kind: e.kind ?? j.kind };
      if (e.type === "step") {
        const steps = [...nj.steps]; const i = steps.findIndex((x) => x.step === e.step);
        if (i >= 0) steps[i] = { ...steps[i], ...e }; else steps.push(e);
        nj.steps = steps;
      }
      if (e.type === "job_done") { nj.done = true; nj.status = e.status; nj.summary = e.summary; nj.seconds = e.seconds; }
      return { ...js, [e.job_id]: nj, __n: (js.__n || 0) + (e.type === "job_done" ? 1 : 0) };
    });
    if (e.type === "job_started" && e.user_id !== user.user_id) {
      setUnseen((n) => n + 1);
      toast(`${e.user_name} asked: ${String(e.question || "").slice(0, 80)}`, () => setView("live"));
    }
  }), []); // eslint-disable-line
  const go = (v) => { setView(v); if (v === "live") setUnseen(0); window.scrollTo({ top: 0 }); };
  const isAnalyst = user.role === "analyst";
  const allowed = (k) => isAnalyst || !["review", "live", "home"].includes(k);
  useEffect(() => { if (!allowed(view)) setView("ask"); }, []); // eslint-disable-line
  const investigate = (q) => { setAskSeed({ q, t: Date.now() }); go("ask"); };
  const [menu, setMenu] = useState(false);
  const [kbSeed, setKbSeed] = useState("");
  const simulate = (s) => { setSeed({ ...s, t: Date.now() }); go("whatif"); };

  return (
    <div className="shell">
      <Preloader ready={!!me.data} label="Preparing your intelligence workspace" />
      <FX scroller=".main" />
      <div className="page-hex" aria-hidden />
      <aside className={`side ${menu ? "" : "collapsed"}`} aria-label="Main navigation">
        <div className="brand"><div className="brand-mark"><Route size={15} color="#0b1026" /></div>
          <div><div className="brand-name">TraceIQ</div><div className="brand-sub">Command center</div></div>
          <button className="icon-btn hamburger" style={{ marginLeft: "auto", background: "transparent", color: "#c7cde6", borderColor: "rgba(255,255,255,.15)" }}
            onClick={() => setMenu(!menu)} aria-label="Open the menu" aria-expanded={menu}><Menu size={16} /></button></div>
        {NAV.map(([group, items]) => {
          const vis = items.filter(([k]) => allowed(k));
          if (!vis.length) return null;
          return (
            <React.Fragment key={group}>
              <div className="nav-group">{group}</div>
              {vis.map(([k, l, Icon]) => (
                <button key={k} className={`nav-btn ${view === k ? "on" : ""}`} onClick={() => { go(k); setMenu(false); }} aria-current={view === k ? "page" : undefined}>
                  {view === k && <motion.span layoutId="nav-ind" className="ind" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
                  {view === k && <motion.span layoutId="nav-bar" className="bar" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
                  <Icon size={16} /> {l}{k === "live" && unseen > 0 && <span className="badge">{unseen}</span>}
                </button>))}
            </React.Fragment>);
        })}
        <div className="side-foot">
          <div style={{ color: "#fff", fontWeight: 650 }}>{user.name}</div>
          <div>{user.teams === "ALL" ? "All teams" : user.teams.join(", ")}</div>
          <div className="row" style={{ marginTop: 8, gap: 6 }}><span className="live-dot" style={online ? {} : { background: "#94a3b8", animation: "none" }} />
            {online ? "Live updates on" : "Reconnecting"}</div>
          <div className="row" style={{ marginTop: 10, gap: 8 }}>
            <ThemeToggle light />
            <button className="nav-btn" style={{ width: "auto", padding: "6px 8px" }} onClick={() => { clearSession(); location.reload(); }}><LogOut size={15} /> Sign out</button>
          </div>
        </div>
      </aside>
      <main className="main">
        <div className="topbar">
          <div><h1>{TITLES[view]}</h1>{SUBTITLES[view] && <div className="small muted">{SUBTITLES[view]}</div>}</div><span className="spacer" />
          {(usage.data?.items || []).slice(0, 2).map((it) => <Meter key={it.name} item={it} />)}
        </div>
        <motion.div key={view} className="page" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
            {view === "home" && <CommandCenter user={user} jobs={jobs} go={go} online={online} investigate={investigate} />}
            {view === "window" && <ZsWindowPage />}
            {view === "ask" && <AskPage me={me.data} initial={askSeed} />}
            {view === "live" && <LivePage jobs={jobs} me={user} />}
            {view === "intel" && <IntelPage onAsk={(d) => investigate(`Which territories is ${d.jnj_id} in, and why?`)} onSimulate={(d) => {
              const t = d.coverage.find((c) => c.territory); simulate({ jnj_id: d.jnj_id, territory: t ? t.territory : "", name: d.profile?.full_name }); }} />}
            {view === "whatif" && <WhatIfView seed={seed} />}
            {view === "recs" && <RecsView onTry={(x) => simulate(x)} />}
            {view === "bulk" && <BulkView />}
            {view === "review" && <ReviewPage />}
            {view === "rules" && <RulesView onAsk={investigate} />}
            {view === "history" && <HistoryView />}
        </motion.div>
      </main>
      <Toasts />
    </div>
  );
}

// ================================================================ command center
const AGENTS = [["Intake", "Reads the question", "Finds the customer, territory and intent, even from a doctor's name, several questions at once, or a follow-up. Structured output."],
  ["Access", "Checks who is asking", "Confirms the user's role and selling division on every request, in code, before any data is read."],
  ["Trace", "Follows the HCP", "Walks the customer through all nine pipeline tables and pinpoints where it was dropped, added or changed."],
  ["Rules", "Tests the business rules", "Retrieves the relevant rules from the knowledge base (RAG) and runs every check that could explain the change."],
  ["Quality", "Checks the evidence", "Each change must be explained by exactly one confirmed rule. Anything unclear goes to an analyst."],
  ["Response", "Writes the answer", "Writes the reply and a draft email from verified facts. A fact check blocks any invented detail."]];

function CommandCenter({ user, jobs, go, online, investigate }) {
  const c = useChart();
  const d = useApi("/api/dashboard", [jobs.__n]);
  const t = useApi("/api/trend", []);
  if (d.loading && !d.data) return <div className="grid" style={{ gap: 14 }}><Skeleton h={230} /><Skeleton h={160} /><Skeleton h={300} /></div>;
  if (d.error) return <div className="err">{d.error}</div>;
  const q = d.data.questions, p = d.data.pipeline, u = d.data.universe;
  const feed = Object.values(jobs).filter((j) => j && j.id).sort((a, b) => b.started - a.started).slice(0, 5);
  const nodes = p.funnel;
  const seg = u.by_stage;
  return (
    <div className="grid" style={{ gap: 18 }}>
      <motion.section className="hero" {...fadeUp(0)} style={{ minHeight: 360 }}>
        <div className="aurora" aria-hidden />
        <div className="hex-bg" />
        <Molecule3D />
        <Parallax depth={10}>
          <div className="row" style={{ gap: 10 }}><span className="live-dot" /><span className="small" style={{ color: "#a5f3fc", fontWeight: 650 }}>
            Q3'26 JCPM window, {online ? "live" : "reconnecting"}</span></div>
          <h1 style={{ marginTop: 10, maxWidth: "18ch" }}>{greeting()}, {user.name.split(",")[0]}.</h1>
          <Pulse />
          <p style={{ maxWidth: "52ch" }}>{fmt.int(u.records)} records across {fmt.int(u.territories)} territories and {u.teams} teams are on the final iConnect Output.{" "}
            <Typewriter phrases={["Every answer is backed by the rule that decided it.", "Reps' questions arrive here live.", "Simulate any change before the window opens."]} /></p>
        </Parallax>
        <div className="tiles">
          {[["Questions answered", q.answered, 0, "", "live"], ["Analyst hours saved", q.hours_saved, 1, " h", "review"], ["Average answer time", q.avg_seconds, 1, " s", "ask"],
            ["Questions from reps", q.from_reps, 0, "", "live"]].map(([l, v, dec, suf, to], i) => (
            <motion.button key={l} className="htile" {...fadeUp(i + 1)} onClick={() => go(to)} style={{ textAlign: "left", cursor: "pointer", color: "inherit" }}>
              <div className="v"><Count value={v} decimals={dec} suffix={suf} /></div><div className="l">{l}</div></motion.button>))}
        </div>
        <div style={{ marginTop: 18 }}><Marquee items={[`${fmt.int(u.hcps)} HCPs`, `${fmt.int(u.accounts)} accounts`, `${fmt.int(u.territories)} territories`,
          `${p.under_capacity_count} territories under capacity`, ...p.drops_by_rule.slice(0, 6).map((r) => `${r.rule}: ${fmt.int(r.count)} removed`)]} /></div>
      </motion.section>

      <WindowCard role="zs" onOpen={() => go("window")} />

      <InView>
        <div className="section-title" style={{ marginTop: 6 }}><h2>How every question is answered</h2><span>six AI agents, hover or tap a card to flip it</span></div>
        <Carousel label="The six agents">
          {AGENTS.map(([name, short, long], i) => (
            <FlipCard key={name} front={<><span className="n">{i + 1}</span><b style={{ fontFamily: "var(--display)", fontSize: 18 }}>{name}</b><span className="muted">{short}</span>
              <span className="small" style={{ color: "var(--primary)", fontWeight: 650, marginTop: "auto" }}>Flip for details</span></>}
              back={<><b style={{ fontFamily: "var(--display)", fontSize: 16 }}>{name} agent</b><span className="small" style={{ lineHeight: 1.55 }}>{long}</span></>} />))}
        </Carousel>
      </InView>

      <div className="panel">
        <div className="panel-head"><h3>Pipeline workflow</h3><span className="muted">records through the Q3'26 CPPA and JCPM process, with changes at each step</span></div>
        <div className="grid" style={{ gridTemplateColumns: "1fr auto 1fr auto 1fr auto 1fr", alignItems: "center", gap: 8 }}>
          {nodes.map((n, i) => (
            <React.Fragment key={n.stage}>
              <motion.button className="kpi" {...fadeUp(i)} style={{ textAlign: "center", cursor: "pointer" }} onClick={() => go("intel")}>
                <div className="small muted">{n.stage}</div>
                <div className="v" style={{ fontSize: 24 }}><Count value={n.records} /></div>
                <div className="small" style={{ color: "var(--ok)", fontWeight: 650 }}><Count value={n.targets} /> targets</div>
              </motion.button>
              {i < nodes.length - 1 && (() => {
                const sg = seg[i]; return (
                  <div style={{ display: "grid", justifyItems: "center", gap: 4, minWidth: 92 }}>
                    <span className="small muted">{["Input rules", "JCPM window", "Output rules"][i]}</span>
                    <ArrowRight size={18} color={c.muted} />
                    <span className="small" style={{ color: "var(--danger)", fontWeight: 650 }}>−{fmt.int(sg.dropped)}</span>
                    <span className="small" style={{ color: "var(--ok)", fontWeight: 650 }}>+{fmt.int(sg.added)}{sg.changed ? `, ${fmt.int(sg.changed)} changed` : ""}</span>
                  </div>);
              })()}
            </React.Fragment>))}
        </div>
      </div>

      <div className="kpis">
        {[["Verified correct", fmt.pct(q.verified_accuracy), `${q.reviewed} reviewed by analysts`], ["Groundedness", fmt.pct(q.groundedness), "facts backed by evidence"],
          ["Invented facts caught", q.hallucination_rate == null ? "–" : fmt.pct(q.hallucination_rate), "AI drafts the fact check fixed"],
          ["Right rule retrieved", fmt.pct(q.retrieval_hit_rate), "knowledge base hit rate"],
          ["AI calls per question", q.llm_calls_per_question == null ? "–" : q.llm_calls_per_question.toFixed(1), `cache hit rate ${fmt.pct(q.cache_hit_rate)}`],
          ["Tokens used", fmt.int(q.tokens), `est. cost $${(q.est_cost || 0).toFixed(3)}`]].map(([l, v, s], i) => (
          <motion.div key={l} {...fadeUp(i)} className="clickable" onClick={() => go("review")} role="button" tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && go("review")}><Kpi v={v} l={l} s={s} /></motion.div>))}
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div className="panel">
          <div className="panel-head"><AlertTriangle size={16} color={c.warn} /><h3>Exceptions and anomalies</h3><span className="muted">click to investigate</span></div>
          <div className="grid" style={{ gap: 8 }}>
            {d.data.exceptions.map((x, i) => (
              <motion.button key={x.key} className="exc" {...fadeUp(i)} onClick={() => go(x.go)}>
                <span><span className={`pill ${x.count ? x.tone : "ok"}`} style={{ marginRight: 8 }}>{x.count ? x.tone === "danger" ? "critical" : x.tone === "warn" ? "warning" : "info" : "clear"}</span>{x.label}</span>
                <span className="n num">{fmt.int(x.count)}</span>
              </motion.button>))}
          </div>
        </div>
        <div className="panel">
          <div className="panel-head"><h3>HCP universe</h3><span className="muted">final iConnect Output</span></div>
          <div className="grid" style={{ gridTemplateColumns: "repeat(2, 1fr)", gap: 10 }}>
            {[["HCPs", u.hcps], ["Accounts", u.accounts], ["Territories", u.territories], ["Selling teams", u.teams]].map(([l, v]) => (
              <div key={l} className="kpi" style={{ boxShadow: "none" }}><div className="v" style={{ fontSize: 22 }}><Count value={v} /></div><div className="l">{l}</div></div>))}
          </div>
          <div className="small muted" style={{ margin: "14px 0 6px" }}>Customers covered by more than one territory</div>
          {Object.entries(d.data.overlap_counts || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => {
            const max = Math.max(...Object.values(d.data.overlap_counts));
            return (
              <button key={k} className="reason" style={{ gridTemplateColumns: "190px 1fr 70px" }} onClick={() => go("intel")}>
                <span className="small">{k}</span><span className="bar"><motion.i initial={{ width: 0 }} animate={{ width: `${(v / max) * 100}%` }} transition={{ duration: 0.8 }} /></span>
                <span className="n num small">{fmt.int(v)}</span></button>);
          })}
        </div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1.2fr 1fr", gap: 16 }}>
        <div className="panel"><div className="panel-head"><h3>Territory insights</h3><span className="muted">most records removed this quarter</span></div>
          <ResponsiveContainer width="100%" height={260}><BarChart data={p.top_drop_territories} layout="vertical" margin={{ left: 20 }}>
            <CartesianGrid horizontal={false} /><XAxis type="number" fontSize={11} /><YAxis type="category" dataKey="territory" width={120} fontSize={11} />
            <Tooltip {...c.tooltip} cursor={{ fill: c.line }} /><Bar dataKey="drops" fill={c.primary} radius={[0, 6, 6, 0]} animationDuration={800} style={{ cursor: "pointer" }}
              onClick={(b) => b && investigate(`Is territory ${b.territory} under capacity?`)} /></BarChart></ResponsiveContainer>
          <div className="small muted">{p.under_capacity_count} territories are below their team's minimum number of targets.</div></div>
        <div className="panel"><div className="panel-head"><h3>Why records were removed</h3><span className="muted">all teams, Q3'26</span></div>
          <div className="row" style={{ alignItems: "center", flexWrap: "nowrap" }}>
            <ResponsiveContainer width={190} height={220}><PieChart><Pie data={p.drops_by_rule.slice(0, 8)} dataKey="count" nameKey="rule" innerRadius={56} outerRadius={92} paddingAngle={2} animationDuration={900}
              style={{ cursor: "pointer" }} onClick={() => go("rules")}>
              {p.drops_by_rule.slice(0, 8).map((_, i) => <Cell key={i} fill={c.series[i % 8]} stroke="none" />)}</Pie><Tooltip {...c.tooltip} /></PieChart></ResponsiveContainer>
            <div className="grid small" style={{ gap: 5 }}>{p.drops_by_rule.slice(0, 8).map((r, i) => (
              <div key={r.rule} className="row" style={{ gap: 6, flexWrap: "nowrap" }}><span style={{ width: 10, height: 10, borderRadius: 3, background: c.series[i % 8], flex: "none" }} />
                <span style={{ flex: 1 }}>{r.rule}</span><b className="num">{fmt.int(r.count)}</b></div>))}</div>
          </div></div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1fr 1.3fr", gap: 16 }}>
        <div className="panel"><div className="panel-head"><h3>AI investigation activity</h3><span className="muted">live</span></div>
          {feed.length === 0 && <div className="small muted">Questions appear here the moment anyone asks one.</div>}
          <div className="grid" style={{ gap: 8 }}>{feed.map((j) => (
            <motion.div key={j.id} layout className="exc" onClick={() => go("live")}>
              <span><b className="small">{j.user_name}</b>{j.role === "rep" && <span className="pill info" style={{ marginLeft: 6 }}>rep</span>}
                <div className="small muted">{String(j.question || "").slice(0, 90)}</div>
                <div className="mini-rail" style={{ marginTop: 6 }}>{["intake", "access", "cache", "trace", "rules", "quality", "response"].map((s) => {
                  const st = j.steps.find((x) => x.step === s); return <span key={s} className={st ? st.status : ""} />; })}</div></span>
              {j.done ? <StatusPill status={j.status} /> : <span className="pill ai">running</span>}
            </motion.div>))}</div></div>
        <div className="panel"><div className="panel-head"><h3>Recent investigations</h3></div>
          <table className="t"><thead><tr><th>When</th><th>Who</th><th>Question</th><th>Status</th><th>Time</th></tr></thead>
            <tbody>{d.data.recent.map((r, i) => <tr key={i} data-click onClick={() => investigate(r.question)} title="Ask this again"><td className="small">{fmt.time(r.time)}</td><td className="small">{r.user_id}</td><td>{r.question}</td>
              <td><StatusPill status={r.status} /></td><td className="num small">{fmt.secs(r.seconds)}</td></tr>)}</tbody></table>
          {!d.data.recent.length && <div className="small muted">No questions yet.</div>}</div>
      </div>

      {t.data && (
        <div className="panel"><div className="panel-head"><h3>Final iConnect Output by quarter</h3><span className="muted">records and targets</span></div>
          <ResponsiveContainer width="100%" height={220}><AreaChart data={t.data.quarters}>
            <defs><linearGradient id="cc-t" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={c.primary} stopOpacity={0.35} /><stop offset="100%" stopColor={c.primary} stopOpacity={0} /></linearGradient></defs>
            <CartesianGrid vertical={false} /><XAxis dataKey="quarter" fontSize={12} /><YAxis fontSize={11} width={60} /><Tooltip {...c.tooltip} />
            <Area dataKey="records" name="On the output" stroke={c.muted} strokeWidth={2} fillOpacity={0} animationDuration={900} />
            <Area dataKey="targets" name="Targets" stroke={c.primary} strokeWidth={2.5} fill="url(#cc-t)" animationDuration={900} /></AreaChart></ResponsiveContainer></div>)}
    </div>
  );
}

// ================================================================ investigate
function AskPage({ me, initial }) {
  const [current, setCurrent] = useState(null);
  return (
    <div className="grid cols-2" style={{ alignItems: "start" }}>
      <ChatView technical onSteps={setCurrent} initial={initial} />
      <div className="grid" style={{ position: "sticky", top: 92, gap: 14 }}>
        <div className="panel ai-card">
          <div className="panel-head"><span className="pill ai">AI</span><h3>Agents at work</h3><span className="muted">live</span></div>
          {current ? <AgentRail steps={current.steps} running={current.status === "running"} /> :
            <div className="small muted">Ask a question to watch each agent run: reading the question, checking access, tracing the pipeline, testing the rules, checking the evidence and writing the answer.</div>}
          {current?.result?.metrics && (
            <div className="small muted" style={{ marginTop: 10 }}>{current.result.metrics.llm_calls} AI calls, {current.result.metrics.cache_hits} cache hits,{" "}
              {fmt.int((current.result.metrics.prompt_tokens || 0) + (current.result.metrics.completion_tokens || 0))} tokens</div>)}
        </div>
        {me && (
          <div className="panel small">
            <h3 style={{ marginBottom: 8 }}>Running on</h3>
            <div className="grid" style={{ gap: 4 }}>
              <div>Model: {me.system.ai ? me.system.model : "no AI key, so the agents follow a fixed plan"}</div>
              <div>Data: {me.system.data}</div><div>Memory: {me.system.memory}</div>
              <div>Vector search: ChromaDB, {me.system.vectors}</div><div>LangSmith: {me.system.langsmith ? "tracing on" : "off"}</div>
            </div>
          </div>)}
      </div>
    </div>
  );
}

function LivePage({ jobs, me }) {
  const [open, setOpen] = useState(null);
  const list = Object.values(jobs).filter((j) => j && j.id).sort((a, b) => b.started - a.started);
  const detail = useApi(open ? `/api/jobs/${open}` : null, [open, jobs[open]?.done]);
  if (!list.length) return <Empty>Questions from reps and analysts appear here the moment they're asked, with each agent step as it runs.</Empty>;
  return (
    <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.25fr)", alignItems: "start" }}>
      <div className="feed">
        <AnimatePresence initial={false}>
          {list.map((j) => (
            <motion.div key={j.id} className={`feed-item ${j.role === "rep" ? "rep" : ""}`} layout initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}>
              <div className="row" style={{ gap: 8 }}>
                <b>{j.user_name}</b>{j.role === "rep" && <span className="pill info">rep site</span>}
                <span className="small muted">{new Date(j.started).toLocaleTimeString()}</span><span className="spacer" />
                {j.done ? <StatusPill status={j.status} /> : <span className="pill plain">running</span>}
              </div>
              <div>{j.question}</div>
              {j.kind === "ask" && <div className="mini-rail">{["intake", "access", "cache", "trace", "rules", "quality", "response"].map((s) => {
                const st = j.steps.find((x) => x.step === s);
                return <span key={s} className={st ? st.status : ""} title={s} />;
              })}</div>}
              {j.done && <div className="small muted" style={{ whiteSpace: "pre-wrap" }}>{(j.summary || "").slice(0, 220)}{j.seconds ? ` (${fmt.secs(j.seconds)})` : ""}</div>}
              {j.done && j.kind === "ask" && <button className="btn sm" onClick={() => setOpen(j.id)}>Open answer</button>}
            </motion.div>))}
        </AnimatePresence>
      </div>
      <div className="panel" style={{ position: "sticky", top: 84 }}>
        {!open && <div className="small muted">Open an answer to see the full trace, rules checked and the draft email. Verify it from the review queue.</div>}
        {open && detail.data?.result && <AnswerCard result={detail.data.result} technical />}
        {open && !detail.data?.result && <AgentRail steps={jobs[open]?.steps} running />}
      </div>
    </div>
  );
}

const RULES = ["ALIGNMENT_REFRESH", "FORCED_DELETE", "FORCED_INSERT", "CUSTOMER_STATUS", "SPEC_INCL", "SPEC_EXCL", "KAISER_AFFILIATION",
  "REP_DROP", "REP_ADD", "REP_TARGET_CHANGE", "SALES_DIRECTION_CHANGE", "ITCI_EXCLUSION", "INVALID_VEEVA", "CAPLYTA_HCP_TIER",
  "ONC_VSAP_REMOVAL", "IMM_DERM_MIRRORING", "UNDER_CAPACITY", "NOT_IN_ICONNECT"];

function ReviewPage() {
  const [status, setStatus] = useState("pending");
  const r = useApi(`/api/review?status=${status}`, [status]);
  useEvents((e) => { if (e.type === "job_done" || e.type === "review_updated") r.reload(); }, [status]);
  return (
    <div className="grid" style={{ gap: 12 }}>
      <div className="row"><div className="seg">{[["pending", "Pending"], ["routed", "Sent to an analyst"], ["all", "All"]].map(([k, l]) =>
        <button key={k} className={status === k ? "on" : ""} onClick={() => setStatus(k)}>{l}</button>)}</div>
        <span className="small muted">Verified answers become examples for the AI; corrections also become new test cases.</span></div>
      {(r.data?.items || []).map((x) => <ReviewItem key={x.sk + x.user_id} x={x} onDone={r.reload} />)}
      {r.data && !r.data.items.length && <Empty>Nothing to review here.</Empty>}
    </div>
  );
}

function ReviewItem({ x, onDone }) {
  const [mode, setMode] = useState(null); const [text, setText] = useState(x.answer || ""); const [rule, setRule] = useState((x.rules || [])[0] || "");
  const [note, setNote] = useState("");
  const send = async (verdict) => {
    await api("/api/review", { method: "POST", body: { user_id: x.user_id, sk: x.sk, verdict, note, corrected_answer: verdict === "Corrected" ? text : "", expected_rule: rule } });
    onDone();
  };
  return (
    <div className="panel">
      <div className="row" style={{ gap: 8 }}><b>{x.question}</b><span className="spacer" /><StatusPill status={x.status} />
        <span className="pill plain">{x.review}</span></div>
      <div className="small muted">{x.user_name}{x.role === "rep" ? " (rep site)" : ""}, {fmt.time(x.time)}, confidence {x.confidence}, written by {x.written_by}</div>
      {mode !== "correct" && <div className="answer-text" style={{ marginTop: 8, fontSize: 13.5 }}>{x.answer}</div>}
      {mode === "correct" && (
        <div className="grid" style={{ gap: 8, marginTop: 8 }}>
          <textarea className="textarea" rows={6} value={text} onChange={(e) => setText(e.target.value)} aria-label="Corrected answer" />
          <div className="row"><label className="field" style={{ minWidth: 260 }}>Correct rule<select className="select" value={rule} onChange={(e) => setRule(e.target.value)}>
            <option value="">Not sure</option>{RULES.map((r) => <option key={r}>{r}</option>)}</select></label>
            <label className="field" style={{ flex: 1 }}>Note<input className="input" value={note} onChange={(e) => setNote(e.target.value)} /></label></div>
        </div>)}
      {x.review === "Pending" && (
        <div className="row" style={{ marginTop: 10 }}>
          {mode !== "correct" ? <>
            <button className="btn primary sm" onClick={() => send("Verified")}>Mark verified</button>
            <button className="btn sm" onClick={() => setMode("correct")}>Correct it</button></> : <>
            <button className="btn primary sm" onClick={() => send("Corrected")}>Save correction</button>
            <button className="btn ghost sm" onClick={() => setMode(null)}>Cancel</button></>}
        </div>)}
    </div>
  );
}
