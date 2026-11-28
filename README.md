# TraceIQ

**Team Slaygents · Clash of Agents 2026 · "Serving answers, not tickets."**

TraceIQ answers the question the ZS COR team gets every day during the JCPM window: *why was this HCP dropped, added or changed in the call plan?* AI agents trace the customer through every step of the Q3'26 pipeline, test each business rule against the data, and write the answer and a draft email in seconds instead of a one-day turnaround. Reps get their own site to ask directly, plan next quarter's changes and see who to target next; ZS analysts watch every question arrive live.

> **Keep this repo private.** All data is synthetic, but the table names, teams, products and rules describe a real client pipeline. Never add real J&J or ZS data, and never commit API keys.

---

## Quick start (about 20 minutes, no AWS needed)

1. **Install** Python 3.11 or 3.12. Node.js 20+ is only needed to change the websites.
2. **Get the code and install:**
   ```powershell
   git clone https://github.com/amitesh197/TraceIQ.git
   cd TraceIQ
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Settings:** `copy .env.example .env`, then set at least `GEMINI_API_KEY` (your own free key from aistudio.google.com) and leave `TRACEIQ_DATA_SOURCE=local` and `TRACEIQ_MEMORY=local`. Without a key everything still runs, with the agents following a fixed plan.
4. **Prepare and test:**
   ```powershell
   python scripts\build_knowledge_base.py
   python scripts\train_recommender.py
   python scripts\warm_up.py
   python -m pytest -q tests
   ```
   Expected: `42 passed`.
5. **Run:** `uvicorn server.api:app --port 8000`, then open both sites:
   - ZS console: `http://localhost:8000/zs` as `cor_analyst` / `cor-demo-2026`
   - Rep portal: `http://localhost:8000/rep` as `rep_106nr` / `rep-demo-2026`

The full guide, including AWS, DynamoDB and LangSmith, is in [SETUP.md](SETUP.md).

## Demo accounts

| User | Password | Site | Sees |
|---|---|---|---|
| `cor_analyst` | `cor-demo-2026` | ZS | All teams, live activity, review queue, impact dashboard |
| `ns_team_member` | `ns-demo-2026` | ZS | NS teams only |
| `imm_team_member` | `imm-demo-2026` | ZS | IMM teams only |
| `rep_106nr` | `rep-demo-2026` | Rep | 106-NR only |
| `rep_200sd` | `rep-demo-2026` | Rep | 200-SD only |
| `rep_250su` | `rep-demo-2026` | Rep | 250-SU only |

---

## How it works

```
Question → Intake → Access → (answer cache) → Trace → Rules → Quality → Response
           history questions:   Intake → Access → Memory → Response
           several questions:   Intake splits them; each is traced and checked; one call writes all answers
```

| Agent | Job | AI? |
|---|---|---|
| Intake | Splits the message into questions; finds IDs, territories, names, intent; fills follow-ups from the last question | Yes (structured output) |
| Access | Checks the user's teams on every request | No |
| Trace | Follows the customer through the nine pipeline tables (finds the customer by name if needed) | Plans its tool calls in one turn |
| Rules | Reads the relevant rules from the knowledge base, then runs the checks that could explain each change | Plans its checks in one turn; a safety net runs anything it missed |
| Quality | Each change must be explained by exactly one confirmed rule; unclear cases go to an analyst | No |
| Response | Writes the answer and email from confirmed facts; a fact check rejects invented IDs, territories, rules or numbers | Yes |

**The key idea:** the agents decide *what* to check; plain Python tools decide *whether* a rule applied. The AI never decides facts.

