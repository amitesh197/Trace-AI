import React, { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, CalendarDays, CheckCircle2, ChevronRight, Download, FileText, FlaskConical, HelpCircle, Home, LogOut, MessageSquare,
  MinusCircle, PlusCircle, Route, Search, Sparkles, Target, TrendingUp, UserMinus, UserPlus, Users, X, XCircle, AlertTriangle } from "lucide-react";
import { api, clearSession, connectEvents, download, fmt, session, setSite } from "../shared/api.js";
import { SignIn, bus } from "../shared/components.jsx";
import { ChatView, CustomerPicker, HistoryView, WhatIfView, useApi } from "../shared/views.jsx";
import { Count, Drawer, PageHead, Ring, Skeleton, fadeUp, initials } from "../shared/ui.jsx";
import { AdvisorView } from "../shared/advisor.jsx";
import { RepWindowPage, WindowCard } from "../shared/windowui.jsx";
import { Overlaps, HcpProfile } from "../shared/intel.jsx";
import { ThemeToggle, useChart } from "../shared/theme.jsx";
import { FX, InView, Marquee, Molecule3D, Parallax, Preloader, Pulse, Typewriter } from "../shared/fx.jsx";
import { Menu } from "lucide-react";
import { Tabs } from "../shared/components.jsx";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

setSite("rep");

const NAV = [["home", "My plan", Home], ["window", "JCPM window", CalendarDays], ["hcps", "My HCPs", Users], ["ask", "Ask", MessageSquare], ["plan", "Plan next quarter", Target], ["reports", "Reports", FileText]];
const PLAIN = { ALIGNMENT_REFRESH: "Not aligned this quarter", CUSTOMER_STATUS: "Inactive, retired or deceased", SPEC_INCL: "Specialty not on the team list",
  SPEC_EXCL: "Specialty excluded for the team", KAISER_AFFILIATION: "Kaiser affiliation", REP_DROP: "Dropped by a rep in the window",
  ITCI_EXCLUSION: "On the ITCI exclusion list", INVALID_VEEVA: "No valid Veeva ID", CAPLYTA_HCP_TIER: "Kept by the other Caplyta team",
  ONC_VSAP_REMOVAL: "Territory is a VSAP", FORCED_DELETE: "Removed on request", UNEXPLAINED: "Other" };

export default function App() {
  const s = session();
  if (!s) return <SignIn site="rep" title="Know why every doctor is on your plan."
    pitch="Ask about any HCP in your division and get the answer in about a minute. Test next quarter's changes before the JCPM window opens."
    phrases={["Why did Dr. Smith leave my plan?", "Who should I add next quarter?", "What happens if I drop this HCP?"]}
    demo={<><code>rep_106nr</code> / <code>rep-demo-2026</code> (106-NR)<br /><code>rep_200sd</code> / <code>rep-demo-2026</code> (200-SD)<br /><code>rep_250su</code> / <code>rep-demo-2026</code> (250-SU)</>} />;
  return <Portal user={s.user} />;
}

