import React, { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { AlertTriangle, CalendarDays, Download, Repeat, Sparkles, Target, Trophy, UserMinus, UserPlus, Users } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { download, fmt } from "./api.js";
import { Empty } from "./components.jsx";
import { InView, Molecule3D, Pulse } from "./fx.jsx";
import { useChart } from "./theme.jsx";
import { Count, Ring, Skeleton, fadeUp, initials } from "./ui.jsx";
import { useApi } from "./views.jsx";

const ACT = { ADD: ["Add", "ok"], DROP: ["Drop", "danger"], TARGET_ON: ["Made a target", "info"], TARGET_OFF: ["Made a non-target", "warn"], SALES_DIRECTION: ["Sales direction", "ai"] };
const prettyDate = (iso) => (iso ? new Date(iso + "T12:00:00").toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" }) : "");

export function useWindowDay() {
  const meta = useApi("/api/window/meta", []);
  const [day, setDay] = useState(null);
  useEffect(() => { if (meta.data && day == null) setDay(meta.data.current_day); }, [meta.data]); // eslint-disable-line
  return { meta: meta.data, day, setDay };
}

export function DaySlider({ meta, day, setDay }) {
  if (!meta || day == null) return null;
  const max = meta.days + 1;
  return (
    <div className="day-slider">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="small" style={{ fontWeight: 650 }}>{day > meta.days ? "After the window" : `Morning of day ${day} of ${meta.days}`}</span>
        <span className="small muted">Demo: move through the window</span></div>
      <input type="range" min={1} max={max} value={day} onChange={(e) => setDay(Number(e.target.value))} aria-label="Window day" />
      <div className="day-ticks">{Array.from({ length: max }).map((_, i) => (
        <button key={i} className={`tick ${i + 1 === day ? "on" : ""} ${i + 1 < day ? "past" : ""}`} onClick={() => setDay(i + 1)} aria-label={`Day ${i + 1}`}>
          {i + 1 > meta.days ? "end" : i + 1}</button>))}</div>
    </div>
  );
}

export function DayStack({ series, height = 240 }) {
  const c = useChart();
  if (!series || !series.length) return <div className="small muted">No activity yet. Charts fill in from day 2.</div>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={series}><CartesianGrid vertical={false} /><XAxis dataKey="day" tickFormatter={(d) => `Day ${d}`} fontSize={11} />
        <YAxis fontSize={11} width={36} allowDecimals={false} /><Tooltip {...c.tooltip} labelFormatter={(d) => `Day ${d}`} /><Legend />
        <Bar dataKey="adds" name="Adds" stackId="a" fill={c.ok} animationDuration={700} />
        <Bar dataKey="drops" name="Drops" stackId="a" fill={c.danger} animationDuration={700} />
        <Bar dataKey="target_changes" name="Target changes" stackId="a" fill={c.primary} animationDuration={700} />
        <Bar dataKey="sales_direction" name="Sales direction" stackId="a" fill={c.lavender} radius={[5, 5, 0, 0]} animationDuration={700} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Cumulative({ series, height = 200 }) {
  const c = useChart();
  const data = useMemo(() => { let t = 0; return (series || []).map((s) => ({ day: s.day, total: (t += s.total) })); }, [series]);
  if (!data.length) return null;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data}><CartesianGrid vertical={false} /><XAxis dataKey="day" tickFormatter={(d) => `Day ${d}`} fontSize={11} />
        <YAxis fontSize={11} width={40} /><Tooltip {...c.tooltip} labelFormatter={(d) => `Day ${d}`} />
        <Line dataKey="total" name="Changes so far" stroke={c.primary} strokeWidth={2.6} dot={{ r: 3 }} animationDuration={800} /></LineChart>
    </ResponsiveContainer>
  );
}

export function Heatmap({ rows }) {
  const c = useChart();
  if (!rows || !rows.length) return <div className="small muted">No activity yet.</div>;
  const days = rows[0].days.length;
  const max = Math.max(1, ...rows.flatMap((r) => r.days));
  return (
    <div className="heatgrid" style={{ gridTemplateColumns: `120px repeat(${days}, minmax(22px, 1fr))` }}>
      <span />{Array.from({ length: days }).map((_, i) => <span key={i} className="small muted" style={{ textAlign: "center" }}>{i + 1}</span>)}
      {rows.map((r) => (
        <React.Fragment key={r.rep}>
          <span className="small" style={{ fontWeight: r.you ? 750 : 500, color: r.you ? "var(--primary)" : undefined, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{r.rep}</span>
          {r.days.map((v, i) => (
            <span key={i} className="hcell" title={`${r.rep}, day ${i + 1}: ${v} change${v === 1 ? "" : "s"}`}
              style={{ background: v ? `color-mix(in srgb, ${r.you ? c.cyan : c.primary} ${18 + 82 * (v / max)}%, transparent)` : "var(--surface-3)" }}>{v || ""}</span>))}
        </React.Fragment>))}
    </div>
  );
}

function Leaderboard({ rows, names }) {
  if (!rows || !rows.length) return null;
  const max = Math.max(1, ...rows.map((r) => r.window_to_date));
  return (
    <div className="grid" style={{ gap: 6 }}>
      {rows.slice(0, 10).map((r, i) => (
        <div key={r.rep + i} className={`lb ${r.you ? "you" : ""}`}>
          <span className="lb-rank">{i + 1}</span>
          <span className="avatar" style={{ width: 30, height: 30, fontSize: 11 }}>{r.you ? "You" : names ? initials(r.rep) : r.rep.replace("Rep ", "")}</span>
          <span style={{ minWidth: 0 }}><b className="small">{r.rep}</b>{r.territory && <div className="small muted">{r.territory}</div>}</span>
          <span className="lb-bar"><motion.i initial={{ width: 0 }} animate={{ width: `${(r.window_to_date / max) * 100}%` }} transition={{ duration: 0.7 }} /></span>
          <b className="num small">{r.window_to_date}</b>
        </div>))}
    </div>
  );
}

function ActTiles({ counts, prev, label }) {
  const items = [["ADD", "Adds", UserPlus, "var(--ok)"], ["DROP", "Drops", UserMinus, "var(--danger)"],
    ["TARGET", "Target changes", Target, "var(--primary)"], ["SALES_DIRECTION", "Sales direction", Repeat, "var(--lavender)"]];
  const v = (c, k) => (k === "TARGET" ? c.TARGET_ON + c.TARGET_OFF : c[k]);
  return (
    <div className="kpis" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
      {items.map(([k, l, Icon, col], i) => {
        const now = v(counts, k), before = prev ? v(prev, k) : null;
        return (
          <motion.div key={k} className="kpi" {...fadeUp(i)}>
            <div className="row" style={{ gap: 8 }}><Icon size={16} color={col} /><span className="small muted">{l} {label}</span></div>
            <div className="v" style={{ color: col }}><Count value={now} /></div>
            {before != null && <div className="s">{now === before ? "same as the day before" : `${now > before ? "+" : ""}${now - before} on the day before`}</div>}
          </motion.div>);
      })}
    </div>
  );
}

function Reports({ day, team }) {
  const q = (period, format) => `/api/window/report?period=${period}&day=${day}${team ? `&team=${team}` : ""}&format=${format}`;
  const off = day <= 1;
  return (
    <div className="row" style={{ gap: 8 }}>
      <span className="small muted">Reports:</span>
      {[["daily", "Yesterday"], ["wtd", "Window to date"]].map(([p, l]) => (
        <React.Fragment key={p}>
          <button className="btn sm" disabled={off} onClick={() => download(q(p, "pdf"), `jcpm_${p}_day${day - 1}.pdf`)}><Download size={13} /> {l} PDF</button>
          <button className="btn sm" disabled={off} onClick={() => download(q(p, "xlsx"), `jcpm_${p}_day${day - 1}.xlsx`)}><Download size={13} /> Excel</button>
        </React.Fragment>))}
    </div>
  );
}

// =====================================================================
// Rep: the morning brief
// =====================================================================
export function RepWindowPage({ onAsk }) {
  const c = useChart();
  const { meta, day, setDay } = useWindowDay();
  const b = useApi(day ? `/api/window/brief?day=${day}` : null, [day]);
  const d = b.data;
  return (
    <div className="grid" style={{ gap: 18 }}>
      <motion.section className="hero" {...fadeUp(0)} style={{ minHeight: 300 }}>
        <div className="aurora" aria-hidden /><div className="hex-bg" /><Molecule3D density={0.7} />
        <div className="row" style={{ gap: 16, alignItems: "flex-start", flexWrap: "nowrap" }}>
          <div style={{ flex: 1 }}>
            <div className="row" style={{ gap: 8 }}><CalendarDays size={16} color="#a5f3fc" /><span className="small" style={{ color: "#a5f3fc", fontWeight: 650 }}>
              JCPM refinement window{meta ? `, ${prettyDate(meta.start)} to ${prettyDate(meta.end)}` : ""}</span></div>
            <h1 style={{ marginTop: 10 }}>{d ? (d.day > d.days ? "The window has closed" : `Good morning. Here's yesterday.`) : "Your window brief"}</h1>
            <Pulse />
            <p style={{ maxWidth: "62ch" }}>{d ? d.summary : "Loading your brief"}</p>
          </div>
          {d && <div style={{ textAlign: "center", flex: "none" }}>
            <Ring value={Math.max(0, d.days_left) / d.days} size={104} stroke={9} color="#22d3ee" />
            <div className="small" style={{ color: "#aab3d6", marginTop: 4 }}>{d.days_left} day{d.days_left === 1 ? "" : "s"} left</div></div>}
        </div>
      </motion.section>
      <div className="panel"><DaySlider meta={meta} day={day} setDay={setDay} /><div className="divider" />{day && <Reports day={day} />}</div>
      {b.loading && !d && <Skeleton h={300} />}
      {d && (<>
        <InView><div className="section-title" style={{ margin: "4px 0 10px" }}><h2>You, yesterday</h2><span>{d.yesterday ? prettyDate(d.yesterday) : "no activity yet"}, {d.territory}</span></div>
          <ActTiles counts={d.me.yesterday} prev={d.me.day_before} label="yesterday" /></InView>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
          <div className="kpi"><div className="small muted">Your changes so far</div><div className="v"><Count value={d.me.window_to_date.total} /></div>
            <div className="s">team average {d.compare.team_avg} per rep</div></div>
          <div className="kpi"><div className="small muted">Net change in your targets</div><div className="v" style={{ color: d.me.net_targets < 0 ? "var(--danger)" : "var(--ok)" }}>
            {d.me.net_targets > 0 ? "+" : ""}{d.me.net_targets}</div><div className="s">adds and new targets minus drops and removed targets</div></div>
          <div className="kpi"><div className="small muted">Your place in the team</div><div className="v">#{d.compare.rank}</div>
            <div className="s">of {d.team_view.reps} reps by changes made (activity, not performance)</div></div>
        </div>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><AlertTriangle size={16} color={c.danger} /><h3>Problems caught early</h3><span className="muted">changes the output rules will undo</span></div>
            {d.problems.length === 0 && <div className="success">None so far. Your changes pass the output rules.</div>}
            <div className="grid" style={{ gap: 8 }}>{d.problems.map((p, i) => (
              <button key={i} className="exc" onClick={() => onAsk && onAsk(`Why is ${p.jnj_id} not in the final plan for ${p.territory}?`)}>
                <span><b className="small">{p.name || p.jnj_id}</b><div className="small muted">Day {p.day}: {ACT[p.action][0].toLowerCase()} will be undone, {p.why}</div></span>
                <span className="pill danger">{p.rule}</span></button>))}</div></div>
          <div className="panel"><div className="panel-head"><Users size={16} color={c.warn} /><h3>Changes by other teams on your HCPs</h3></div>
            {d.effects.length === 0 && <div className="small muted">No other team has changed an HCP on your plan yet.</div>}
            <div className="grid" style={{ gap: 8 }}>{d.effects.slice(0, 8).map((e, i) => (
              <div key={i} className="exc" style={{ cursor: "default" }}><span><b className="small">{e.name || e.jnj_id}</b>
                <div className="small muted">Day {e.day}: a {e.team} rep {ACT[e.action][0].toLowerCase()}</div></span>
                <span className={`pill ${e.impact === "shared HCP" ? "plain" : "warn"}`} style={{ whiteSpace: "normal", maxWidth: 220 }}>{e.impact}</span></div>))}</div></div>
        </div>
        <div className="panel"><div className="panel-head"><h3>Your changes in the window</h3><span className="muted">click one to ask why it matters</span></div>
          {d.me.changes.length === 0 ? <div className="small muted">No changes yet.</div> : (
            <table className="t"><thead><tr><th>Day</th><th>Time</th><th>HCP</th><th>Change</th><th>Before</th><th>After</th></tr></thead>
              <tbody>{d.me.changes.map((x, i) => (
                <tr key={i} data-click onClick={() => onAsk && onAsk(x.action === "DROP" ? `Why was ${x.jnj_id} dropped from ${d.territory}?` : `Why is ${x.jnj_id} in ${d.territory}?`)}>
                  <td className="num">{x.day}</td><td className="small">{x.time}</td><td><b>{x.name || x.jnj_id}</b><div className="small muted">{x.jnj_id}</div></td>
                  <td><span className={`pill ${ACT[x.action][1]}`}>{ACT[x.action][0]}</span></td><td className="small">{x.before}</td><td className="small">{x.after}</td></tr>))}</tbody></table>)}</div>
        <InView><div className="section-title"><h2>Your team, {d.team}</h2><span>teammates are anonymised</span></div></InView>
        <div className="grid" style={{ gridTemplateColumns: "repeat(4, minmax(0,1fr))", gap: 12 }}>
          {[["Changes yesterday", d.team_view.yesterday.total], ["Changes so far", d.team_view.window_to_date.total],
            ["Reps active so far", `${d.team_view.active_reps} of ${d.team_view.reps}`], ["Net change in targets", d.team_view.net_targets]].map(([l, v]) => (
            <div key={l} className="kpi"><div className="small muted">{l}</div><div className="v">{typeof v === "number" ? <Count value={v} /> : v}</div></div>))}
        </div>
        <div className="grid" style={{ gridTemplateColumns: "1.3fr 1fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><h3>Team activity by day</h3></div><DayStack series={d.team_view.series} /></div>
          <div className="panel"><div className="panel-head"><Trophy size={16} color={c.warn} /><h3>Most active reps</h3><span className="muted">window to date</span></div>
            <Leaderboard rows={d.team_view.leaderboard} /></div>
        </div>
        <div className="panel"><div className="panel-head"><h3>Who was active on which day</h3><span className="muted">your row is highlighted</span></div><Heatmap rows={d.team_view.heatmap} /></div>
        <InView><div className="section-title"><h2>Your therapeutic area, {d.ta}</h2><span>counts only</span></div></InView>
        <div className="grid" style={{ gridTemplateColumns: "1.2fr 1fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><h3>Changes so far by team</h3></div>
            <ResponsiveContainer width="100%" height={Math.max(180, d.ta_view.teams.length * 30)}><BarChart data={d.ta_view.teams} layout="vertical" margin={{ left: 10 }}>
              <CartesianGrid horizontal={false} /><XAxis type="number" fontSize={11} /><YAxis type="category" dataKey="team" width={70} fontSize={11} /><Tooltip {...c.tooltip} />
              <Bar dataKey="adds" name="Adds" stackId="t" fill={c.ok} /><Bar dataKey="drops" name="Drops" stackId="t" fill={c.danger} />
              <Bar dataKey="target_changes" name="Target changes" stackId="t" fill={c.primary} radius={[0, 5, 5, 0]} /></BarChart></ResponsiveContainer></div>
          <div className="panel"><div className="panel-head"><h3>{d.ta} changes so far</h3></div><Cumulative series={d.ta_view.series} /></div>
        </div>
      </>)}
    </div>
  );
}

// =====================================================================
// ZS: monitor the window across TAs and teams (real names)
// =====================================================================
export function ZsWindowPage() {
  const c = useChart();
  const { meta, day, setDay } = useWindowDay();
  const ov = useApi(day ? `/api/window/overview?day=${day}` : null, [day]);
  const [ta, setTa] = useState("106");
  const [team, setTeam] = useState("106-NR");
  const o = ov.data;
  const taOk = o && o.tas.some((t) => t.ta === ta);
  const tav = useApi(day && taOk ? `/api/window/ta?ta=${ta}&day=${day}` : null, [ta, day, taOk]);
  const teamOk = tav.data && tav.data.ta === ta && tav.data.teams.some((t) => t.team === team);
  const tv = useApi(day && teamOk ? `/api/window/team?team=${team}&day=${day}` : null, [team, day, teamOk]);
  useEffect(() => { if (o && o.tas.length && !o.tas.some((t) => t.ta === ta)) setTa(o.tas[0].ta); }, [o]); // eslint-disable-line
  useEffect(() => { if (tav.data && tav.data.teams.length && !tav.data.teams.some((t) => t.team === team)) setTeam(tav.data.teams[0].team); }, [tav.data]); // eslint-disable-line
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="panel"><DaySlider meta={meta} day={day} setDay={setDay} /><div className="divider" />{day && <Reports day={day} team={team} />}</div>
      {o && (
        <div className="grid" style={{ gridTemplateColumns: "repeat(5, minmax(0,1fr))", gap: 12 }}>
          {[["Changes yesterday", o.yesterday.total], ["Changes so far", o.window_to_date.total], ["Reps active", `${fmt.int(o.active_reps)} of ${fmt.int(o.reps)}`],
            ["Adds output rules will undo", o.problems_count], ["Days left", Math.max(0, o.days - o.day + 1)]].map(([l, v], i) => (
            <motion.div key={l} className="kpi" {...fadeUp(i)}><div className="small muted">{l}</div><div className="v">{typeof v === "number" ? <Count value={v} /> : v}</div></motion.div>))}
        </div>)}
      {o && (
        <div className="grid" style={{ gridTemplateColumns: "1.4fr 1fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><h3>All activity by day</h3><span className="muted">every team you can see</span></div><DayStack series={o.series} /></div>
          <div className="panel"><div className="panel-head"><h3>Therapeutic areas</h3><span className="muted">click one</span></div>
            <div className="grid" style={{ gap: 8 }}>{o.tas.map((t) => (
              <button key={t.ta} className={`exc ${ta === t.ta ? "on" : ""}`} onClick={() => setTa(t.ta)} style={ta === t.ta ? { borderColor: "var(--primary)" } : undefined}>
                <span><b>{t.ta}</b> <span className="small muted">{{ 106: "NS", 200: "IMM", 250: "ONC" }[t.ta]}</span>
                  <div className="small muted">{t.yesterday} yesterday, net targets {t.net_targets > 0 ? "+" : ""}{t.net_targets}</div></span>
                <span className="n num">{fmt.int(t.window_to_date)}</span></button>))}</div></div>
        </div>)}
      {tav.data && (
        <div className="panel"><div className="panel-head"><h3>{ta} teams</h3><span className="muted">click a team for its reps</span></div>
          <ResponsiveContainer width="100%" height={240}><BarChart data={tav.data.teams}><CartesianGrid vertical={false} /><XAxis dataKey="team" fontSize={11} />
            <YAxis fontSize={11} width={40} /><Tooltip {...c.tooltip} /><Legend />
            <Bar dataKey="adds" name="Adds" stackId="t" fill={c.ok} style={{ cursor: "pointer" }} onClick={(x) => x && setTeam(x.team)} />
            <Bar dataKey="drops" name="Drops" stackId="t" fill={c.danger} style={{ cursor: "pointer" }} onClick={(x) => x && setTeam(x.team)} />
            <Bar dataKey="target_changes" name="Target changes" stackId="t" fill={c.primary} radius={[5, 5, 0, 0]} style={{ cursor: "pointer" }} onClick={(x) => x && setTeam(x.team)} />
          </BarChart></ResponsiveContainer>
          <div className="chips">{tav.data.teams.map((t) => <button key={t.team} className={`chip ${team === t.team ? "on" : ""}`} onClick={() => setTeam(t.team)}>{t.team}</button>)}</div>
        </div>)}
      {tv.data && (<>
        <div className="section-title" style={{ margin: "6px 0 0" }}><h2>{team} reps</h2><span>{tv.data.active_reps} of {tv.data.reps} active, {tv.data.untouched} untouched, {tv.data.under_capacity} territories under capacity</span></div>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1.2fr", gap: 16 }}>
          <div className="panel"><div className="panel-head"><Trophy size={16} color={c.warn} /><h3>Most active reps</h3></div><Leaderboard rows={tv.data.leaderboard} names /></div>
          <div className="panel"><div className="panel-head"><h3>Team activity by day</h3></div><DayStack series={tv.data.series} /><Cumulative series={tv.data.series} height={150} /></div>
        </div>
        <div className="panel"><div className="panel-head"><h3>Reps by day</h3><span className="muted">most active 20</span></div><Heatmap rows={tv.data.heatmap} /></div>
      </>)}
      {!o && <Skeleton h={300} />}
    </div>
  );
}

// Compact card for the home pages
export function WindowCard({ role, onOpen }) {
  const { day } = useWindowDay();
  const b = useApi(day ? (role === "rep" ? `/api/window/brief?day=${day}&use_ai=false` : `/api/window/overview?day=${day}`) : null, [day]);
  const d = b.data;
  if (!d) return <Skeleton h={150} />;
  const y = role === "rep" ? d.me.yesterday : d.yesterday;
  const series = role === "rep" ? d.team_view.series : d.series;
  return (
    <motion.div className="panel window-card" {...fadeUp(0)}>
      <div className="row" style={{ gap: 10 }}>
        <span className="pill ai"><CalendarDays size={12} /> JCPM window</span>
        <b>{d.day > d.days ? "Closed" : `Day ${d.day} of ${d.days}`}</b>
        <span className="small muted">{Math.max(0, d.days - d.day + 1)} days left</span><span className="spacer" />
        <button className="btn primary sm" onClick={onOpen}><Sparkles size={14} /> {role === "rep" ? "Open my morning brief" : "Open the window monitor"}</button>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "1.2fr 1fr", gap: 16, marginTop: 12, alignItems: "center" }}>
        <div>
          <div className="small" style={{ color: "var(--ink-2)", lineHeight: 1.6 }}>{role === "rep" ? d.summary
            : `${fmt.int(d.yesterday.total)} changes yesterday and ${fmt.int(d.window_to_date.total)} so far; ${fmt.int(d.active_reps)} of ${fmt.int(d.reps)} reps active; ${d.problems_count} adds will be undone at output.`}</div>
          <div className="chips" style={{ marginTop: 10 }}>
            <span className="pill ok">{y.ADD} adds</span><span className="pill danger">{y.DROP} drops</span>
            <span className="pill info">{y.TARGET_ON + y.TARGET_OFF} target changes</span><span className="small muted">{role === "rep" ? "by you yesterday" : "yesterday"}</span></div>
        </div>
        <DayStack series={series} height={150} />
      </div>
    </motion.div>
  );
}
