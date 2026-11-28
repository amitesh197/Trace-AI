# TraceIQ setup guide

Follow the steps in order. Commands are for **Windows PowerShell**, run from the project folder unless a step says otherwise. Steps marked *done before* only need a quick check.

Never paste API keys, AWS keys or passwords into chat, email or Git. They go only in `.env` on the machine that runs TraceIQ.

**What runs where:** one machine (your laptop for the hackathon) runs the TraceIQ server: the agents, DuckDB, ChromaDB, the recommender and both websites. Everyone else only needs a browser. DynamoDB, S3 and LangSmith are in the cloud.

---

## Part A: the machine

### 1. Python 3.11 or 3.12 *(done before)*
```powershell
python --version
```

### 2. Node.js 20 or newer (only needed to change the websites)
The built websites are already in `frontend\dist`, so this is only needed if you or your teammate edit the interface. Install the LTS version from nodejs.org, then:
```powershell
node --version
npm --version
```

### 3. AWS CLI *(done before)*
```powershell
aws sts get-caller-identity
```
The `Arn` must end with `user/traceiq-dev`.

---

## Part B: the project

### 4. Extract into a new folder
Extract `traceiq.zip` into a **new** folder, for example `C:\Users\<you>\TraceIQ2`. Don't extract over the old project, and don't reuse its `state` folder: the data has changed, so old history and caches don't apply.
```powershell
cd $HOME\TraceIQ2\traceiq
dir
```
You should see `server`, `frontend`, `traceiq`, `data`, `scripts`, `tests`, `knowledge`, `config`, `evals`, `app.py` and this guide.

### 5. Create the Python environment and install packages
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```
This takes several minutes. Your prompt must start with `(.venv)` for every later step.

### 6. Create the settings file
```powershell
copy .env.example .env
notepad .env
```
Copy your Gemini key, bucket name and LangSmith key from the old `.env`. Leave the rest as it is for now; the steps below say what to change. A complete example is at the end.

---

## Part C: keys and free limits

### 7. Gemini *(key done before)*
In `.env`:
```
TRACEIQ_MODEL=gemini/gemini-3.5-flash-lite
GEMINI_API_KEY=<your key>
```
Then open aistudio.google.com/rate-limit, find your model, and copy its limits into `.env`, so TraceIQ never goes over them:
```
TRACEIQ_LLM_RPM=<requests per minute>
TRACEIQ_LLM_RPD=<requests per day>
TRACEIQ_LLM_TPM=<tokens per minute>
```
Check the connection:
```powershell
python scripts\test_llm.py
```
Expected: `The model connection works.`

### 8. LangSmith *(key done before)*
```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your key>
LANGSMITH_PROJECT=traceiq
```
Don't add a payment card in LangSmith: without one, the free plan simply stops at 5,000 traces a month and can never charge you. TraceIQ also pauses tracing at 95% of that.

---

## Part D: AWS

### 9. IAM policy *(done before)*
No change is needed if you already pasted `config\iam_policy.json` (with DynamoDB) into `TraceIQDevPolicy`.

### 10. Upload the new data to S3 and Athena
The data is new (about 2.4 lakh rows per table, Parquet files, plus Q1'26 and Q2'26 history), so upload it again. Earlier quarters go to `history/` in the bucket and to the Athena databases `q1_26` and `q2_26`:
```powershell
python scripts\load_athena.py --bucket <your-bucket>
python scripts\check_athena.py --bucket <your-bucket>
```
Expected: `All tables match.` Then in `.env`:
```
TRACEIQ_DATA_SOURCE=s3
TRACEIQ_S3_BUCKET=<your-bucket>
```
The old CSV files in the bucket under `jib_aws/` can be deleted in the S3 console; TraceIQ only reads `.parquet` files.

### 11. DynamoDB *(table done before)*
```powershell
python scripts\setup_dynamodb.py
```
Expected: `already exists`. In `.env`: `TRACEIQ_MEMORY=dynamodb`.

---

## Part E: prepare the server

### 12. Build the rules knowledge base
```powershell
python scripts\build_knowledge_base.py
```
Expected: `Indexed 61 rule entries into ChromaDB (local embeddings).` The first run downloads a small embedding model (about 80 MB). If it says `hash embeddings`, the download was blocked; everything works with weaker search, and you can rerun it on another network.

### 13. Train the next-best-HCP model
```powershell
python scripts\train_recommender.py
```
Expected: an AUC of about 0.79, and the strongest signals.

### 14. Warm up the dashboards
```powershell
python scripts\warm_up.py
```
Takes about 15 to 30 seconds once. After that, everything is cached on the server.

---

## Part F: test

### 15. Automated tests (no AI, no internet)
```powershell
python -m pytest -q tests
```
Expected: `42 passed` in one to two minutes. These cover the data, all seeded questions, the AI paths with a stand-in model, what-if, recommendations, bulk files, dashboards, reports and both websites' API.

### 16. The seeded questions
```powershell
python -m evals.run_eval
```
Expected: `Score: 31/31 correct`.

### 17. One question with the AI
Find a seeded question in `evals\answer_key\test_cases.csv` (for example the CAPLYTA_HCP_TIER case) and run:
```powershell
python ask.py --debug "<question from the file>"
```
Expected: `[ANSWERED] confidence: HIGH` and `(written by: LLM (attempt 1))`. Check it appears in LangSmith under **Projects > traceiq**.

---

## Part G: run both websites

### 18. (Only if you changed the interface) rebuild the websites
```powershell
cd frontend
npm install
npm run build
cd ..
```

### 19. Start the server
```powershell
uvicorn server.api:app --port 8000
```
Leave this window open. It shows each request and any errors. Wait for `[TraceIQ] ready` before opening the sites: the first start prepares the dashboards (about 20 seconds once), and later starts take a second or two because the results are kept on disk.

### 20. Open both sites side by side
- ZS analyst console: `http://localhost:8000/zs`, sign in as `cor_analyst` / `cor-demo-2026`
- Rep portal: `http://localhost:8000/rep`, sign in as `rep_106nr` / `rep-demo-2026`

