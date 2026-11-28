import React, { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { FlaskConical, GitCompare, Layers, MessageSquare, Search, Users, X } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmt } from "./api.js";
import { Empty, Tabs } from "./components.jsx";
import { useChart } from "./theme.jsx";
import { Count, Skeleton, fadeUp, initials } from "./ui.jsx";
import { useApi } from "./views.jsx";

export const KIND_TONE = { "Caplyta NSS and NSR": "danger", "200-SD mirror pair": "ai", "Several teams": "info", "Several territories in one team": "warn" };
const KIND_TEXT = {
  "Caplyta NSS and NSR": "On both the NSS and NSR plans: the Caplyta tier rule keeps only one team's target record.",
  "200-SD mirror pair": "In a 200-SD base and mirror pair: a change in one territory is copied to the other.",
  "Several teams": "Covered by more than one selling team; each team calls on this HCP for its own products.",
  "Several territories in one team": "In more than one territory of the same team.",
};

// ---------------------------------------------------------------- compare territories
export function TerritoryCompare() {
  const c = useChart();
  const all = useApi("/api/plan/territories", []);
  const [sel, setSel] = useState([]);
  const [q, setQ] = useState("");
  const list = all.data?.territories || [];
  useEffect(() => { if (!sel.length && list.length) setSel(list.slice(0, 3).map((t) => t.territory)); }, [list.length]); // eslint-disable-line
  const matches = q.length >= 2 ? list.filter((t) => `${t.territory} ${t.name}`.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : [];
  const rows = sel.map((id) => list.find((t) => t.territory === id)).filter(Boolean);
  const chart = ["records", "targets", "dropped", "added"].map((k) => ({ metric: { records: "On plan", targets: "Targets", dropped: "Removed", added: "Added" }[k],
    ...Object.fromEntries(rows.map((r) => [r.territory, r[k]])) }));
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="panel">
        <div className="row" style={{ gap: 8 }}>
          {sel.map((id) => <span key={id} className="chip on">{id}<button className="btn ghost sm" style={{ padding: 0, marginLeft: 6 }} aria-label={`Remove ${id}`}
            onClick={() => setSel(sel.filter((x) => x !== id))}><X size={12} /></button></span>)}
          <div style={{ position: "relative", width: 280 }}>
            <Search size={14} className="muted" style={{ position: "absolute", left: 10, top: 11 }} />
            <input className="input" style={{ paddingLeft: 30 }} placeholder={sel.length >= 3 ? "Remove one to add another" : "Add a territory to compare"}
              value={q} disabled={sel.length >= 3} onChange={(e) => setQ(e.target.value)} />
            {matches.length > 0 && (
              <div className="panel" style={{ position: "absolute", zIndex: 10, left: 0, right: 0, marginTop: 4, padding: 6 }}>
                {matches.map((t) => <button key={t.territory} className="starter" style={{ width: "100%", marginBottom: 4 }}
                  onClick={() => { setSel([...new Set([...sel, t.territory])].slice(0, 3)); setQ(""); }}>
                  <b>{t.territory}</b> <span className="small muted">{t.name}, {t.targets} targets</span></button>)}
              </div>)}
          </div>
        </div>
      </div>
      {all.loading && <Skeleton h={300} />}
      {rows.length > 0 && (
        <div className="grid" style={{ gridTemplateColumns: "1.4fr 1fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><h3>Side by side</h3><span className="muted">final iConnect Output, Q3'26</span></div>
            <ResponsiveContainer width="100%" height={280}><BarChart data={chart}><CartesianGrid vertical={false} />
              <XAxis dataKey="metric" fontSize={12} /><YAxis fontSize={11} width={36} /><Tooltip {...c.tooltip} /><Legend />
              {rows.map((r, i) => <Bar key={r.territory} dataKey={r.territory} fill={c.series[i]} radius={[6, 6, 0, 0]} animationDuration={700} />)}
            </BarChart></ResponsiveContainer></div>
          <div className="panel"><table className="t">
            <thead><tr><th /> {rows.map((r) => <th key={r.territory}>{r.territory}</th>)}</tr></thead>
            <tbody>
              {[["Name", (r) => r.name], ["On plan", (r) => r.records], ["Targets", (r) => r.targets], ["Removed", (r) => r.dropped], ["Added", (r) => r.added],
                ["Changed", (r) => r.changed], ["Capacity", (r) => (r.capacity == null ? "no minimum" : `${r.under_capacity ? "below" : "meets"} ${r.capacity}`)]].map(([l, f]) => (
                <tr key={l}><td className="muted">{l}</td>{rows.map((r) => <td key={r.territory} className="num">{f(r)}</td>)}</tr>))}
            </tbody></table></div>
        </div>)}
    </div>
  );
}

// ---------------------------------------------------------------- HCP profile (shared by both sites)
export function HcpProfile({ jnjId, onAsk, onSimulate, compact = false }) {
  const c = useChart();
  const h = useApi(jnjId ? `/api/hcp/${jnjId}/history` : null, [jnjId]);
  if (!jnjId) return null;
  if (h.loading) return <Skeleton h={260} />;
  if (h.error) return <div className="err">{h.error}</div>;
  const d = h.data, p = d.profile || {};
  const teams = new Set(d.coverage.map((x) => x.team));
  const conflicts = [];
  if ([...teams].some((t) => t === "106-NA" || t === "106-NB") && teams.has("106-NR")) conflicts.push("Caplyta NSS and NSR");
  if (teams.size > 1) conflicts.push("Several teams");
  const eng = {};
  d.engagement.forEach((e) => { (eng[e.quarter] = eng[e.quarter] || { quarter: e.quarter })[e.team] = e.engagement_score; });
  const engRows = Object.values(eng);
  const engTeams = [...new Set(d.engagement.map((e) => e.team))];
  return (
    <div className="grid" style={{ gap: 14 }}>
      <div className="row" style={{ gap: 14, flexWrap: "nowrap" }}>
        <div className="avatar" style={{ width: 52, height: 52, fontSize: 16 }}>{initials(p.full_name)}</div>
        <div><h2>{p.full_name || jnjId}</h2><div className="small muted">{jnjId}{p.primary_spec ? `, ${p.primary_spec}` : ""}{p.city ? `, ${p.city}` : ""}
          {p.customer_status ? `, status ${p.customer_status}` : ""}</div></div>
        <span className="spacer" />
        {onAsk && <button className="btn sm" onClick={() => onAsk(d)}><MessageSquare size={14} /> Investigate</button>}
        {onSimulate && <button className="btn sm" onClick={() => onSimulate(d)}><FlaskConical size={14} /> Simulate</button>}
      </div>
      {conflicts.length > 0 && (
        <div className="grid" style={{ gap: 6 }}>{conflicts.map((k) => (
          <div key={k} className={`pill ${KIND_TONE[k]}`} style={{ whiteSpace: "normal", padding: "6px 10px", borderRadius: 10 }}>{KIND_TEXT[k]}</div>))}</div>)}
      <div className="panel" style={{ padding: 14 }}>
        <h3 style={{ marginBottom: 8 }}>Coverage on the Q3'26 final output</h3>
        {d.coverage.length === 0 && <div className="small muted">Not on the final output in any territory.</div>}
        <div className="chips">{d.coverage.map((x, i) => <span key={i} className={`pill ${x.visible ? (x.target ? "ok" : "plain") : "info"}`}>
          {x.label}{x.visible ? (x.target ? ", target" : ", non-target") : ""}</span>)}</div>
      </div>
      <div className="panel" style={{ padding: 14 }}>
        <h3 style={{ marginBottom: 8 }}>Placement by quarter</h3>
        <div className="grid" style={{ gap: 8 }}>
          {d.quarters.map((q) => (
            <div key={q.quarter} className="row" style={{ gap: 8 }}><b className="small" style={{ width: 52 }}>{q.quarter}</b>
              {q.placements.length ? q.placements.map((x, i) => <span key={i} className={`pill ${x.territory ? (x.target ? "ok" : "plain") : "info"}`}>{x.label}</span>)
                : <span className="small muted">not on the final output</span>}</div>))}
        </div>
      </div>
      {!compact && engRows.length > 0 && (
        <div className="panel" style={{ padding: 14 }}><h3 style={{ marginBottom: 6 }}>Engagement score by quarter</h3>
          <ResponsiveContainer width="100%" height={180}><BarChart data={engRows}><CartesianGrid vertical={false} /><XAxis dataKey="quarter" fontSize={11} /><YAxis fontSize={11} width={30} domain={[0, 1]} />
            <Tooltip {...c.tooltip} />{engTeams.map((t, i) => <Bar key={t} dataKey={t} fill={c.series[i % 8]} radius={[5, 5, 0, 0]} />)}</BarChart></ResponsiveContainer></div>)}
    </div>
  );
}

export function HcpExplorer({ onAsk, onSimulate }) {
  const [q, setQ] = useState(""); const [res, setRes] = useState([]); const [sel, setSel] = useState(null);
  useEffect(() => {
    if (q.trim().length < 3) { setRes([]); return; }
    const t = setTimeout(() => api(`/api/hcp/search?q=${encodeURIComponent(q)}`).then((d) => setRes(d.results || [])).catch(() => setRes([])), 280);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="grid" style={{ gridTemplateColumns: "340px 1fr", gap: 16, alignItems: "start" }}>
      <div className="panel" style={{ position: "sticky", top: 84 }}>
        <div style={{ position: "relative" }}><Search size={14} className="muted" style={{ position: "absolute", left: 10, top: 11 }} />
          <input className="input" style={{ paddingLeft: 30 }} placeholder="Name or 8-digit JNJ ID" value={q} onChange={(e) => setQ(e.target.value)} autoFocus /></div>
        <div className="grid" style={{ gap: 6, marginTop: 10 }}>
          {res.map((r) => (
            <button key={r.jnj_id} className={`person ${sel === r.jnj_id ? "on" : ""}`} onClick={() => setSel(r.jnj_id)}>
              <div className="avatar">{initials(r.full_name)}</div>
              <div><b>{r.full_name || r.jnj_id}</b><div className="small muted">{r.jnj_id}{r.city ? `, ${r.city}` : ""}, {r.territories.length} territor{r.territories.length === 1 ? "y" : "ies"}</div></div><span />
            </button>))}
          {q.length >= 3 && !res.length && <div className="small muted">No HCPs found in your teams.</div>}
          {q.length < 3 && <div className="small muted">Type at least three letters of a name, or the first three digits of a JNJ ID.</div>}
        </div>
      </div>
      <div>{sel ? <HcpProfile jnjId={sel} onAsk={onAsk} onSimulate={onSimulate} /> : <Empty>Pick an HCP to see coverage, conflicts and three quarters of placement history.</Empty>}</div>
    </div>
  );
}

// ---------------------------------------------------------------- overlaps and conflicts
export function Overlaps({ territory, onOpen }) {
  const c = useChart();
  const [kind, setKind] = useState("");
  const [team, setTeam] = useState("");
  const o = useApi(`/api/overlaps?territory=${territory || ""}&team=${team}&kind=${encodeURIComponent(kind)}`, [territory, team, kind]);
  const d = o.data;
  const maxHeat = Math.max(1, ...((d?.heatmap || []).map((x) => x.count)));
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 10 }}>
        {Object.keys(KIND_TONE).map((k, i) => (
          <motion.button key={k} className="kpi" {...fadeUp(i)} onClick={() => setKind(kind === k ? "" : k)}
            style={{ textAlign: "left", cursor: "pointer", outline: kind === k ? "2px solid var(--primary)" : "none" }}>
            <span className={`pill ${KIND_TONE[k]}`}>{k}</span>
            <div className="v" style={{ marginTop: 8 }}><Count value={d?.counts?.[k] || 0} /></div>
            <div className="l">HCPs</div>
          </motion.button>))}
      </div>
      {!territory && (d?.heatmap || []).length > 0 && (
        <div className="panel"><div className="panel-head"><h3>Where coverage overlaps most</h3><span className="muted">shared HCPs between two teams</span></div>
          <div className="heat">{d.heatmap.slice(0, 14).map((x) => (
            <button key={x.a + x.b} className="heat-row" style={{ border: 0, background: "none", cursor: "pointer", color: "var(--ink)" }} onClick={() => setTeam(x.a)}>
              <span>{x.a} and {x.b}</span>
              <motion.span className="heat-cell" initial={{ width: 0 }} animate={{ width: `${(x.count / maxHeat) * 100}%` }}
                style={{ background: `color-mix(in srgb, ${c.primary} ${30 + 70 * (x.count / maxHeat)}%, transparent)` }} />
              <span className="num" style={{ textAlign: "right" }}>{fmt.int(x.count)}</span></button>))}</div>
          {team && <button className="btn ghost sm" onClick={() => setTeam("")}>Clear team filter ({team})</button>}
        </div>)}
      <div className="panel" style={{ padding: 6 }}>
        {o.loading && <Skeleton h={220} />}
        {d && (<>
          <div className="small muted" style={{ padding: "8px 10px" }}>{fmt.int(d.total)} HCP{d.total === 1 ? "" : "s"}{kind ? ` (${kind})` : ""}{d.rows.length < d.total ? `, showing ${d.rows.length}` : ""}</div>
          <table className="t"><thead><tr><th>HCP</th><th>Overlap</th><th>Also on the plan in</th></tr></thead>
            <tbody>{d.rows.map((r) => (
              <tr key={r.jnj_id} onClick={() => onOpen && onOpen(r)} style={{ cursor: onOpen ? "pointer" : "default" }}>
                <td><div className="row" style={{ gap: 10, flexWrap: "nowrap" }}><div className="avatar">{initials(r.name)}</div><div><b>{r.name || r.jnj_id}</b>
                  <div className="small muted">{r.jnj_id}{r.specialty ? `, ${r.specialty}` : ""}</div></div></div></td>
                <td><span className={`pill ${KIND_TONE[r.kind]}`}>{r.kind}</span><div className="small muted" style={{ marginTop: 4, maxWidth: 260 }}>{KIND_TEXT[r.kind]}</div></td>
                <td><div className="chips">{r.where.map((w, i) => <span key={i} className={`pill ${w.territory ? (w.target ? "ok" : "plain") : "info"}`}>{w.label}{w.target ? ", target" : ""}</span>)}</div></td>
              </tr>))}</tbody></table>
        </>)}
      </div>
    </div>
  );
}

export function IntelPage({ onAsk, onSimulate }) {
  const [tab, setTab] = useState("compare");
  const [open, setOpen] = useState(null);
  return (
    <div>
      <Tabs tabs={[["compare", "Compare territories"], ["hcp", "HCP explorer"], ["overlaps", "Overlaps and conflicts"]]} value={tab} onChange={setTab} />
      <AnimatePresence mode="wait">
        <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
          {tab === "compare" && <TerritoryCompare />}
          {tab === "hcp" && <HcpExplorer onAsk={onAsk} onSimulate={onSimulate} />}
          {tab === "overlaps" && (open ? (
            <div className="grid" style={{ gap: 12 }}><button className="btn ghost sm" style={{ justifySelf: "start" }} onClick={() => setOpen(null)}>Back to overlaps</button>
              <HcpProfile jnjId={open.jnj_id} onAsk={onAsk} onSimulate={onSimulate} /></div>)
            : <Overlaps onOpen={setOpen} />)}
        </motion.div>
      </AnimatePresence>
    </div>
  );
}
