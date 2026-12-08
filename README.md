![GyanKosh banner](assets/readme-banner.png)

**GyanKosh** (Gyan = knowledge, Kosh = treasury) turns a teaching document (PDF, DOCX, PPTX or text) into a **Teacher Knowledge Package**: period-wise lesson plans, classroom activities, assessments and a learning-gap analysis, as structured JSON and three print-ready PDFs.

**Live:** [gyankosh-beta.vercel.app](https://gyankosh-beta.vercel.app)

It is a fixed, multi-stage LLM pipeline with a Postgres-checkpointed orchestrator. It is not a multi-agent system and does not use vector retrieval.

## Contents

- [Architecture](#architecture)
- [Reliability](#reliability)
- [What is verified, and what is not](#what-is-verified-and-what-is-not)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [API](#api)
- [Testing](#testing)
- [Samples](#samples)
- [Project layout](#project-layout)
- [Known limits](#known-limits)

## Architecture

![GyanKosh architecture diagram](assets/architecture.png)

| # | Stage | Runs on | What it does |
|---|---|---|---|
| 1 | Parse | Code (Sonnet vision for scanned pages) | Text, tables and equations into sections |
| 2 | Classify | Claude Haiku | Subject, grade, difficulty, topic, language |
| 3 | Extract knowledge | Claude Haiku | Concepts, definitions, formulae and more, each with a source quote |
| 4 | Plan | Claude Sonnet | Class periods, order and duration (at most 12) |
| 5-7 | Lessons, activities, assessments | Claude Sonnet, parallel | Generated from the plan and extraction |
| 8 | Learning gaps | Claude Sonnet, parallel | Misconceptions, diagnostics, remediation |
| 9 | Validate | Code | Schema, citations, completeness, numbering, answer keys |
| 10 | Publish | Code | Package record and three PDFs |

**Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic v2, Postgres (JSONB), WeasyPrint, React with Vite, Anthropic API.

Design reasoning is in [`assets/decisions.md`](assets/decisions.md). Detail on the diagram is in [`assets/architecture.md`](assets/architecture.md).

## Reliability

- **Checkpoints.** Each stage's output is saved to the job row as it completes.
- **Retries and timeouts.** Three attempts with exponential backoff and a 600 second stage timeout. Exhaustion marks the job failed with a reason.
- **Restart recovery.** Unfinished jobs resume from the last checkpoint on startup. A Postgres advisory lock prevents two processes running one job.
- **Long documents.** Extraction is batched at 60,000 characters. Documents over 480,000 characters are rejected, never silently cut.
- **Caching.** Stages 1-3 are reused only when the file, type hint, teacher context and pipeline code all match.
- **Cost control.** Model tiering, prompt caching, and rate limits on upload and regenerate.
- **Observability.** Structured logs with job ID, stage and duration. Per-stage timings are returned by the API.

## What is verified, and what is not

| Verified in code | Not verified, needs a teacher |
|---|---|
| Each extracted quote exists at its recorded position | The extracted summary follows from the quote |
| Each generated item cites extracted knowledge | The generated text is factually correct |
| MCQ has distinct options and a key in range | The marked option is the right answer |
| Numerical key matches its arithmetic expression | The expression models the question correctly |
| Every period has content, activities and questions | The lesson is pedagogically good |

Validation reports problems on the package. It does not block publishing.

## Quick start

You need Python 3.11, Node 18+, Postgres and an Anthropic API key.

```bash
git clone https://github.com/aloktripathi1/GyanKosh.git
cd GyanKosh
cp backend/.env.example backend/.env    # set ANTHROPIC_API_KEY
```

**Backend with Docker** (starts Postgres, runs migrations):

```bash
docker compose up --build
```

**Backend without Docker:**

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

**Frontend:**

```bash
cd frontend
npm install
npm run dev
```

App: `http://localhost:5173`. API docs: `http://localhost:8000/docs`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Model access |
| `DATABASE_URL` | local Postgres | Database |
| `API_KEY` | `dev-local-key` | Shared key the API expects |
| `STORAGE_BACKEND` | `local` | Only `local` is implemented |
| `LOCAL_STORAGE_PATH` | `./storage_data` | Uploads and PDFs |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | Allowed frontend origins |
| `MAX_LLM_REQUESTS_PER_HOUR_PER_CLIENT` | `10` | Upload and regenerate limit |
| `MAX_LLM_REQUESTS_PER_DAY` | `50` | Global daily limit |

Frontend: `VITE_API_BASE_URL` and `VITE_API_KEY` (see `frontend/.env.example`).

## API

All routes except `/health` need the `x-api-key` header. File downloads also accept a signed, expiring link.

| Method | Route | Purpose |
|---|---|---|
| POST | `/documents` | Upload and start a job |
| GET | `/jobs` | List jobs |
| GET | `/jobs/{job_id}` | Job status |
| GET | `/jobs/{job_id}/stream` | Progress over SSE |
| DELETE | `/jobs/{job_id}` | Delete a job |
| GET | `/tkp/{tkp_id}` | Fetch a package |
| POST | `/tkp/{tkp_id}/regenerate/{section}` | Regenerate one section |
| GET | `/files/{path}` | Download a file |
| GET | `/health` | Health check |

## Testing

131 tests. The model is mocked, so no API key is needed. They do not measure output quality.

```bash
cd backend && source .venv/bin/activate
pytest                                                        # 130 tests, 1 skipped
GYANKOSH_TEST_DATABASE_URL=postgresql+psycopg2://... pytest   # all 131, needs a migrated database
```

Covers stage contracts, grounding regressions, retry and resume, parsing edge cases, upload validation, path traversal, PDF rendering, rate limits and row locking.

## Samples

Pipeline output is in [`samples/`](samples), source files in [`samples/input/`](samples/input). These were generated before the answer-key check existed, and the PPTX sample's slide 1 quote offsets predate a parser fix.

| Output | Input |
|---|---|
| `stem_chemistry_chemical_reactions_and_equations.json` | NCERT Class 10 Chemistry, PDF |
| `history_nationalism_in_india.json` | NCERT Class 10 History, PDF |
| `physics_electricity.json` | NCERT Class 10 Physics, PDF |
| `physics_electricity_docx.json` | Same chapter, DOCX |
| `physics_motion_in_a_straight_line_pptx.json` | Class 11 Physics deck, PPTX |
| `history_thin_excerpt.json` | One 699-character paragraph |

## Project layout

```
backend/app/
  agents/         one module per parsing or model stage
  llm/            model client and prompts
  orchestrator/   pipeline, regeneration, progress
  validation/     code-only checks
  publishing/     JSON and PDF rendering
  api/            routes, auth, rate limit
  tasks/          background execution and recovery
  storage/        storage interface
frontend/src/     React app
samples/          example inputs and outputs
```

The `agents/` folder name is historical. Each module is a single pipeline stage.

## Known limits

- The shared API key ships in the frontend bundle, so anyone with it can list and delete jobs. Real user accounts are the fix.
- Local disk on Render's free tier is lost on redeploy.
- Jobs run inside the web process. Scale needs a queue and workers.
- A job that crashes the process is retried on every restart.
- Rate limit counters are in memory and reset on restart.
- Regenerating an upstream section does not regenerate the sections built from it.

## License

MIT, see [`LICENSE`](LICENSE).
