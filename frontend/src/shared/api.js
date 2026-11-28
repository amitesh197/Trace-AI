// API client shared by both websites. Each site keeps its own session.
let SITE = "zs";
export function setSite(s) { SITE = s; }
const key = () => `traceiq_session_${SITE}`;

export function session() {
  try { return JSON.parse(sessionStorage.getItem(key()) || "null"); } catch { return null; }
}
export function saveSession(s) { sessionStorage.setItem(key(), JSON.stringify(s)); }
export function clearSession() { sessionStorage.removeItem(key()); }

export async function api(path, opts = {}) {
  const s = session();
  const headers = { ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
    ...(s ? { Authorization: `Bearer ${s.token}` } : {}), ...(opts.headers || {}) };
  const res = await fetch(path, { ...opts, headers,
    body: opts.body && !(opts.body instanceof FormData) && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  if (res.status === 401) { clearSession(); window.location.reload(); throw new Error("Please sign in again."); }
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const data = isJson ? await res.json() : await res.blob();
  if (!res.ok) throw new Error((data && data.detail) || `Request failed (${res.status})`);
  return data;
}

export async function login(site, user_id, password) {
  const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id, password, site }) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.detail || "Sign-in failed.");
  saveSession({ token: d.token, user: d.user });
  return d;
}

export async function download(path, filename, opts = {}) {
  const blob = await api(path, opts);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// Live events from the server (agent steps, new questions, bulk progress). Reconnects automatically.
export function connectEvents(onEvent) {
  let ws, closed = false, retry = 1000;
  const open = () => {
    const s = session();
    if (!s) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(s.token)}`);
    ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch { /* ignore */ } };
    ws.onopen = () => { retry = 1000; onEvent({ type: "connected" }); };
    ws.onclose = () => { onEvent({ type: "disconnected" }); if (!closed) setTimeout(open, retry = Math.min(retry * 2, 10000)); };
  };
  open();
  return () => { closed = true; ws && ws.close(); };
}

export async function waitForJob(jobId, timeoutMs = 300000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const j = await api(`/api/jobs/${jobId}`);
    if (j.status !== "running") return j;
    await new Promise((r) => setTimeout(r, 600));
  }
  throw new Error("This is taking longer than expected. Check the server window for errors.");
}

export const fmt = {
  secs: (s) => (s == null ? "–" : s < 1 ? `${Math.round(s * 1000)} ms` : `${s.toFixed(1)} s`),
  pct: (x) => (x == null ? "–" : `${Math.round(x * 100)}%`),
  int: (x) => (x == null ? "–" : Number(x).toLocaleString()),
  time: (iso) => (iso ? new Date(iso).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : ""),
};