function Portal({ user }) {
  const [view, setView] = useState("home");
  const [question, setQuestion] = useState(null);
  const [planTerr, setPlanTerr] = useState(null);
  const [planChanges, setPlanChanges] = useState(null);
  const [hcpTerr, setHcpTerr] = useState(null);
  useEffect(() => connectEvents((e) => bus.emit(e)), []);
  const [menu, setMenu] = useState(false);
  const [booted, setBooted] = useState(false);
  useEffect(() => { const t = setTimeout(() => setBooted(true), 400); return () => clearTimeout(t); }, []);
  const askAbout = (q) => { setQuestion({ q, t: Date.now() }); setView("ask"); window.scrollTo({ top: 0 }); };
  const planFor = (t, changes) => { setPlanTerr(t); setPlanChanges(changes || null); setView("plan"); window.scrollTo({ top: 0 }); };
  const [hcpTab, setHcpTab] = useState("advice");
  const hcpsFor = (t, tab) => { setHcpTerr(t); setHcpTab(tab || "advice"); setView("hcps"); window.scrollTo({ top: 0 }); };
  return (
    <div style={{ minHeight: "100%", display: "flex", flexDirection: "column" }}>
      <Preloader ready={booted} label="Opening your territory assistant" />
      <FX />
      <div className="page-hex" aria-hidden />
      <header className="rep-top">
        <div className="brand" style={{ padding: 0 }}><div className="brand-mark"><Route size={15} color="#0b192c" /></div>
          <div><div className="brand-name" style={{ color: "var(--ink)" }}>TraceIQ</div><div className="brand-sub" style={{ color: "var(--muted)" }}>for {user.teams.join(", ")}</div></div></div>
        <button className="icon-btn hamburger" onClick={() => setMenu(!menu)} aria-label="Open the menu" aria-expanded={menu}><Menu size={16} /></button>
        <nav className={`rep-nav ${menu ? "" : "closed"}`} aria-label="Main navigation">{NAV.map(([k, l, Icon]) => (
          <button key={k} className={view === k ? "on" : ""} onClick={() => { setView(k); setMenu(false); }} aria-current={view === k ? "page" : undefined}>
            {view === k && <motion.span layoutId="rep-ind" className="ind" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
            <Icon size={15} style={{ verticalAlign: -2, marginRight: 6 }} />{l}</button>))}</nav>
        <span className="spacer" />
        <span className="small muted">{user.name}</span>
        <ThemeToggle />
        <button className="btn ghost sm" onClick={() => { clearSession(); location.reload(); }}><LogOut size={14} /> Sign out</button>
      </header>
        <motion.div key={view} className="rep-page" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
          {view === "home" && <RepHome user={user} go={(v) => { setView(v); window.scrollTo({ top: 0 }); }} askAbout={askAbout} planFor={planFor} hcpsFor={hcpsFor} />}
          {view === "window" && <RepWindowPage onAsk={askAbout} />}
          {view === "hcps" && <HcpsPage initial={hcpTerr} planFor={planFor} askAbout={askAbout} tab={hcpTab} />}
          {view === "ask" && <AskPage initial={question} planFor={planFor} />}
          {view === "plan" && <PlanWizard key={`${planTerr}-${planChanges ? planChanges.length : 0}`} initialTerritory={planTerr} initialChanges={planChanges} />}
          {view === "reports" && <Reports />}
        </motion.div>
    </div>
  );
}

// ================================================================ home
function RepHome({ user, go, askAbout, planFor, hcpsFor }) {
  const c = useChart();
  const d = useApi("/api/dashboard", []);
  const trend = useApi("/api/trend", []);
  const terr = useApi("/api/plan/territories", []);
  const [reason, setReason] = useState(null);
  const [territory, setTerritory] = useState(null);
  const [filter, setFilter] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [guide, setGuide] = useState(() => sessionStorage.getItem("tq_guide_off") !== "1");
  if (d.loading) return <div className="grid" style={{ gap: 14 }}><Skeleton h={220} /><Skeleton h={120} /><Skeleton h={260} /></div>;
  if (d.error) return <div className="err">{d.error}</div>;
  const h = d.data.headline, reasons = d.data.drops_by_reason.filter((r) => r.rule !== "UNEXPLAINED");
  const maxR = Math.max(1, ...reasons.map((r) => r.count));
  const list = (terr.data?.territories || []).filter((t) => !filter || `${t.territory} ${t.name}`.toLowerCase().includes(filter.toLowerCase()));
  const shown = showAll ? list : list.slice(0, 12);
  const team = user.teams.join(", ");
  return (
    <div className="grid" style={{ gap: 0 }}>
      <FocusTerritory list={terr.data?.territories || []} askAbout={askAbout} hcpsFor={hcpsFor} planFor={planFor} go={go} />
      <div className="section-title" style={{ marginTop: 34 }}><h2>Across your division</h2><span>{team}, all territories</span></div>
      <motion.section className="hero" {...fadeUp(0)} style={{ padding: "26px 30px" }}>
        <div className="aurora" aria-hidden />
        <div className="small" style={{ color: "#a5f3fc", fontWeight: 650 }}>Q3'26 call plan, {team}</div>
        <h1 style={{ marginTop: 6, fontSize: 26 }}>Your division at a glance</h1>
        <p>Every number below is clickable. Pick a reason or a territory to see the doctors behind it, then click a doctor for the full explanation.</p>
        <div className="tiles">
          {[[Users, "#22d3ee", h.in_plan, "HCPs and accounts on your plan"], [Target, "#34d399", h.targets, "of them are targets"],
            [UserMinus, "#fb7185", h.dropped, "records removed this quarter"], [UserPlus, "#a3e635", h.added, "records added this quarter"]].map(([Icon, c, v, l], i) => (
            <motion.div key={l} className="htile" {...fadeUp(i + 1)}>
              <div className="ic" style={{ background: `${c}22` }}><Icon size={17} color={c} /></div>
              <div className="v"><Count value={v} /></div><div className="l">{l}</div>
            </motion.div>))}
        </div>
      </motion.section>

      {guide && (
        <motion.div className="guide" style={{ marginTop: 18 }} {...fadeUp(2)}>
          {[["Explore", "Click a reason or a territory below to see which doctors changed."],
            ["Understand", "Click any doctor to get the full explanation, with the rule and a draft email."],
            ["Plan ahead", "Use Plan next quarter to see who to add and test changes before the window."]].map(([t, x], i) => (
            <div key={t} className="gstep"><div className="n">{i + 1}</div><div><b>{t}</b><div className="small muted" style={{ marginTop: 2 }}>{x}</div></div></div>))}
          <button className="btn ghost sm" style={{ justifySelf: "start" }} onClick={() => { sessionStorage.setItem("tq_guide_off", "1"); setGuide(false); }}>Got it, hide tips</button>
        </motion.div>)}

      <div className="section-title"><h2>Quick actions</h2></div>
      <div className="actions">
        {[[Users, "Review my HCPs", "Add, keep or drop advice for every HCP, from three quarters of history.", () => go("hcps")],
          [MessageSquare, "Ask about a doctor", "Type a name or ID and get the reason in plain English.", () => go("ask")],
          [FlaskConical, "Test a change", "Find out if an add or drop will survive before the window opens.", () => go("plan")],
          [Download, "Download my report", "Your division's plan summary as PDF or Excel.", () => go("reports")]].map(([Icon, t, x, fn], i) => (
          <motion.button key={t} className="action-card" onClick={fn} {...fadeUp(i)}>
            <div className="ic"><Icon size={20} /></div><b>{t}</b><span>{x}</span><span className="go">Open <ArrowRight size={13} style={{ verticalAlign: -2 }} /></span>
          </motion.button>))}
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1.25fr 1fr", gap: 18, marginTop: 8 }}>
        <div>
          <div className="section-title"><h2>Why doctors left your plan</h2><span>click a reason</span></div>
          <div className="panel reasons">
            {reasons.map((r, i) => (
              <motion.button key={r.rule} className="reason" onClick={() => setReason(r)} {...fadeUp(i)}>
                <span>{PLAIN[r.rule] || r.reason}</span>
                <span className="bar"><motion.i initial={{ width: 0 }} animate={{ width: `${(r.count / maxR) * 100}%` }} transition={{ duration: 0.9, delay: 0.05 * i }} /></span>
                <span className="n num">{fmt.int(r.count)}</span>
              </motion.button>))}
          </div>
        </div>
        <div>
          <div className="section-title"><h2>From iConnect to your final plan</h2></div>
          <div className="panel" style={{ display: "grid", gap: 14 }}>
            {d.data.funnel.map((f, i) => {
              const max = d.data.funnel[0].records || 1;
              return (
                <div key={f.stage}>
                  <div className="row" style={{ justifyContent: "space-between" }}><b className="small">{f.stage}</b>
                    <span className="small muted num">{fmt.int(f.records)} records, {fmt.int(f.targets)} targets</span></div>
                  <div style={{ height: 14, background: "var(--surface-3)", borderRadius: 7, marginTop: 6, overflow: "hidden", position: "relative" }}>
                    <motion.div initial={{ width: 0 }} animate={{ width: `${(f.records / max) * 100}%` }} transition={{ duration: 1, delay: 0.1 * i }}
                      style={{ position: "absolute", inset: 0, right: "auto", background: "var(--line-2)", borderRadius: 7 }} />
                    <motion.div initial={{ width: 0 }} animate={{ width: `${(f.targets / max) * 100}%` }} transition={{ duration: 1, delay: 0.1 * i + 0.2 }}
                      style={{ position: "absolute", inset: 0, right: "auto", background: "linear-gradient(90deg, var(--primary), var(--cyan))", borderRadius: 7 }} />
                  </div>
                </div>);
            })}
            <div className="small muted">Coloured: targets. Grey: all records.</div>
          </div>
        </div>
      </div>

      <div className="section-title"><h2>Your plan over the last three quarters</h2><span>final iConnect Output</span></div>
      <div className="panel">
        {trend.data ? (
          <ResponsiveContainer width="100%" height={190}><AreaChart data={trend.data.quarters}>
            <defs><linearGradient id="rt" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={c.primary} stopOpacity={0.35} /><stop offset="100%" stopColor={c.primary} stopOpacity={0} /></linearGradient>
              <linearGradient id="rr" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={c.muted} stopOpacity={0.25} /><stop offset="100%" stopColor={c.muted} stopOpacity={0} /></linearGradient></defs>
            <CartesianGrid vertical={false} /><XAxis dataKey="quarter" fontSize={12} /><YAxis fontSize={11} width={48} /><Tooltip {...c.tooltip} />
            <Area dataKey="records" name="On plan" stroke={c.muted} strokeWidth={2} fill="url(#rr)" animationDuration={900} />
            <Area dataKey="targets" name="Targets" stroke={c.primary} strokeWidth={2.5} fill="url(#rt)" animationDuration={900} /></AreaChart></ResponsiveContainer>) : <Skeleton h={190} />}
      </div>

      <div className="section-title"><h2>Your territories</h2><span>{list.length} territories, click one for details</span><span className="spacer" />
        <div style={{ position: "relative", width: 260 }}><Search size={14} className="muted" style={{ position: "absolute", left: 10, top: 11 }} />
          <input className="input" style={{ paddingLeft: 30 }} placeholder="Find a territory" value={filter} onChange={(e) => setFilter(e.target.value)} /></div></div>
      <div className="tgrid">
        {shown.map((t, i) => (
          <motion.button key={t.territory} className="tcard" onClick={() => setTerritory(t)} {...fadeUp(Math.min(i, 10))}>
            <div className="top"><span className="id">{t.territory}</span>{t.under_capacity && <span className="pill warn">under capacity</span>}</div>
            <div className="nm">{t.name}</div>
            <div className="nums"><span><b className="num">{t.targets}</b>targets</span><span><b className="num">{t.records}</b>on plan</span>
              <span><b className="num" style={{ color: "var(--drop)" }}>{t.dropped}</b>removed</span></div>
          </motion.button>))}
      </div>
      {list.length > 12 && <button className="btn" style={{ marginTop: 12, justifySelf: "start" }} onClick={() => setShowAll(!showAll)}>{showAll ? "Show fewer" : `Show all ${list.length}`}</button>}

      <ReasonDrawer reason={reason} onClose={() => setReason(null)} askAbout={askAbout} />
      <TerritoryDrawer t={territory} onClose={() => setTerritory(null)} askAbout={askAbout} planFor={planFor} hcpsFor={hcpsFor} />
    </div>
  );
}

function People({ rows, askAbout, empty }) {
  if (!rows) return <Skeleton h={180} />;
  if (!rows.length) return <div className="muted small">{empty}</div>;
  return rows.map((r) => (
    <motion.button key={r.jnj_id + r.territory + r.rule} className="person"
      onClick={() => askAbout(r.action === "ADD" ? `Why is ${r.jnj_id} in ${r.territory}?` : r.action === "UPDATE"
        ? `What changed for ${r.jnj_id} in ${r.territory}?` : `Why was ${r.jnj_id} dropped from ${r.territory}?`)}>
      <div className="avatar">{initials(r.name)}</div>
      <div><b>{r.name || r.jnj_id}</b><div className="small muted">{r.jnj_id}, {r.territory}{r.city ? `, ${r.city}` : ""}</div></div>
      <span className="small" style={{ color: "var(--accent)", fontWeight: 600 }}>Explain <ChevronRight size={13} style={{ verticalAlign: -2 }} /></span>
    </motion.button>));
}

function ReasonDrawer({ reason, onClose, askAbout }) {
  const r = useApi(reason ? `/api/plan/changes?rule=${reason.rule}&limit=60` : null, [reason?.rule]);
  return (
    <Drawer open={!!reason} onClose={onClose} title={reason ? PLAIN[reason.rule] || reason.reason : ""}
      subtitle={reason ? `${fmt.int(reason.count)} records in your division. Click a doctor for the full explanation.` : ""}>
      <People rows={r.data?.rows} askAbout={(q) => { onClose(); askAbout(q); }} empty="No doctors for this reason." />
      {r.data && r.data.total > r.data.rows.length && <div className="small muted">Showing the first {r.data.rows.length} of {fmt.int(r.data.total)}.</div>}
    </Drawer>
  );
}

function TerritoryDrawer({ t, onClose, askAbout, planFor, hcpsFor }) {
  const [tab, setTab] = useState("DROP");
  const r = useApi(t ? `/api/plan/changes?territory=${t.territory}&action=${tab}&limit=80` : null, [t?.territory, tab]);
  return (
    <Drawer open={!!t} onClose={onClose} title={t ? `${t.territory}` : ""} subtitle={t ? t.name : ""}>
      {t && (<>
        <div className="grid" style={{ gridTemplateColumns: "repeat(3, 1fr)", gap: 10 }}>
          {[["Targets", t.targets, "var(--keep)"], ["On plan", t.records, "var(--ink)"], ["Removed", t.dropped, "var(--drop)"]].map(([l, v, c]) => (
            <div key={l} className="kpi" style={{ padding: 12 }}><div className="v num" style={{ color: c, fontSize: 24 }}><Count value={v} /></div><div className="l">{l}</div></div>))}
        </div>
        {t.capacity != null && (
          <div className="panel" style={{ padding: 12 }}>
            <div className="row" style={{ justifyContent: "space-between" }}><b className="small">Targets vs. minimum of {t.capacity}</b>
              {t.under_capacity ? <span className="pill warn">under capacity</span> : <span className="pill ok">meets minimum</span>}</div>
            <div className="meter-bar" style={{ marginTop: 8, height: 10 }}><i style={{ width: `${Math.min(100, (t.targets / t.capacity) * 100)}%`, background: t.under_capacity ? "var(--warn)" : "var(--keep)" }} /></div>
          </div>)}
        <div className="row">
          <button className="btn primary sm" onClick={() => { onClose(); planFor(t.territory); }}><Sparkles size={14} /> See who to add here</button>
          {hcpsFor && <button className="btn sm" onClick={() => { onClose(); hcpsFor(t.territory); }}><Users size={14} /> Advice for every HCP</button>}
          {t.capacity != null && <button className="btn sm" onClick={() => { onClose(); askAbout(`Is territory ${t.territory} under capacity?`); }}>Explain capacity</button>}
        </div>
        <div className="seg" style={{ justifySelf: "start" }}>
          {[["DROP", "Removed"], ["ADD", "Added"], ["UPDATE", "Changed"]].map(([k, l]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}
        </div>
        <People rows={r.data?.rows} askAbout={(q) => { onClose(); askAbout(q); }} empty="Nothing here this quarter." />
      </>)}
    </Drawer>
  );
}

// ================================================================ ask
function AskPage({ initial, planFor }) {
  return (
    <div>
      <PageHead title="Ask about any doctor">Use a doctor's name or an 8-digit ID. You can ask follow-ups, or several questions at once.</PageHead>
      <ChatView technical={false} initial={initial} placeholder="e.g. Why was Dr. Smith dropped from my plan?"
        followUps={(r) => [
          r.intake?.jnj_id && { label: "Is this doctor anywhere else on my plan?", q: `Which territories is ${r.intake.jnj_id} in?` },
          r.intake?.territory && { label: "Who should I add here instead?", run: () => planFor(r.intake.territory) },
          r.intake?.territory && { label: "Is this territory under capacity?", q: `Is territory ${r.intake.territory} under capacity?` },
        ].filter(Boolean)} />
    </div>
  );
}

// ================================================================ plan next quarter (guided)
function PlanWizard({ initialTerritory, initialChanges }) {
  const [step, setStep] = useState(initialTerritory ? 2 : 1);
  const [territory, setTerritory] = useState(initialTerritory || "");
  const [changes, setChanges] = useState(initialChanges || []);
  const [result, setResult] = useState(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const terr = useApi("/api/plan/territories", []);
  const recs = useApi(territory ? `/api/recommendations?territory=${territory}&n=8` : null, [territory]);
  const [filter, setFilter] = useState("");
  const toggle = (x) => setChanges((c) => (c.some((y) => y.jnj_id === x.jnj_id && y.action === x.action) ? c.filter((y) => !(y.jnj_id === x.jnj_id && y.action === x.action)) : [...c, x]));
  const has = (j) => changes.some((c) => c.jnj_id === j && c.action === "add");
  const check = async () => {
    setBusy(true); setErr("");
    try { setResult(await api("/api/whatif", { method: "POST", body: { scenarios: [{ name: "My changes", actions: changes.map((c) => ({ action: c.action, jnj_id: c.jnj_id, territory })) }] } })); setStep(3); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const body = { scenarios: [{ name: "My changes", actions: changes.map((c) => ({ action: c.action, jnj_id: c.jnj_id, territory })) }] };
  if (advanced) return (<div><button className="btn ghost sm" onClick={() => setAdvanced(false)}>Back to the guided planner</button><div style={{ height: 12 }} /><WhatIfView technical={false} /></div>);
  const list = (terr.data?.territories || []).filter((t) => !filter || `${t.territory} ${t.name}`.toLowerCase().includes(filter.toLowerCase())).slice(0, 24);
  return (
    <div>
      <PageHead title="Plan next quarter">Pick a territory, choose who to add or drop, and see what will happen before the JCPM window opens.</PageHead>
      <div className="wizard">
        {["Choose a territory", "Pick doctors", "See what will happen"].map((l, i) => (
          <React.Fragment key={l}>{i > 0 && <div className="wline" />}
            <button className={`wstep ${step === i + 1 ? "on" : ""} ${step > i + 1 ? "done" : ""}`} style={{ border: 0, background: "none", cursor: i + 1 <= step ? "pointer" : "default" }}
              onClick={() => i + 1 < step && setStep(i + 1)}><span className="n">{step > i + 1 ? <CheckCircle2 size={15} /> : i + 1}</span>{l}</button></React.Fragment>))}
      </div>

      {step === 1 && (
        <div className="grid" style={{ gap: 12 }}>
          <div style={{ position: "relative", maxWidth: 360 }}><Search size={14} className="muted" style={{ position: "absolute", left: 10, top: 11 }} />
            <input className="input" style={{ paddingLeft: 30 }} placeholder="Find a territory" value={filter} onChange={(e) => setFilter(e.target.value)} autoFocus /></div>
          <div className="tgrid">{list.map((t, i) => (
            <motion.button key={t.territory} className="tcard" onClick={() => { setTerritory(t.territory); setChanges([]); setResult(null); setStep(2); }} {...fadeUp(Math.min(i, 10))}>
              <div className="top"><span className="id">{t.territory}</span>{t.under_capacity && <span className="pill warn">under capacity</span>}</div>
              <div className="nm">{t.name}</div><div className="nums"><span><b className="num">{t.targets}</b>targets</span><span><b className="num">{t.records}</b>on plan</span></div>
            </motion.button>))}</div>
        </div>)}

      {step === 2 && (
        <div className="grid" style={{ gridTemplateColumns: "minmax(0,1.6fr) minmax(280px,1fr)", gap: 18, alignItems: "start" }}>
          <div className="grid" style={{ gap: 10 }}>
            <div className="row"><h2>Recommended for {territory}</h2><span className="small muted">ranked by predicted engagement, already rule-checked</span></div>
            {recs.loading && [1, 2, 3].map((i) => <Skeleton key={i} h={86} />)}
            {(recs.data?.recommendations || []).map((r, i) => (
              <motion.div key={r.jnj_id} className={`pick ${has(r.jnj_id) ? "sel" : ""}`} {...fadeUp(i)}>
                <Ring value={r.score} />
                <div><b>{r.name}</b> <span className="small muted">{r.jnj_id}, {r.specialty}{r.city ? `, ${r.city}` : ""}</span>
                  <div className="small" style={{ marginTop: 4, color: "var(--ink-2)" }}>{r.ai_reason || r.reason}</div>
                  {(r.notes || []).map((n) => <div key={n} className="small" style={{ color: "var(--warn)", marginTop: 2 }}><AlertTriangle size={12} style={{ verticalAlign: -2 }} /> {n}</div>)}</div>
                <button className={`btn sm ${has(r.jnj_id) ? "" : "primary"}`} onClick={() => toggle({ action: "add", jnj_id: r.jnj_id, name: r.name })}>
                  {has(r.jnj_id) ? <><MinusCircle size={14} /> Remove</> : <><PlusCircle size={14} /> Add</>}</button>
              </motion.div>))}
          </div>
          <div className="panel" style={{ position: "sticky", top: 84, display: "grid", gap: 12 }}>
            <h3>Your changes for {territory}</h3>
            {changes.length === 0 && <div className="small muted">Add doctors from the list, or search any doctor below to add or drop them.</div>}
            <AnimatePresence>{changes.map((c) => (
              <motion.div key={c.action + c.jnj_id} className="row" style={{ gap: 8 }} initial={{ opacity: 0, x: 10 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}>
                <span className={`pill ${c.action === "drop" ? "drop" : "ok"}`}>{{ add: "Add", drop: "Drop", target: "Make target", untarget: "Make non-target" }[c.action]}</span>
                <span style={{ flex: 1 }}>{c.name || c.jnj_id}</span>
                <button className="btn ghost sm" aria-label="Remove" onClick={() => toggle(c)}><X size={14} /></button>
              </motion.div>))}</AnimatePresence>
            <div className="divider" style={{ margin: "4px 0" }} />
            <div className="small muted">Any other doctor</div>
            <CustomerPicker team={territory.slice(0, 6)} onPick={(p) => toggle({ action: (p.territories || []).includes(territory) ? "drop" : "add", jnj_id: p.jnj_id, name: p.full_name })} />
            <button className="btn primary" disabled={!changes.length || busy} onClick={check}><FlaskConical size={15} /> {busy ? "Checking every rule" : "See what will happen"}</button>
            {err && <div className="err">{err}</div>}
            <button className="btn ghost sm" onClick={() => setAdvanced(true)}>Compare several options side by side</button>
          </div>
        </div>)}

      {step === 3 && result && <PlanResult result={result.scenarios[0]} territory={territory} body={body} back={() => setStep(2)} />}
    </div>
  );
}

function PlanResult({ result, territory, body, back }) {
  const tone = { applied: ["ok", CheckCircle2, "var(--keep)", "Will go through"], removed: ["bad", XCircle, "var(--drop)", "Will be removed"],
    undone: ["warn", AlertTriangle, "var(--warn)", "Will be undone"] };
  const mine = result.territories.find((t) => t.territory === territory);
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="grid" style={{ gridTemplateColumns: "repeat(3, 1fr)", gap: 12 }}>
        {[["Will go through", result.summary.applied, "var(--keep)"], ["Will be removed by a rule", result.summary.removed, "var(--drop)"],
          ["Other territories affected", result.summary.other_territories_affected, "var(--warn)"]].map(([l, v, c], i) => (
          <motion.div key={l} className="kpi" {...fadeUp(i)}><div className="v" style={{ color: c }}><Count value={v} /></div><div className="l">{l}</div></motion.div>))}
      </div>
      {mine && (
        <motion.div className="panel row" {...fadeUp(1)} style={{ gap: 18 }}>
          <TrendingUp size={22} color="var(--accent)" />
          <div><b>{territory} targets: {mine.targets_before} → {mine.targets_after}</b>
            <div className="small muted">{mine.capacity != null ? (mine.under_capacity_after ? `Below the minimum of ${mine.capacity}` : `Meets the minimum of ${mine.capacity}`) : "No minimum applies to this team"}</div></div>
        </motion.div>)}
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))", gap: 12 }}>
        {result.actions.map((a, i) => {
          const [cls, Icon, color, label] = tone[a.outcome];
          return (
            <motion.div key={i} className={`result-card ${cls}`} {...fadeUp(i)}>
              <div className="row" style={{ gap: 12 }}><div className="big-ic"><Icon size={22} color={color} /></div>
                <div><div className="small" style={{ color, fontWeight: 700 }}>{label}</div><b>{a.action === "add" ? "Add" : a.action === "drop" ? "Drop" : "Change"} {a.name || a.jnj_id}</b></div></div>
              <div className="small" style={{ color: "var(--ink-2)" }}>{a.reason}</div>
              {(a.warnings || []).map((w, k) => <div key={k} className="small" style={{ color: "var(--warn)" }}>Next quarter: {w.text}</div>)}
            </motion.div>);
        })}
      </div>
      {result.effects.length > 0 && (
        <div className="panel"><h3>Other reps this would affect</h3>
          {result.effects.map((e, i) => <div key={i} className="row small" style={{ marginTop: 8 }}><Users size={14} color="var(--warn)" />
            {e.name || e.jnj_id} would be {e.change} {e.label}, because of the {e.because}.</div>)}</div>)}
      <div className="row">
        <button className="btn" onClick={back}>Change my picks</button>
        <button className="btn primary" onClick={() => download("/api/whatif/report?format=pdf", "traceiq_next_quarter_plan.pdf", { method: "POST", body })}><Download size={15} /> Download PDF</button>
        <button className="btn" onClick={() => download("/api/whatif/report?format=xlsx", "traceiq_next_quarter_plan.xlsx", { method: "POST", body })}><Download size={15} /> Excel</button>
      </div>
    </div>
  );
}

// ================================================================ reports
function Reports() {
  const [territory, setTerritory] = useState("");
  const terr = useApi("/api/plan/territories", []);
  useEffect(() => { if (!territory && terr.data?.territories?.length) setTerritory(terr.data.territories[0].territory); }, [terr.data]);
  const cards = [
    [FileText, "Plan summary", "Your division's Q3'26 plan: the funnel, why records were removed, the territories with the most changes and capacity.",
      [["PDF", () => download("/api/report/plan?format=pdf", "traceiq_plan_summary.pdf")], ["Excel", () => download("/api/report/plan?format=xlsx", "traceiq_plan_summary.xlsx")]]],
    [Sparkles, "Who to add next", "The recommended doctors for one territory, with scores and reasons.",
      [["PDF", () => download(`/api/recommendations/report?territory=${territory}&format=pdf`, `next_best_hcps_${territory}.pdf`)],
       ["Excel", () => download(`/api/recommendations/report?territory=${territory}&format=xlsx`, `next_best_hcps_${territory}.xlsx`)]], true],
  ];
  return (
    <div>
      <PageHead title="Reports">Download your plan to keep, share or prepare for next quarter.</PageHead>
      <div className="grid" style={{ gridTemplateColumns: "repeat(2, minmax(0,1fr))", gap: 14 }}>
        {cards.map(([Icon, t, x, btns, needsTerr], i) => (
          <motion.div key={t} className="action-card" style={{ cursor: "default" }} {...fadeUp(i)}>
            <div className="ic"><Icon size={20} /></div><b>{t}</b><span>{x}</span>
            {needsTerr && <select className="select" value={territory} onChange={(e) => setTerritory(e.target.value)}>
              {(terr.data?.territories || []).map((t2) => <option key={t2.territory} value={t2.territory}>{t2.territory} — {t2.name}</option>)}</select>}
            <div className="row">{btns.map(([l, fn]) => <button key={l} className={`btn sm ${l === "PDF" ? "primary" : ""}`} onClick={fn}><Download size={14} /> {l}</button>)}</div>
          </motion.div>))}
      </div>
      <div className="section-title"><h2>Your questions</h2></div>
      <HistoryView />
    </div>
  );
}

// ================================================================ my HCPs (advisor)
function HcpsPage({ initial, planFor, askAbout, tab: tab0 }) {
  const terr = useApi("/api/plan/territories", []);
  const list = terr.data?.territories || [];
  const [tab, setTab] = useState(tab0 || "advice");
  const [shared, setShared] = useState(null);
  const focus = initial || sessionStorage.getItem("tq_focus") || (list[0] && list[0].territory);
  return (
    <div>
      <PageHead title="My HCPs">Advice for every HCP in your territory from three quarters of history, and the HCPs you share with other reps.</PageHead>
      <Tabs tabs={[["advice", "Advice for next quarter"], ["shared", "Shared with other reps"]]} value={tab} onChange={setTab} />
      {tab === "shared" && focus && (shared
        ? <div className="grid" style={{ gap: 12 }}><button className="btn ghost sm" style={{ justifySelf: "start" }} onClick={() => setShared(null)}>Back to shared HCPs</button>
            <HcpProfile jnjId={shared.jnj_id} compact onAsk={(d) => askAbout(`Why is ${d.jnj_id} in ${focus}?`)} /></div>
        : <><div className="small muted" style={{ marginBottom: 10 }}>HCPs in {focus} who are also on another territory's plan. A change here can affect another rep, for example through the Caplyta tier rule.</div>
            <Overlaps territory={focus} onOpen={setShared} /></>)}
      {tab === "advice" && <AdvisorView initialTerritory={initial || (list[0] && list[0].territory)} key={initial || (list[0] && list[0].territory) || "none"} onPlan={planFor} onAsk={askAbout}
        territorySelect={(value, set) => (
          <select className="select" value={value} onChange={(e) => set(e.target.value)} aria-label="Territory">
            {list.map((t) => <option key={t.territory} value={t.territory}>{t.territory} — {t.name} ({t.targets} targets)</option>)}</select>)} />}
    </div>
  );
}

// ================================================================ the rep's focus territory
function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; }

function FocusTerritory({ list, askAbout, hcpsFor, planFor, go }) {
  const [focus, setFocus] = useState(() => sessionStorage.getItem("tq_focus") || "");
  useEffect(() => { if (!focus && list.length) setFocus(list[0].territory); }, [list.length]); // eslint-disable-line
  useEffect(() => { if (focus) sessionStorage.setItem("tq_focus", focus); }, [focus]);
  const t = list.find((x) => x.territory === focus);
  const adv = useApi(focus ? `/api/advisor?territory=${focus}` : null, [focus]);
  const ov = useApi(focus ? `/api/overlaps?territory=${focus}` : null, [focus]);
  const recent = useApi(focus ? `/api/plan/changes?territory=${focus}&limit=8` : null, [focus]);
  if (!list.length) return <Skeleton h={260} />;
  const cnt = adv.data?.counts || {};
  const insights = [
    [Sparkles, "var(--ai)", "var(--ai-soft)", `${(cnt.ADD || 0) + (cnt.TARGET || 0)} HCPs worth targeting`, "Likely to engage next quarter, and the rules would keep them.", () => hcpsFor(focus)],
    [UserMinus, "var(--danger)", "var(--danger-soft)", `${cnt.DROP || 0} targets may not be worth the slot`, "Low predicted engagement and falling TRx or calls.", () => hcpsFor(focus)],
    [AlertTriangle, "var(--warn)", "var(--warn-soft)", `${cnt.BLOCKED || 0} high-potential HCPs a rule would remove`, "Adding them would be wasted unless the cause is fixed.", () => hcpsFor(focus)],
    [Users, "var(--info)", "var(--info-soft)", `${ov.data?.total ?? "…"} HCPs shared with other reps`, "On another territory's plan too; changes can affect them.", () => hcpsFor(focus, "shared")],
  ];
  return (
    <div className="grid" style={{ gap: 16 }}>
      <motion.section className="hero" {...fadeUp(0)} style={{ minHeight: 380 }}>
        <div className="aurora" aria-hidden />
        <div className="hex-bg" />
        <Molecule3D />
        <div className="row" style={{ gap: 10 }}>
          <span className="small" style={{ color: "#a5f3fc", fontWeight: 650 }}>Your territory</span>
          <select className="select" value={focus} onChange={(e) => setFocus(e.target.value)} aria-label="Your territory"
            style={{ width: "auto", background: "rgba(255,255,255,.08)", color: "#fff", borderColor: "rgba(255,255,255,.18)" }}>
            {list.map((x) => <option key={x.territory} value={x.territory} style={{ color: "#0d1330" }}>{x.territory} — {x.name}</option>)}</select>
        </div>
        <Parallax depth={10}>
          <h1 style={{ marginTop: 12, maxWidth: "20ch" }}>{greeting()}. Here's {t ? t.name : focus}.</h1>
          <Pulse />
          <p style={{ maxWidth: "50ch" }}>Your personal territory assistant. <Typewriter phrases={["See what changed this quarter.", "Find who deserves your time next quarter.",
            "Test any change before you make it."]} /></p>
        </Parallax>
        {t && <div className="tiles">
          {[[Users, "#67e8f9", t.records, "HCPs and accounts on your plan", () => hcpsFor(focus)], [Target, "#6ee7b7", t.targets, t.capacity != null ? `targets, minimum ${t.capacity}` : "targets", () => hcpsFor(focus)],
            [UserMinus, "#fda4af", t.dropped, "removed this quarter", () => askAbout(`Why were HCPs removed from ${focus}?`)], [UserPlus, "#bef264", t.added, "added this quarter", () => planFor(focus)]].map(([Icon, c, v, l, fn], i) => (
            <motion.button key={l} className="htile" {...fadeUp(i + 1)} onClick={fn} style={{ textAlign: "left", cursor: "pointer", color: "inherit" }}>
              <div className="ic" style={{ background: `${c}22` }}><Icon size={17} color={c} /></div>
              <div className="v"><Count value={v} /></div><div className="l">{l}</div></motion.button>))}
        </div>}
        {t?.under_capacity && <div className="row" style={{ marginTop: 14 }}><span className="pill warn"><AlertTriangle size={12} /> Below the minimum number of targets</span>
          <button className="btn sm" style={{ background: "transparent", color: "#fff", borderColor: "rgba(255,255,255,.25)" }} onClick={() => askAbout(`Is territory ${focus} under capacity?`)}>Why?</button></div>}
      </motion.section>

      <WindowCard role="rep" onOpen={() => go("window")} />
      <Marquee items={(adv.data?.items || []).slice(0, 10).map((x) => `${x.name}: ${x.label}`)} />
      <div className="section-title" style={{ marginTop: 6 }}><h2>Insights for next quarter</h2><span className="pill ai">AI</span><span>from three quarters of history</span></div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))", gap: 12 }}>
        {insights.map(([Icon, c, bg, title, text, fn], i) => (
          <motion.button key={i} className="insight" {...fadeUp(i)} onClick={fn}>
            <div className="ic" style={{ background: bg }}><Icon size={19} color={c} /></div>
            <div><b>{adv.loading && i < 3 ? "…" : title}</b><div className="small muted">{text}</div></div>
            <ArrowRight size={16} color="var(--muted)" />
          </motion.button>))}
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1.3fr 1fr", gap: 16, marginTop: 6 }}>
        <div className="panel">
          <div className="panel-head"><h3>Recent changes in {focus}</h3><span className="muted">click one for the full explanation</span></div>
          {!recent.data && <Skeleton h={160} />}
          <div className="grid" style={{ gap: 8 }}>
            {(recent.data?.rows || []).map((r) => (
              <button key={r.jnj_id + r.rule} className="person" onClick={() => askAbout(r.action === "ADD" ? `Why is ${r.jnj_id} in ${r.territory}?`
                : r.action === "UPDATE" ? `What changed for ${r.jnj_id} in ${r.territory}?` : `Why was ${r.jnj_id} dropped from ${r.territory}?`)}>
                <div className="avatar">{initials(r.name)}</div>
                <div><b>{r.name || r.jnj_id}</b><div className="small muted">{PLAIN[r.rule] || r.rule.replace(/_/g, " ").toLowerCase()}</div></div>
                <span className={`pill ${r.action === "ADD" ? "ok" : r.action === "DROP" ? "danger" : "warn"}`}>{{ ADD: "added", DROP: "removed", UPDATE: "changed" }[r.action] || r.action}</span>
              </button>))}
            {recent.data && !recent.data.rows.length && <div className="small muted">No changes in this territory this quarter.</div>}
          </div>
        </div>
        <div className="panel">
          <div className="panel-head"><h3>Ask your assistant</h3><span className="pill ai">AI</span></div>
          <div className="grid" style={{ gap: 8 }}>
            {[(recent.data?.rows || []).find((r) => r.action === "DROP") && `Why was ${(recent.data.rows.find((r) => r.action === "DROP")).jnj_id} dropped from ${focus}?`,
              `Is territory ${focus} under capacity?`,
              (recent.data?.rows || []).find((r) => r.action === "ADD") && `Why is ${(recent.data.rows.find((r) => r.action === "ADD")).jnj_id} in ${focus}?`,
              "What did I ask about last week?"].filter(Boolean).map((q2) => (
              <button key={q2} className="starter" onClick={() => askAbout(q2)}>{q2}</button>))}
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button className="btn primary sm" onClick={() => planFor(focus)}><Sparkles size={14} /> Plan next quarter for {focus}</button>
          </div>
        </div>
      </div>
    </div>
  );
}
