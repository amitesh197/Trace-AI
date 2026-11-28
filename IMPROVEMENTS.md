# Improvements

## Built

| # | Improvement | Where |
|---|---|---|
| 1 | Bulk questions from a CSV or PDF of JNJ IDs, with Excel and PDF downloads | `traceiq/bulk.py`, Bulk questions page |
| 2 | Live impact dashboard (questions, answer time, hours saved, accuracy, groundedness, invented facts caught, retrieval hit rate, AI calls per question, free-limit meters) | `traceiq/dashboard.py`, Impact dashboard page |
| 3 | Learning from analysts: verified and corrected answers become examples for the AI; corrections become new test cases | `traceiq/lessons.py`, Review queue |
| 4 | Several questions in one message, answered in one writing call | `traceiq/agents/graph.py` (Intake), `traceiq/writer.py` |
| 5 | Data stored as Parquet | `data/parquet`, `traceiq/db.py` |
| 6 | Professional React websites with live motion | `frontend/` |
| 7 | Replays per customer instead of per table | `traceiq/pipeline.py` |
| 8 | About 2.4 lakh rows, about 4,000 territories, files per team sorted by territory, plus a jnj_id lookup | `scripts/generate_data.py` |
| 9 | LangChain: `@tool` tools, structured output, document loaders and text splitters | `traceiq/tools/registry.py`, `traceiq/agents/llm.py`, `traceiq/loaders.py` |
| 10 | Synthetic HCP names; questions by name, asking back when names clash | `traceiq/names.py` |
| 11 | What-if simulation, including other reps' territories affected | `traceiq/whatif.py`, What-if page |
| 12 | Next-best-HCP recommendations from synthetic history, filtered by the rules | `traceiq/recommender.py`, Next-best HCPs page |
| 13 | Live step-by-step agent progress | `traceiq/progress.py`, Agents at work panel |
| 14 | LangSmith tracing with groundedness, hallucination, retrieval and token metrics | `traceiq/tracing.py`, `scripts/langsmith_eval.py` |
| 15 | Two websites (ZS and rep), rep questions live on the ZS site, different dashboards, reps scoped to their selling division | `server/api.py`, `frontend/` |
| 16 | Side-by-side what-if comparisons and downloadable reports for reps | Plan next quarter and Reports pages |
| 17 | Q1'26 and Q2'26 data: full pipelines consistent with Q3'26, plus three quarters of engagement history | `scripts/generate_history.py`, `data/parquet/history` |
| 18 | HCP advisor for reps: add, keep, target or drop advice per HCP, with what happens if done or not | `traceiq/advisor.py`, My HCPs page (rep site only) |
| 19 | Premium redesign of both sites: design system with light and dark themes, ZS command center, investigation view (rule timeline, evidence, sources, confidence), territory and HCP intelligence (compare, explorer, overlaps), personal rep home with insights and shared HCPs | `frontend/` |
| 20 | Interactive and 3D experience: rotating 3D molecule heroes, 3D tilt and glare on cards, spotlight panels, magnetic buttons, cursor glow, scroll progress, shrinking headers, preloader, typing hero text, marquees, flip-card agent carousel, rule popups, accordion-style filters, mobile menus, sign-in validation, clickable charts and tiles; healthcare hexagon-cell and pulse-line motifs | `frontend/src/shared/fx.jsx`, `styles.css` |
| 21 | No prescription data: TRx, TRx growth and potential decile removed from the data, the model, the advisor and every page | `generate_history.py`, `recommender.py`, `advisor.py` |
| 22 | JCPM window insights: rep roster, 10-day activity log, rep morning brief, ZS window monitor, daily and window-to-date PDF/Excel reports, home-page window cards | `generate_window.py`, `traceiq/window.py`, `windowui.jsx` |
| – | Stay within every free limit; fewer repeated AI calls without replacing AI steps | `traceiq/usage.py`, `traceiq/llm_cache.py` |

## Known limits
- All data is synthetic, so the recommender proves the approach, not real-world accuracy.
- Sign-in uses demo passwords in `config/users.yaml`; real users need single sign-on.
- Without the local embedding model (blocked download), vector search falls back to simpler hash embeddings.
- The AI's accuracy on the seeded questions should be measured with `python scripts/langsmith_eval.py --llm`.
