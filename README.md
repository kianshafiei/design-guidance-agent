# design-guidance-agent

**Ask a design question in plain English and get an answer from the Approved Documents, with the clause numbers it actually read.**

On UK housing projects, architects keep checking designs against the Approved Documents: stair rise and going (Part K), guarding heights (K), door and hall widths for accessible homes (Part M), and overheating (Part O). Today this is done by hand, by searching PDFs and reading tables, and mistakes usually surface late, at building control or on site.

This project is an agent that does that lookup and the arithmetic, and can show where every number came from. It also serves as the back end for [revit-agent](https://github.com/kianshafiei/revit-agent), which runs the same checks inside Revit.

![web page](results/web_ui.jpg)

*The web page: the answer, the verified source, and the cited table open beside it (a live run with Gemini).*

![results](results/results.png)

## What it does

```
question ──► Gemini (function calling) ──► tools ──► final_answer(answer, citations, compliant, needs_review)
                    ▲                        │
                    └──── tool results ◄─────┘
tools: search_guidance · read_paragraph · check_stair · check_door · check_guarding
```

1. **Reads the real documents.** `dga/ingest.py` turns three Approved Documents (K 2013; M Vol 1 2015 with 2016 amendments; O 2021) into 334 citable chunks, one per numbered paragraph, table or diagram. Each chunk keeps its printed page number and section. Ten clauses of Iran's National Building Regulations, Topic 4 (1396 edition: stairs, corridors, main doors, guarding) are transcribed from the scanned original, with the Persian text kept beside an English translation.
2. **Hybrid search.** BM25 finds exact terms ("M4(2)", "going"). MiniLM embeddings through ONNX find paragraphs that use different words. Reciprocal rank fusion merges the two.
3. **Numbers are never left to the model.** Compliance limits live in `dga/rules.py`, grouped by jurisdiction (England, Iran), copied from Table 1.1 and Diagram 3.1 of K, Tables 1.1 and 2.1 of M, and Mabhas 4 clauses 4-5-1-7-1, 4-7-1-1-6, 4-5-1-5-1 and 4-9-9-1-1. An unknown jurisdiction is refused rather than guessed. The tests check every limit against the text of the ingested chunk, so a typo in a rule fails the build.
4. **Citations are verified.** The agent must finish by calling `final_answer` with the ids it relied on. Any id that no tool returned during that conversation is removed, and the answer is flagged for review.
5. **Two back ends, one protocol.** The agent uses Gemini through its REST function-calling API, or a local model through Ollama, so project documents can stay on the machine. The C# Revit add-in speaks the same protocol.
6. **FastAPI service and a TypeScript page.** The page shows the answer, the tool calls, and the cited paragraphs (click one to read it). The service serves that page plus `/ask`, `/search` and `/check/*`.

## Results

**Test set.** 42 questions: 30 lookups, 9 compliance checks with measured values, and 3 out-of-scope questions (Part L, fire escape, ceiling height). Every question has the expected clause ids (`data/questions.json`).

**Retrieval** (the right clause in the top 5):

| Method | Recall@5 | MRR |
|---|---|---|
| Keyword (BM25) | 0.80 | 0.69 |
| Semantic (MiniLM) | 0.80 | 0.59 |
| **Hybrid (RRF)** | **0.95** | **0.72** |

*(Re-run after adding the Iran clauses; the agent results below were measured before that addition.)*

**Full agent.** An answer counts as correct only if it contains the right figures **and** cites a correct clause, or, for checks, gives the right verdict from the right tool **and** cites the right clause.

| | Gemini 3.5 Flash-Lite (cloud) | Qwen2.5 7B (local, Ollama) |
|---|---|---|
| Lookups correct | **87%** (26/30) | 47% (14/30) |
| Compliance checks correct | **100%** (9/9) | **100%** (9/9) |
| Out-of-scope questions refused | 100% (3/3) | 100% (3/3) |
| All questions | **90%** (38/42) | 62% (26/42) |
| Answers with an untraceable citation | 0 | 2 |
| Mean time per question | 17 s | 31 s (laptop CPU) |

What the numbers say:
- **Deterministic tools carry the compliance checks.** Even a 7B local model got all 9 verdicts right, because the arithmetic is done in code and the model only has to choose the tool and pass the measurements. This is the design choice that matters most for trust.
- **Lookups depend on the model.** The local model often called a rule-check tool when a lookup was needed, or answered without reading the table. A practice could run the local model for project-confidential checks and a cloud model for general guidance questions.
- **Gemini's four misses, read by hand:**
  - *q03, a real error.* It said Part K has no 2R + G rule, although the rule is a footnote to Table 1.1, which it had retrieved.
  - *q21, partly the scorer's fault.* It answered from the stepped-approach paragraph (1.8) instead of the entrance-door paragraph (1.14). The figure was right but the clause was not the expected one.
  - *q22.* It hit the 8-step limit while searching.
  - *q24.* The answer was correct but it cited nothing, so the agent flagged it for review automatically.

## Limits

- **Optimistic test set.** I wrote the 42 questions after reading the documents, so treat the scores as optimistic. Practitioners' real questions would be harder.
- **One annotator.** The expected clauses are my judgement, so a different clause that also supports the answer counts as wrong (q21).
- **Model choice was forced.** Gemini's larger Flash models returned "high demand" errors on the day, so the evaluation uses Flash-Lite. The model name is a setting (`GEMINI_MODEL`).
- **Narrow coverage.** Three Approved Documents for England plus ten transcribed clauses of Iran's Topic 4. It covers no other Parts, no Welsh or Scottish guidance, and no British Standards referenced from the documents. This is a design aid, not a compliance sign-off.

## Run it

```bash
pip install -r requirements.txt
python scripts/get_model.py && python scripts/get_docs.py
python -m dga.ingest docs data/chunks.jsonl      # needs poppler's pdftotext
python -m pytest -q tests                        # 27 tests, offline
python evaluate.py retrieval
python evaluate.py agent --backend gemini        # GEMINI_API_KEY or gemini_key.txt
python evaluate.py agent --backend ollama        # local model
uvicorn dga.api:app --port 8000                  # web page at http://127.0.0.1:8000
```

The Approved Documents are © Crown copyright, published under the Open Government Licence v3.0.
