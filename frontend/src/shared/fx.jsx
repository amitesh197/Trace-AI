import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ChevronLeft, ChevronRight, X } from "lucide-react";

const reduced = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const finePointer = () => typeof window !== "undefined" && window.matchMedia("(pointer: fine)").matches;

// =====================================================================
// FX: one component per site that adds the global interactions
//   - 3D tilt with a light glare on cards, a spotlight on panels
//   - magnetic primary buttons
//   - a cursor glow that follows the mouse and grows over anything clickable
//   - a scroll progress bar, and a header that shrinks once you scroll
// =====================================================================
const TILT = ".kpi, .action-card, .insight, .tcard, .htile, .scn, .result-card, .starter, .exc, .person, .flip, .agent-card";
const CLICKABLE = "a, button, select, input, textarea, [role=tab], summary, tr[data-click], .clickable, " + TILT;

export function FX({ scroller }) {
  const ring = useRef(null);
  const bar = useRef(null);
  useEffect(() => {
    if (reduced()) return undefined;
    let current = null, raf = 0, mx = -100, my = -100, rx = -100, ry = -100, hover = false;
    const move = (e) => {
      mx = e.clientX; my = e.clientY;
      const tilt = e.target.closest && e.target.closest(TILT);
      if (current && current !== tilt) { current.style.transform = ""; current.classList.remove("tilting"); }
      current = tilt;
      if (tilt && finePointer()) {
        const r = tilt.getBoundingClientRect();
        const px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
        const max = r.width > 420 ? 3 : 7;
        tilt.style.transform = `perspective(900px) rotateX(${(0.5 - py) * max}deg) rotateY(${(px - 0.5) * max}deg) translateY(-3px)`;
        tilt.style.setProperty("--mx", `${px * 100}%`); tilt.style.setProperty("--my", `${py * 100}%`);
        tilt.classList.add("tilting");
      }
      const panel = e.target.closest && e.target.closest(".panel, .hero, .signin-art");
      if (panel) { const r = panel.getBoundingClientRect(); panel.style.setProperty("--sx", `${e.clientX - r.left}px`); panel.style.setProperty("--sy", `${e.clientY - r.top}px`); }
      const mag = e.target.closest && e.target.closest(".btn.primary, .icon-btn, .magnetic");
      document.querySelectorAll(".mag-on").forEach((b) => { if (b !== mag) { b.style.translate = ""; b.classList.remove("mag-on"); } });
      if (mag && finePointer()) {
        const r = mag.getBoundingClientRect();
        mag.style.translate = `${((e.clientX - r.left) / r.width - 0.5) * 8}px ${((e.clientY - r.top) / r.height - 0.5) * 6}px`;
        mag.classList.add("mag-on");
      }
      hover = !!(e.target.closest && e.target.closest(CLICKABLE));
    };
    const loop = () => {
      rx += (mx - rx) * 0.18; ry += (my - ry) * 0.18;
      if (ring.current) { ring.current.style.transform = `translate3d(${rx}px, ${ry}px, 0) translate(-50%, -50%) scale(${hover ? 1.9 : 1})`; ring.current.classList.toggle("hot", hover); }
      raf = requestAnimationFrame(loop);
    };
    const leave = () => { if (current) { current.style.transform = ""; current.classList.remove("tilting"); current = null; } mx = my = -100; };
    window.addEventListener("pointermove", move, { passive: true });
    document.addEventListener("pointerleave", leave);
    if (finePointer()) raf = requestAnimationFrame(loop);
    return () => { window.removeEventListener("pointermove", move); document.removeEventListener("pointerleave", leave); cancelAnimationFrame(raf); };
  }, []);
  useEffect(() => {
    const el = scroller ? document.querySelector(scroller) : window;
    if (!el) return undefined;
    const onScroll = () => {
      const top = scroller ? el.scrollTop : window.scrollY;
      const max = (scroller ? el.scrollHeight - el.clientHeight : document.documentElement.scrollHeight - window.innerHeight) || 1;
      if (bar.current) bar.current.style.transform = `scaleX(${Math.min(1, top / max)})`;
      document.documentElement.classList.toggle("scrolled", top > 12);
    };
    el.addEventListener("scroll", onScroll, { passive: true }); onScroll();
    return () => el.removeEventListener("scroll", onScroll);
  });
  return (<>
    <div className="scroll-progress" ref={bar} aria-hidden />
    <div className="cursor-ring" ref={ring} aria-hidden />
  </>);
}

