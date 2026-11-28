import React, { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { AlertTriangle, ArrowDownRight, ArrowRight, ArrowUpRight, CheckCircle2, Minus, PlusCircle, Search, ShieldAlert, Target,
  TrendingDown, TrendingUp, UserMinus, UserPlus, XCircle } from "lucide-react";
import { Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmt } from "./api.js";
import { Count, Drawer, Ring, Skeleton, fadeUp, initials } from "./ui.jsx";
import { useChart } from "./theme.jsx";
import { useApi } from "./views.jsx";

export const ADVICE = {
  ADD: { tone: "ok", color: "var(--keep)", icon: UserPlus, short: "Add" },
  TARGET: { tone: "ok", color: "var(--keep)", icon: Target, short: "Make target" },
  KEEP: { tone: "info", color: "var(--accent)", icon: CheckCircle2, short: "Keep" },
  WATCH: { tone: "warn", color: "var(--warn)", icon: Minus, short: "Watch" },
  DROP: { tone: "drop", color: "var(--drop)", icon: UserMinus, short: "Consider dropping" },
  BLOCKED: { tone: "plain", color: "var(--muted)", icon: ShieldAlert, short: "Blocked by a rule" },
  NONE: { tone: "plain", color: "var(--muted)", icon: Minus, short: "Leave as is" },
};

function Spark({ values, color }) {
  if (!values || values.length < 2) return <span className="small muted">no history</span>;
  const w = 86, h = 28, max = Math.max(...values, 1), min = Math.min(...values, 0);
  const pts = values.map((v, i) => [4 + (i * (w - 8)) / (values.length - 1), h - 4 - ((v - min) / Math.max(max - min, 1)) * (h - 8)]);
  return (
    <svg width={w} height={h} aria-label={`Engagement ${values.join(", ")}`}>
      <polyline points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      {pts.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={i === pts.length - 1 ? 3.4 : 2.2} fill={color} />)}
    </svg>
  );
}

export function AdvisorView({ territorySelect, initialTerritory, onPlan, onAsk }) {
  const c = useChart();
  const [territory, setTerritory] = useState(initialTerritory || "");
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const a = useApi(territory ? `/api/advisor?territory=${territory}` : null, [territory]);
  const items = (a.data?.items || []).filter((i) => (!filter || i.advice === filter) && (!q || `${i.name} ${i.jnj_id}`.toLowerCase().includes(q.toLowerCase())));
  const counts = a.data?.counts || {};
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="row" style={{ gap: 12 }}>
        <div style={{ minWidth: 340 }}>{territorySelect(territory, setTerritory)}</div>
        <div style={{ position: "relative", width: 260 }}><Search size={14} className="muted" style={{ position: "absolute", left: 10, top: 11 }} />
          <input className="input" style={{ paddingLeft: 30 }} placeholder="Find an HCP" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      {a.data && (
        <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
          {["ADD", "TARGET", "DROP", "WATCH", "KEEP", "BLOCKED"].map((k, i) => {
            const A = ADVICE[k], Icon = A.icon;
            return (
              <motion.button key={k} className="kpi" {...fadeUp(i)} onClick={() => setFilter(filter === k ? "" : k)}
                style={{ textAlign: "left", cursor: "pointer", outline: filter === k ? `2px solid ${A.color}` : "none", border: "1px solid var(--line)" }}>
                <div className="row" style={{ gap: 8 }}><Icon size={16} color={A.color} /><span className="small" style={{ fontWeight: 650 }}>{a.data.labels[k]}</span></div>
                <div className="v" style={{ color: A.color, marginTop: 6 }}><Count value={counts[k] || 0} /></div>
              </motion.button>);
          })}
        </div>)}
      {a.loading && territory && <div className="grid" style={{ gap: 8 }}>{[1, 2, 3, 4].map((i) => <Skeleton key={i} h={64} />)}</div>}
      {a.error && <div className="err">{a.error}</div>}
      {a.data && (
        <div className="panel" style={{ padding: 6 }}>
          <table className="t">
            <thead><tr><th>HCP</th><th>Now</th><th>Advice</th><th>Predicted engagement</th><th>Engagement, {a.data.quarters[0]} to {a.data.quarters.at(-1)}</th><th>Why</th></tr></thead>
            <tbody>
              {items.map((i) => {
                const A = ADVICE[i.advice], Icon = A.icon;
                return (
                  <tr key={i.jnj_id} onClick={() => setOpen(i)} style={{ cursor: "pointer" }}>
                    <td><div className="row" style={{ gap: 10, flexWrap: "nowrap" }}><div className="avatar">{initials(i.name)}</div>
                      <div><b>{i.name}</b><div className="small muted">{i.jnj_id}{i.specialty ? `, ${i.specialty}` : ""}</div></div></div></td>
                    <td><span className="pill plain">{i.status}</span></td>
                    <td><span className={`pill ${A.tone}`}><Icon size={12} /> {i.label}</span></td>
                    <td>{i.score == null ? <span className="small muted">–</span> : <div className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
                      <div className="bar-score"><i style={{ width: `${i.score * 100}%`, background: A.color }} /></div><span className="num">{fmt.pct(i.score)}</span></div>}</td>
                    <td><Spark values={i.engagement} color={i.engagement_trend < -0.05 ? c.danger : i.engagement_trend > 0.05 ? c.ok : c.primary} /></td>
                    <td className="small" style={{ maxWidth: 380, color: "var(--ink-2)" }}>{i.reason}</td>
                  </tr>);
              })}
            </tbody>
          </table>
          {!items.length && <div className="muted small" style={{ padding: 16 }}>No HCPs match this filter.</div>}
        </div>)}
      <HcpDrawer item={open} territory={territory} onClose={() => setOpen(null)} onPlan={onPlan} onAsk={onAsk} />
    </div>
  );
}

