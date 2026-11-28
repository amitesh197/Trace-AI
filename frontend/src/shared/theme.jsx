import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Moon, Sun } from "lucide-react";

const KEY = "traceiq_theme";
const subs = new Set();

export function getTheme() { return document.documentElement.dataset.theme || "light"; }
export function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem(KEY, t); } catch { /* private mode */ }
  subs.forEach((f) => f(t));
}
export function useTheme() {
  const [t, set] = useState(getTheme());
  useEffect(() => { subs.add(set); return () => subs.delete(set); }, []);
  return t;
}

export function ThemeToggle({ light }) {
  const t = useTheme();
  const next = t === "dark" ? "light" : "dark";
  return (
    <button className="icon-btn" onClick={() => setTheme(next)} aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`}
      style={light ? { background: "transparent", borderColor: "rgba(255,255,255,.15)", color: "#c7cde6" } : undefined}>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={t} initial={{ rotate: -90, opacity: 0 }} animate={{ rotate: 0, opacity: 1 }} exit={{ rotate: 90, opacity: 0 }} transition={{ duration: 0.2 }}
          style={{ display: "grid" }}>{t === "dark" ? <Sun size={16} /> : <Moon size={16} />}</motion.span>
      </AnimatePresence>
    </button>
  );
}

// Chart colours read from the active theme, so charts follow light and dark mode.
export function useChart() {
  const t = useTheme();
  const v = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const c = { primary: v("--primary"), cobalt: v("--primary-2"), teal: v("--teal"), cyan: v("--cyan"), lavender: v("--lavender"),
    ok: v("--ok"), warn: v("--warn"), danger: v("--danger"), ink: v("--ink"), muted: v("--muted"), line: v("--line"), line2: v("--line-2"), surface: v("--surface") };
  c.series = [c.primary, c.cyan, c.lavender, c.ok, c.cobalt, c.teal, c.warn, c.danger];
  c.theme = t;
  c.tooltip = { contentStyle: { background: c.surface, border: `1px solid ${c.line}`, borderRadius: 10, color: c.ink }, labelStyle: { color: c.ink }, itemStyle: { color: c.ink } };
  return c;
}

// Small notifications (e.g. a rep just asked a question).
const toastSubs = new Set();
export function toast(text, onClick) { toastSubs.forEach((f) => f({ id: Math.random(), text, onClick })); }
export function Toasts() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    const f = (t) => { setItems((x) => [...x.slice(-3), t]); setTimeout(() => setItems((x) => x.filter((y) => y.id !== t.id)), 5000); };
    toastSubs.add(f); return () => toastSubs.delete(f);
  }, []);
  return (
    <div className="toasts" aria-live="polite">
      <AnimatePresence>{items.map((t) => (
        <motion.div key={t.id} className="toast" initial={{ opacity: 0, y: 16, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, x: 30 }}
          onClick={() => { t.onClick && t.onClick(); setItems((x) => x.filter((y) => y.id !== t.id)); }}>{t.text}</motion.div>))}</AnimatePresence>
    </div>
  );
}