// =====================================================================
// A rotating 3D molecular network (healthcare motif) drawn on a canvas, with mouse parallax.
// No libraries: points on a double helix and around it are projected with perspective.
// =====================================================================
export function Molecule3D({ height = "100%", density = 1, tone = "hero" }) {
  const ref = useRef(null);
  useEffect(() => {
    const cv = ref.current; if (!cv) return undefined;
    const ctx = cv.getContext("2d");
    let w = 0, h = 0, raf = 0, t = 0, mx = 0, my = 0;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const resize = () => { const r = cv.getBoundingClientRect(); w = r.width; h = r.height; cv.width = w * dpr; cv.height = h * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); };
    resize();
    const pts = [];
    const turns = 34 * density;
    for (let i = 0; i < turns; i++) {                       // the double helix
      const a = i * 0.48, y = (i / turns - 0.5) * 2.6;
      pts.push({ x: Math.cos(a) * 0.55, y, z: Math.sin(a) * 0.55, s: 1, k: 0 });
      pts.push({ x: Math.cos(a + Math.PI) * 0.55, y, z: Math.sin(a + Math.PI) * 0.55, s: 1, k: 1 });
    }
    for (let i = 0; i < 46 * density; i++) {                // molecules floating around it
      const r = 1.1 + Math.random() * 1.2, th = Math.random() * Math.PI * 2, ph = (Math.random() - 0.5) * 2.6;
      pts.push({ x: Math.cos(th) * r, y: ph, z: Math.sin(th) * r, s: 0.6 + Math.random() * 0.8, k: 2 });
    }
    const onMove = (e) => { const r = cv.getBoundingClientRect(); mx = (e.clientX - r.left) / r.width - 0.5; my = (e.clientY - r.top) / r.height - 0.5; };
    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("resize", resize);
    const still = reduced();
    const draw = () => {
      t += still ? 0 : 0.0042;
      ctx.clearRect(0, 0, w, h);
      const ay = t * 2 + mx * 0.6, ax = 0.35 + my * 0.35;
      const cy = Math.cos(ay), sy = Math.sin(ay), cx = Math.cos(ax), sx = Math.sin(ax);
      const scale = Math.min(w, h) * 0.36, ox = w * 0.72, oy = h * 0.5;
      const P = pts.map((p) => {
        let x = p.x * cy - p.z * sy, z = p.x * sy + p.z * cy;
        let y = p.y * cx - z * sx; z = p.y * sx + z * cx;
        const f = 3.2 / (3.2 + z);
        return { X: ox + x * scale * f, Y: oy + y * scale * f * 0.95, f, z, k: p.k, s: p.s };
      });
      const dark = tone === "hero" || document.documentElement.dataset.theme === "dark";
      for (let i = 0; i + 1 < turns * 2; i += 2) {           // base pairs (rungs)
        const a = P[i], b = P[i + 1];
        ctx.strokeStyle = `rgba(${dark ? "165,180,252" : "79,70,229"},${0.12 + 0.18 * ((a.f + b.f) / 2 - 0.6)})`;
        ctx.lineWidth = 1.2; ctx.beginPath(); ctx.moveTo(a.X, a.Y); ctx.lineTo(b.X, b.Y); ctx.stroke();
        if (i + 2 < turns * 2) {
          for (const j of [0, 1]) {
            const c = P[i + j], d = P[i + 2 + j];
            ctx.strokeStyle = j ? `rgba(34,211,238,${0.35 * c.f})` : `rgba(129,140,248,${0.4 * c.f})`;
            ctx.lineWidth = 2.2 * c.f; ctx.beginPath(); ctx.moveTo(c.X, c.Y); ctx.lineTo(d.X, d.Y); ctx.stroke();
          }
        }
      }
      const order = P.map((p, i) => i).sort((i, j) => P[i].z - P[j].z);
      for (const i of order) {
        const p = P[i];
        const r = (p.k === 2 ? 2.4 * p.s : 3.4) * p.f;
        const col = p.k === 0 ? "129,140,248" : p.k === 1 ? "34,211,238" : dark ? "196,181,253" : "124,92,255";
        ctx.fillStyle = `rgba(${col},${Math.min(1, 0.25 + 0.6 * (p.f - 0.55))})`;
        ctx.beginPath(); ctx.arc(p.X, p.Y, r, 0, Math.PI * 2); ctx.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => { cancelAnimationFrame(raf); window.removeEventListener("pointermove", onMove); window.removeEventListener("resize", resize); };
  }, [density, tone]);
  return <canvas ref={ref} className="molecule" style={{ height }} aria-hidden />;
}

// =====================================================================
// Hero text that moves on 3D layers with the mouse (parallax)
// =====================================================================
export function Parallax({ depth = 12, children, className, style }) {
  const ref = useRef(null);
  useEffect(() => {
    if (reduced()) return undefined;
    const el = ref.current; if (!el) return undefined;
    const host = el.closest(".hero, .signin-art") || el.parentElement;
    const move = (e) => { const r = host.getBoundingClientRect(); const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
      el.style.transform = `translate3d(${x * depth}px, ${y * depth}px, 0)`; };
    const out = () => { el.style.transform = ""; };
    host.addEventListener("pointermove", move); host.addEventListener("pointerleave", out);
    return () => { host.removeEventListener("pointermove", move); host.removeEventListener("pointerleave", out); };
  }, [depth]);
  return <div ref={ref} className={className} style={{ transition: "transform .25s ease-out", ...style }}>{children}</div>;
}

// =====================================================================
export function Typewriter({ phrases, speed = 34, pause = 1800 }) {
  const reduce = useReducedMotion();
  const [i, setI] = useState(0); const [n, setN] = useState(0); const [del, setDel] = useState(false);
  useEffect(() => {
    if (reduce) return undefined;
    const p = phrases[i % phrases.length];
    const id = setTimeout(() => {
      if (!del && n < p.length) setN(n + 1);
      else if (!del) setDel(true);
      else if (n > 0) setN(n - 1);
      else { setDel(false); setI(i + 1); }
    }, !del && n === p.length ? pause : del ? speed / 2 : speed);
    return () => clearTimeout(id);
  }, [n, del, i, phrases, speed, pause, reduce]);
  const p = phrases[i % phrases.length];
  return <span className="typer">{reduce ? phrases[0] : p.slice(0, n)}<span className="caret" aria-hidden /></span>;
}

export function Marquee({ items, speed = 38 }) {
  const list = [...items, ...items];
  return (
    <div className="marquee" aria-label={items.join(", ")}>
      <div className="marquee-track" style={{ animationDuration: `${speed}s` }}>
        {list.map((x, i) => <span key={i} className="marquee-item">{x}</span>)}
      </div>
    </div>
  );
}

// A section that fades and slides in as it scrolls into view.
export function InView({ children, delay = 0, y = 18, className, style }) {
  return <motion.div className={className} style={style} initial={{ opacity: 0, y }} whileInView={{ opacity: 1, y: 0 }}
    viewport={{ once: true, margin: "-60px" }} transition={{ duration: 0.55, delay, ease: [0.2, 0.7, 0.2, 1] }}>{children}</motion.div>;
}

// =====================================================================
// Preloader: a DNA strand that draws itself while the site starts.
// =====================================================================
export function Preloader({ ready, label = "Preparing your intelligence workspace" }) {
  const [show, setShow] = useState(true);
  const [min, setMin] = useState(false);
  useEffect(() => { const t = setTimeout(() => setMin(true), 850); return () => clearTimeout(t); }, []);
  useEffect(() => { if (ready && min) { const t = setTimeout(() => setShow(false), 120); return () => clearTimeout(t); } return undefined; }, [ready, min]);
  return (
    <AnimatePresence>
      {show && (
        <motion.div className="preloader" exit={{ opacity: 0, scale: 1.02 }} transition={{ duration: 0.45 }}>
          <svg width="140" height="64" viewBox="0 0 140 64" aria-hidden>
            {Array.from({ length: 13 }).map((_, i) => {
              const x = 10 + i * 10;
              return (<g key={i}>
                <motion.circle cx={x} r="3.4" fill="#818cf8" animate={{ cy: [32 - 20 * Math.sin(i / 2), 32 + 20 * Math.sin(i / 2), 32 - 20 * Math.sin(i / 2)] }}
                  transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut", delay: i * 0.06 }} />
                <motion.circle cx={x} r="3.4" fill="#22d3ee" animate={{ cy: [32 + 20 * Math.sin(i / 2), 32 - 20 * Math.sin(i / 2), 32 + 20 * Math.sin(i / 2)] }}
                  transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut", delay: i * 0.06 }} />
              </g>);
            })}
          </svg>
          <div className="preloader-name">TraceIQ</div>
          <div className="small" style={{ color: "#aab3d6" }}>{label}</div>
        </motion.div>)}
    </AnimatePresence>
  );
}

// =====================================================================
// Horizontal snap carousel with arrow buttons and drag-to-scroll
// =====================================================================
export function Carousel({ children, label }) {
  const ref = useRef(null);
  const by = (d) => ref.current && ref.current.scrollBy({ left: d * Math.min(ref.current.clientWidth * 0.8, 640), behavior: "smooth" });
  useEffect(() => {
    const el = ref.current; if (!el) return undefined;
    let down = false, sx = 0, sl = 0;
    const d = (e) => { down = true; sx = e.pageX; sl = el.scrollLeft; el.classList.add("dragging"); };
    const m = (e) => { if (down) el.scrollLeft = sl - (e.pageX - sx); };
    const u = () => { down = false; el.classList.remove("dragging"); };
    el.addEventListener("mousedown", d); window.addEventListener("mousemove", m); window.addEventListener("mouseup", u);
    return () => { el.removeEventListener("mousedown", d); window.removeEventListener("mousemove", m); window.removeEventListener("mouseup", u); };
  }, []);
  return (
    <div className="carousel-wrap" aria-label={label}>
      <button className="icon-btn car-btn left" onClick={() => by(-1)} aria-label="Previous"><ChevronLeft size={16} /></button>
      <div className="carousel" ref={ref}>{children}</div>
      <button className="icon-btn car-btn right" onClick={() => by(1)} aria-label="Next"><ChevronRight size={16} /></button>
    </div>
  );
}

// A card that flips in 3D on hover or click, showing more on the back.
export function FlipCard({ front, back }) {
  const [on, setOn] = useState(false);
  return (
    <button className={`flip ${on ? "on" : ""}`} onClick={() => setOn(!on)} aria-pressed={on}>
      <span className="flip-inner"><span className="flip-face">{front}</span><span className="flip-face back">{back}</span></span>
    </button>
  );
}

export function Modal({ open, onClose, title, subtitle, children, actions }) {
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <AnimatePresence>
      {open && (<>
        <motion.div className="drawer-bg" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
        <motion.div className="modal" role="dialog" aria-modal="true" aria-label={title}
          initial={{ opacity: 0, y: 24, scale: 0.97, rotateX: 8 }} animate={{ opacity: 1, y: 0, scale: 1, rotateX: 0 }} exit={{ opacity: 0, y: 16, scale: 0.98 }}
          transition={{ type: "spring", stiffness: 300, damping: 28 }}>
          <div className="drawer-head"><div style={{ flex: 1 }}><h2>{title}</h2>{subtitle && <div className="small muted" style={{ marginTop: 4 }}>{subtitle}</div>}</div>
            <button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
          <div className="drawer-body">{children}</div>
          {actions && <div className="modal-actions">{actions}</div>}
        </motion.div></>)}
    </AnimatePresence>
  );
}

export function Accordion({ items, defaultOpen = 0 }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="accordion">
      {items.map(([title, meta, body], i) => (
        <div key={title} className={`acc ${open === i ? "on" : ""}`}>
          <button className="acc-head" onClick={() => setOpen(open === i ? -1 : i)} aria-expanded={open === i}>
            <b>{title}</b><span className="small muted">{meta}</span><span className="spacer" /><span className="acc-chev">⌄</span></button>
          <AnimatePresence initial={false}>{open === i && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.28 }}
              style={{ overflow: "hidden" }}><div className="acc-body">{body}</div></motion.div>)}</AnimatePresence>
        </div>))}
    </div>
  );
}

// A thin heartbeat line (healthcare accent) that draws itself.
export function Pulse({ width = 160, color = "#f43f5e" }) {
  return (
    <svg width={width} height="22" viewBox="0 0 160 22" aria-hidden className="pulse-line">
      <motion.path d="M0 11 H52 L60 3 L68 19 L76 6 L82 11 H160" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"
        initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.6, repeat: Infinity, repeatDelay: 1.2, ease: "easeInOut" }} />
    </svg>
  );
}
