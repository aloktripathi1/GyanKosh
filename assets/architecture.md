# Architecture

![GyanKosh architecture](./architecture.png)

Source: [`architecture.svg`](./architecture.svg). Rebuild with `rsvg-convert -w 1800 architecture.svg -o architecture.png`.

GyanKosh is a **fixed, multi-stage LLM pipeline**, not a multi-agent system. No stage chooses the next step or talks to another stage. Tool-use is forced only to get schema-valid output. It also does no retrieval: there are no embeddings or vector store, each stage receives its inputs directly.

| Stage | Runs on | Input |
|---|---|---|
| 1 Parse | code (Sonnet vision for scanned pages only) | uploaded file |
| 2 Classify | Haiku | first 12,000 characters |
| 3 Extract knowledge | Haiku, one call per 60,000-character batch | full text |
| 4 Plan periods | Sonnet | classification, extraction |
| 5-7 Lessons, activities, assessments | Sonnet, parallel | plan, extraction |
| 8 Learning gaps | Sonnet, parallel | extraction |
| 9 Validate | code | all of the above |
| 10 Publish | code | all of the above |

Classification, planning and the four generation stages never see the raw document beyond what is listed. Tiering and parallelism are in `llm/client.py` and `orchestrator/pipeline.py`.

## What the grounding guarantee is, and is not

- Checked: each extracted quote exists at its recorded position in the parsed text, and each generated item cites at least one extracted item.
- Not checked: that the extracted item's summary, or the generated prose, actually follows from the quote. Fuzzy citation matching can also miss a dropped "not". A teacher still has to review.
- Answer keys: MCQ structure and numerical arithmetic are checked. Whether the expression models the question correctly, or the marked MCQ option is the right one, is not.

## Known limits

- One shared API key, visible in the frontend bundle. Anyone with it can list and delete every job. Real fix: user accounts.
- Local disk on Render's free tier is lost on redeploy, so a job interrupted before parsing finishes cannot be recovered.
- Jobs run inside the web process. Real scale needs a queue and separate workers.
- A job that crashes the process would be retried on every restart (no attempt counter yet).
- Rate limit counters are in memory and reset on restart.
- Regenerating an upstream section does not regenerate the sections built from it.
