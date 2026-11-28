import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, animate, motion, useInView, useReducedMotion } from "framer-motion";
import { X } from "lucide-react";

// A number that counts up when it scrolls into view.
export function Count({ value, decimals = 0, suffix = "" }) {
  const ref = useRef(null); const inView = useInView(ref, { once: true }); const reduce = useReducedMotion();
  const [v, setV] = useState(0);
  useEffect(() => {
    if (!inView || value == null) return;
    if (reduce) { setV(value); return; }
    const c = animate(0, value, { duration: 1.1, ease: [0.2, 0.7, 0.2, 1], onUpdate: setV });
    return () => c.stop();
  }, [inView, value, reduce]);
  if (value == null) return <span ref={ref}>–</span>;
  return <span ref={ref} className="num">{Number(v).toLocaleString(undefined, { maximumFractionDigits: decimals, minimumFractionDigits: decimals })}{suffix}</span>;
}

// A circular score ring (0..1).
export function Ring({ value, size = 52, stroke = 6, color = "var(--primary)" }) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-label={`${Math.round(value * 100)}%`}>
      <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--line)" strokeWidth={stroke} fill="none" />
      <motion.circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth={stroke} fill="none" strokeLinecap="round"
        transform={`rotate(-90 ${size / 2} ${size / 2})`} strokeDasharray={c} initial={{ strokeDashoffset: c }}
        animate={{ strokeDashoffset: c * (1 - value) }} transition={{ duration: 1, ease: "easeOut" }} />
      <text x="50%" y="53%" textAnchor="middle" dominantBaseline="middle" fontSize={size * 0.27} fontWeight="800" fill="var(--ink)">
        {Math.round(value * 100)}
      </text>
    </svg>
  );
}

export function Drawer({ open, onClose, title, subtitle, children }) {
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <AnimatePresence>
      {open && (<>
        <motion.div className="drawer-bg" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
        <motion.aside className="drawer" role="dialog" aria-label={title} initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }}
          exit={{ x: 40, opacity: 0 }} transition={{ type: "spring", stiffness: 320, damping: 32 }}>
          <div className="drawer-head"><div style={{ flex: 1 }}><h2>{title}</h2>{subtitle && <div className="muted small" style={{ marginTop: 4 }}>{subtitle}</div>}</div>
            <button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
          <div className="drawer-body">{children}</div>
        </motion.aside></>)}
    </AnimatePresence>
  );
}

export function PageHead({ title, children }) {
  return <motion.div className="page-head" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}><h1>{title}</h1>{children && <p>{children}</p>}</motion.div>;
}

export const fadeUp = (i = 0) => ({ initial: { opacity: 0, y: 10 }, animate: { opacity: 1, y: 0 }, transition: { delay: 0.05 * i, duration: 0.4, ease: [0.2, 0.7, 0.2, 1] } });

export function initials(name) {
  return (name || "").replace(/^Dr\.\s*/, "").split(/\s+/).filter(Boolean).slice(0, 2).map((x) => x[0]).join("").toUpperCase() || "?";
}

export function Skeleton({ h = 18, w = "100%" }) { return <div className="skel" style={{ height: h, width: w }} />; }