Use two browser windows next to each other (or a normal and an incognito window). Each site keeps its own sign-in.

**Demo walkthrough**
0. Both sites: open **JCPM window**. Use the day slider to move through the 10-day window: the rep sees yesterday's activity for themselves, their team (teammates anonymised) and their TA, problems caught early, changes by other teams on their HCPs, and downloads the daily or window-to-date report as PDF or Excel. ZS sees every TA, team and rep by name. Both home pages show a window card for today.
1. ZS site: the **Command center** opens first: the pipeline workflow, quality numbers, exceptions, HCP universe, territory insights and live AI activity. Then open **Live activity**.
2. Rep site: **Ask**, click a suggested question. On the ZS site the question appears instantly, its progress bar fills as each agent finishes, and **Open answer** shows the full trace.
3. Rep site: the answer, with the pipeline route and a draft email. Territories from other divisions are never named to a rep.
4. ZS site: **Investigate** a question and watch the **Agents at work** panel (time, records read and tool calls per step). Try a follow-up like "is it still in 106-NA?", two questions in one message, or a doctor's name instead of an ID.
5. Rep site: **My HCPs**: advice for every HCP in a territory (add, make a target, keep, watch, consider dropping), from three quarters of history. Click an HCP to see its history chart and what happens if the rep acts or doesn't, then **Add this change to my plan**.
6. Rep site: **Plan next quarter**: pick doctors, then **See what will happen**, and download the PDF.
7. ZS site: **Bulk questions**: drop a CSV of JNJ IDs (one column is enough) and download the Excel.
8. ZS site: **Territory and HCP intel**: compare up to three territories, open any HCP's coverage and three-quarter history, and browse overlaps and conflicts (for example HCPs on both the NSS and NSR plans).
9. ZS site: **Review queue**: verify one answer and correct another. Corrections become examples for the AI and new test cases.
10. Both sites: the sun and moon button switches between light and dark themes.: questions answered, answer time, hours saved, accuracy, groundedness, invented facts caught, AI calls per question and the free-limit meters.

