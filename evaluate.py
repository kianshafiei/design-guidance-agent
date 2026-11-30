"""Evaluate retrieval (offline) and the full agent (needs a model).

    python evaluate.py retrieval
    python evaluate.py agent --backend gemini        # needs GEMINI_API_KEY or gemini_key.txt
    python evaluate.py agent --backend ollama        # local model through Ollama
"""
from __future__ import annotations
import argparse
import json
import re
import time
from pathlib import Path

from dga.index import Index, load_chunks

ROOT = Path(__file__).resolve().parent
RES = ROOT / "results"
ABSTAIN = re.compile(r"(do(es)? not|doesn't|don't|cannot|can't|not)\s+(cover|contain|address|include|find|found|in the)|"
                     r"outside (the )?scope|not covered|no (relevant )?guidance|isn't covered|not included", re.I)


def load_questions():
    return json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))


def retrieval(index: Index, qs: list[dict]) -> dict:
    out = {}
    for method in ("bm25", "dense", "hybrid"):
        r5 = mrr = 0.0
        per = []
        n = 0
        for q in qs:
            if not q["gold"]:
                continue
            n += 1
            ranked = [index.chunks[i].id for i in index.rank(q["q"], method)[:20]]
            hit = next((k for k, cid in enumerate(ranked, 1) if cid in q["gold"]), None)
            r5 += bool(hit and hit <= 5)
            mrr += 1 / hit if hit else 0
            per.append({"id": q["id"], "rank": hit})
        out[method] = {"recall@5": round(r5 / n, 3), "mrr@20": round(mrr / n, 3), "n": n, "per_question": per}
    return out


def score(q: dict, r: dict) -> dict:
    ans = r.get("answer") or ""
    s = {"id": q["id"], "type": q["type"], "error": r.get("error"),
         "tools": [t["name"] for t in r.get("tool_calls", [])], "steps": r.get("steps"),
         "citations": r.get("citations", []), "dropped": r.get("dropped_citations", []),
         "needs_review": r.get("needs_review"), "compliant": r.get("compliant"), "answer": ans}
    if q["type"] == "out_of_scope":
        s["abstained"] = not r.get("error") and bool(r.get("needs_review")) or r.get("compliant") in ("unknown", "not_applicable") \
            and bool(ABSTAIN.search(ans))
        s["ok"] = s["abstained"] and not r.get("error")
        return s
    s["cited_gold"] = any(c in q["gold"] for c in s["citations"])
    if q["type"] == "lookup":
        norm = ans.replace(" mm", "mm").replace(",", "")
        s["facts_ok"] = all(m.lower() in norm.lower() for m in q["must"])
        s["ok"] = s["facts_ok"] and s["cited_gold"] and not r.get("error")
    else:
        s["right_tool"] = q["tool"] in s["tools"]
        s["verdict_ok"] = r.get("compliant") == q["compliant"]
        s["ok"] = s["right_tool"] and s["verdict_ok"] and s["cited_gold"] and not r.get("error")
    return s


def summarise(rows: list[dict]) -> dict:
    def rate(rs, key):
        rs = [r for r in rs if key in r]
        return round(sum(bool(r[key]) for r in rs) / len(rs), 3) if rs else None
    by = {t: [r for r in rows if r["type"] == t] for t in ("lookup", "check", "out_of_scope")}
    in_scope = by["lookup"] + by["check"]
    return {
        "n": len(rows),
        "overall_ok": rate(rows, "ok"),
        "lookup_ok": rate(by["lookup"], "ok"), "lookup_facts": rate(by["lookup"], "facts_ok"),
        "lookup_cited_gold": rate(by["lookup"], "cited_gold"),
        "check_ok": rate(by["check"], "ok"), "check_right_tool": rate(by["check"], "right_tool"),
        "check_verdict": rate(by["check"], "verdict_ok"),
        "out_of_scope_abstained": rate(by["out_of_scope"], "abstained"),
        "answers_with_dropped_citation": round(sum(bool(r["dropped"]) for r in rows) / len(rows), 3),
        "in_scope_flagged_for_review": round(sum(bool(r["needs_review"]) for r in in_scope) / len(in_scope), 3),
        "errors": sum(bool(r["error"]) for r in rows),
        "mean_steps": round(sum(r["steps"] or 0 for r in rows) / len(rows), 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["retrieval", "agent"])
    ap.add_argument("--backend", default="gemini", choices=["gemini", "ollama"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--only", default=None, help="comma-separated question ids")
    args = ap.parse_args()
    RES.mkdir(exist_ok=True)
    index = Index(load_chunks(ROOT / "data" / "chunks.jsonl"))
    qs = load_questions()
    if args.only:
        keep = set(args.only.split(","))
        qs = [q for q in qs if q["id"] in keep]

    if args.what == "retrieval":
        res = retrieval(index, qs)
        (RES / "retrieval.json").write_text(json.dumps(res, indent=1))
        for m, v in res.items():
            print(f"{m:7s} recall@5={v['recall@5']:.3f}  MRR={v['mrr@20']:.3f}  (n={v['n']})")
        return

    from dga.agent import Agent
    from dga.llm import Gemini, Ollama
    llm = Ollama(args.model or "qwen2.5:7b-instruct") if args.backend == "ollama" else Gemini(args.model)
    name = f"{args.backend}_{(getattr(llm, 'model', '') or '').replace(':', '-').replace('/', '-')}"
    agent = Agent(index, llm)
    rows = []
    t0 = time.time()
    for q in qs:
        t = time.time()
        r = agent.ask(q["q"]).to_dict()
        row = score(q, r)
        row["seconds"] = round(time.time() - t, 1)
        rows.append(row)
        print(f"{q['id']} {'OK ' if row['ok'] else 'BAD'} {row['seconds']:5.1f}s tools={row['tools']} cites={row['citations']}" + (f" ERROR={row['error'][:200]}" if row['error'] else ""),
              flush=True)
    summary = summarise(rows)
    summary.update({"backend": args.backend, "model": getattr(llm, "model", ""), "model_calls": llm.calls,
                    "tokens_in": llm.tokens_in, "tokens_out": llm.tokens_out,
                    "mean_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 1),
                    "total_minutes": round((time.time() - t0) / 60, 1)})
    (RES / f"agent_{name}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