**Never asking the AI the same thing twice:** an exact cache per agent step, a similar-wording cache for Intake, a shared answer cache (scoped to each user's access), single-turn tool planning, and batched writing for several questions and bulk files. A new question uses about 4 AI calls; a repeat uses none. A usage guard paces calls and switches to verified wording before any free limit is reached.

**Beyond answering questions**
- **What-if:** test adds, drops and target changes for next quarter against every rule, see which *other* reps' territories change (Caplyta tier rule, 200-SD mirroring), and compare options side by side.
- **Next-best HCPs:** a model trained on synthetic engagement history ranks aligned HCPs who aren't targets yet, filtered by the rules, with plain-language reasons.
- **HCP advisor (rep site):** for every HCP in a rep's territory, advice to add, make a target, keep, watch or consider dropping, from three quarters of history (Q1'26 to Q3'26) and a prediction for next quarter, with what happens if the rep acts or doesn't.
- **Bulk questions:** upload a CSV or PDF of IDs and get every answer in one Excel or PDF.
- **Learning:** analyst-verified and corrected answers become examples for the AI; corrections become new test cases.
- **Command center and intelligence (ZS):** pipeline workflow, exceptions, territory comparison, HCP explorer with coverage and history, and overlaps and conflicts between territories.
- **JCPM window insights:** a morning brief for each rep on every day of the 10-day window (their own activity, their team with teammates anonymised, their TA, problems caught early, effects on other reps, an AI summary) and a window monitor for ZS with real names; daily and window-to-date reports as PDF or Excel.
- **Light and dark themes** on both sites.

### Tech stack
LangGraph (agents) · LangChain (`@tool`, structured output, loaders, splitters) · LiteLLM (any model; Gemini now) · DuckDB on Parquet (data) · ChromaDB (history and rules search) · DynamoDB or local files (memory) · scikit-learn (recommender) · AWS S3 + Athena · LangSmith (tracing and evaluation) · FastAPI + WebSockets (API and live events) · React, Framer Motion, Recharts (the two websites) · Streamlit (backup).

---

## Where things are

| Path | What it is |
|---|---|
| `server/api.py` | API for both websites, sign-in, live events |
| `frontend/src/zs`, `frontend/src/rep`, `frontend/src/shared` | The ZS console, the rep portal, and shared pieces (`npm run build` writes `frontend/dist`) |
| `traceiq/agents/graph.py` | The agents and their prompts |
| `traceiq/agents/llm.py` | Model calls: cache, usage guard, retries, structured output |
| `traceiq/tools/` | One check per business rule (`rule_tools.py`), tracing (`trace_tools.py`), the `@tool` registry |
| `traceiq/pipeline.py` | Stage order and per-customer replays of the in-place rules |
| `traceiq/answers.py`, `traceiq/writer.py` | Verified facts, answer wording, the fact check |
| `traceiq/whatif.py`, `traceiq/recommender.py`, `traceiq/bulk.py` | What-if, next-best HCPs, bulk files |
| `traceiq/advisor.py` | HCP advisor: add, keep, target or drop advice, and what happens either way |
| `traceiq/summary.py`, `traceiq/dashboard.py` | Dashboard numbers |
| `traceiq/memory.py`, `traceiq/vectors.py`, `traceiq/lessons.py` | Memory, ChromaDB, learning from analysts |
| `traceiq/usage.py`, `traceiq/llm_cache.py` | Free-limit guard and caches |
| `knowledge/` | Business rules per quarter (YAML) and rule documents (`docs/`) |
| `scripts/generate_data.py`, `generate_history.py`, `generate_window.py` | Synthetic data: Q3'26 (about 2.4 lakh rows per table), Q1'26 and Q2'26 history, the rep roster and the JCPM window log |
| `traceiq/window.py` | JCPM window insights: morning brief, team and TA views, reports |
| `evals/answer_key/` | The 31 seeded questions and the full change log. **The agents never read this.** |
| `tests/` | Automated tests (`python -m pytest -q tests`) |
| `app.py` | Streamlit backup interface |

---

## Making changes

1. Work on a branch, never on `main`:
   ```powershell
   git checkout main
   git pull
   git checkout -b short-description
   ```
2. Make the change, then run the tests. They must all pass:
   ```powershell
   python -m pytest -q tests
   ```
3. If you changed the websites, rebuild them (`cd frontend`, `npm install`, `npm run build`) and commit `frontend/dist` too.
4. Commit and push, then open a pull request on GitHub saying what changed and why:
   ```powershell
   git add .
   git status            # .env, .venv, state and node_modules must NOT be listed
   git commit -m "What you changed and why"
   git push -u origin short-description
   ```

**Ground rules**
- Synthetic data only. No keys or `.env` in commits; if a key is ever committed, tell the team and create a new one at once.
- Rule checks stay as plain Python; the AI plans and explains, it never decides facts.
- Keep every service inside its free limits (see the usage meters on the ZS site).

## Troubleshooting
See the table at the end of [SETUP.md](SETUP.md). Questions: ask Amitesh.