### 21. Streamlit backup
If anything goes wrong with the websites during the demo:
```powershell
streamlit run app.py
```

---

## Part H: full evaluation with the AI

### 22. The seeded questions as a LangSmith experiment
```powershell
python scripts\langsmith_eval.py --llm
```
Each new question uses about 4 AI calls, so 31 questions need about 125. If that's more than your daily limit, TraceIQ stops using the AI near the limit and answers the rest with verified wording; run it again after the daily reset (1:30 PM India time) to finish. In LangSmith, open **Datasets & Experiments > traceiq-test-cases-q326** for scores per question: correct rule, confidence, groundedness, hallucination, retrieval hit and AI calls.

---

## Part I: optional

### Regenerate the data
```powershell
python scripts\generate_data.py           # Q3'26, Q2'26 and Q1'26 history, and the JCPM window log (about a minute)
python scripts\generate_data.py --csv     # also CSV and pipe-delimited TXT copies of Q3'26 (large; not for GitHub)
```
After regenerating, repeat steps 10 and 12 to 16. Seeded questions and IDs change with the data.

### Share the sites on a network
```powershell
uvicorn server.api:app --host 0.0.0.0 --port 8000
```
Others open `http://<your-machine>:8000/zs` or `/rep`. Allow port 8000 in the firewall, and change every demo password first: `python scripts\set_password.py cor_analyst`.

---

## Complete `.env` example
```
TRACEIQ_MODE=
TRACEIQ_MODEL=gemini/gemini-3.5-flash-lite
GEMINI_API_KEY=<your Gemini key>
TRACEIQ_LLM_RPM=<from AI Studio>
TRACEIQ_LLM_RPD=<from AI Studio>
TRACEIQ_LLM_TPM=<from AI Studio>
TRACEIQ_LANGSMITH_TRACES_MONTH=5000
TRACEIQ_LLM_CACHE=true
TRACEIQ_MINUTES_PER_REQUEST=45

TRACEIQ_DATA_SOURCE=s3
TRACEIQ_S3_BUCKET=<your-bucket>
AWS_REGION=us-east-1

TRACEIQ_MEMORY=dynamodb
TRACEIQ_DDB_TABLE=traceiq_memory
TRACEIQ_STATE_DIR=

TRACEIQ_EMBEDDINGS=local

LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your LangSmith key>
LANGSMITH_PROJECT=traceiq
```

## Troubleshooting

| What you see | Cause | Fix |
|---|---|---|
| `No module named ...` | Environment not active, or the install failed | Check the prompt shows `(.venv)`; rerun `pip install -r requirements.txt` |
| `build the frontend` on /zs or /rep | `frontend\dist` is missing | Do step 18 |
| Sites load but nothing happens when asking | The server window shows an error | Read the last lines in the server window |
| Live activity stays empty | The ZS page lost its live connection | Refresh the page; the sidebar shows "Live updates on" when connected |
| `This account signs in on the rep site` | A rep account on the ZS site (or the other way round) | Use the right site |
| First dashboard load is slow | Numbers not prepared yet | Run step 14 once |
| Answers say "verified template" all the time | No AI key, AI switched off, or the daily limit is near | Check `.env` and the usage meters at the top of the ZS site |
| `RateLimitError` or long waits | Free-tier limits | Lower `TRACEIQ_LLM_RPM` to match AI Studio; try again later |
| Sidebar says `hash embeddings` | Embedding model download blocked | Use another network and redo step 12 |
| `Memory: DynamoDB unavailable` | Table or policy missing | Redo steps 9 and 11 |
| `AccessDenied` from S3 or Athena | Policy or bucket name | Compare the policy with `config\iam_policy.json` |
| `Run compression is not enabled` | LangSmith notice | Harmless (hidden from the console) |
| The JCPM window shows the wrong day | It follows today's date against the window dates | Set `TRACEIQ_WINDOW_DAY=4` in `.env` to fix the day for a demo, or use the day slider |
| `ServiceUnavailableError` from Gemini | Google's servers are busy | TraceIQ retries automatically; set `TRACEIQ_FALLBACK_MODEL` in `.env` to switch to a second model after two busy replies |