function HcpDrawer({ item, territory, onClose, onPlan, onAsk }) {
  const c = useChart();
  const d = useApi(item ? `/api/advisor/hcp?jnj_id=${item.jnj_id}&territory=${territory}` : null, [item?.jnj_id, territory]);
  const x = item && d.data && d.data.jnj_id === item.jnj_id ? d.data : null;
  const A = item ? ADVICE[item.advice] : ADVICE.NONE;
  const outcome = { applied: ["Goes through", "ok", CheckCircle2, "var(--keep)"], removed: ["Would be removed", "bad", XCircle, "var(--drop)"],
    undone: ["Would be undone", "warn", AlertTriangle, "var(--warn)"] };
  return (
    <Drawer open={!!item} onClose={onClose} title={item?.name || ""} subtitle={item ? `${item.jnj_id}, ${item.status} in ${territory}` : ""}>
      {item && !x && <><Skeleton h={90} /><Skeleton h={200} /><Skeleton h={160} /></>}
      {x && (<>
        <div className="row" style={{ gap: 16, flexWrap: "nowrap" }}>
          {x.score != null && <Ring value={x.score} size={78} stroke={8} color={{ ok: c.ok, info: c.primary, warn: c.warn, drop: c.danger }[A.tone] || c.primary} />}
          <div><span className={`pill ${A.tone}`} style={{ fontSize: 13 }}>{x.label}</span>
            <div className="small" style={{ marginTop: 8, color: "var(--ink-2)", maxWidth: "46ch" }}>{x.ai_summary || x.reason}</div></div>
        </div>
        <div className="panel" style={{ padding: 14 }}>
          <h3 style={{ marginBottom: 6 }}>Three quarters of history</h3>
          <div className="row" style={{ gap: 6, marginBottom: 6 }}>
            {x.timeline.map((t) => <span key={t.quarter} className={`pill ${t.target ? "ok" : t.on_plan ? "info" : "plain"}`}>
              {t.quarter}: {t.target ? "target" : t.on_plan ? "non-target" : "not on plan"}</span>)}
          </div>
          <ResponsiveContainer width="100%" height={180}>
            <ComposedChart data={x.timeline}><CartesianGrid vertical={false} />
              <XAxis dataKey="quarter" fontSize={11} /><YAxis yAxisId="l" fontSize={11} width={30} /><YAxis yAxisId="r" orientation="right" domain={[0, 1]} fontSize={11} width={34} /><Tooltip {...c.tooltip} />
              <Bar dataKey="calls" name="Calls" fill={c.primary} radius={[6, 6, 0, 0]} barSize={34} animationDuration={800} yAxisId="l" />
              <Line dataKey="engagement" name="Engagement score" stroke={c.warn} strokeWidth={2.5} dot={{ r: 4 }} animationDuration={800} yAxisId="r" /></ComposedChart>
          </ResponsiveContainer>
          <div className="small muted">Bars: calls per quarter. Line: engagement score (0 to 1).</div>
        </div>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", gap: 10 }}>
          {(() => {
            const [lab, cls, Icon, col] = outcome[x.if_done.outcome];
            return (
              <div className={`result-card ${cls}`}>
                <div className="row" style={{ gap: 8 }}><Icon size={18} color={col} /><b className="small">{x.if_done.title}</b></div>
                <div className="small" style={{ color: col, fontWeight: 650 }}>{lab}</div>
                <div className="small" style={{ color: "var(--ink-2)" }}>{x.if_done.reason}{x.if_done.rule ? ` (${x.if_done.rule})` : ""}</div>
                {x.if_done.expected && <div className="small">{x.if_done.expected}</div>}
                {x.if_done.targets_before != null && <div className="small"><b>Targets:</b> {x.if_done.targets_before} → {x.if_done.targets_after}
                  {x.if_done.capacity != null && (x.if_done.under_capacity_after ? `, below the minimum of ${x.if_done.capacity}` : `, minimum ${x.if_done.capacity} met`)}</div>}
                {x.if_done.effects.map((e, i) => <div key={i} className="small" style={{ color: "var(--warn)" }}>Other rep: {e.change} {e.label} ({e.because})</div>)}
                {(x.if_done.warnings || []).map((w, i) => <div key={i} className="small" style={{ color: "var(--warn)" }}>Next quarter: {w.text}</div>)}
              </div>);
          })()}
          <div className="result-card">
            <div className="row" style={{ gap: 8 }}><ArrowRight size={18} color="var(--muted)" /><b className="small">{x.if_not.title}</b></div>
            {x.if_not.points.map((p, i) => <div key={i} className="small" style={{ color: "var(--ink-2)" }}>{p}</div>)}
          </div>
        </div>
        <div className="row">
          {onPlan && x.if_done.outcome === "applied" && (
            <button className="btn primary sm" onClick={() => { onClose(); onPlan(territory, [{ action: x.action, jnj_id: x.jnj_id, name: x.name }]); }}>
              <PlusCircle size={14} /> Add this change to my plan</button>)}
          {onAsk && <button className="btn sm" onClick={() => { onClose(); onAsk(x.status === "not on plan" ? `Why isn't ${x.jnj_id} in ${territory}?` : `Why is ${x.jnj_id} in ${territory}?`); }}>
            Explain its current status</button>}
        </div>
      </>)}
    </Drawer>
  );
}
