"""Tool-calling agent that answers design questions from the Approved Documents.

Loop: the model may call search / read / rule-check tools, and must finish by calling
`final_answer` with the paragraph ids it relied on. The agent then checks those citations
against the paragraphs the tools actually returned in this conversation; anything it cannot
trace is stripped and the answer is flagged for a person to review.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field

from . import rules
from .index import Index

SYSTEM = """You help architects check designs against building regulations. Loaded: England's Approved
Documents (K: stairs, ramps, guarding; M Volume 1: access to dwellings; O: overheating) and Iran's
National Building Regulations Topic 4 (document IR4). Use the jurisdiction of the project; if it is not
stated, assume England and say so.
Rules:
- Use tools. Search before answering; read a paragraph or table in full when a number matters.
- For a yes/no compliance question with measured values, call the matching check_* tool.
- Answer only from tool results. Never quote a dimension you did not see in a tool result.
- If the documents do not cover the question, say so and set needs_review true.
- Finish by calling final_answer. Cite paragraph ids exactly as the tools returned them."""

TOOLS = [
    {"name": "search_guidance",
     "description": "Hybrid keyword + semantic search over Approved Document paragraphs and tables. "
                    "Returns ids, references and text.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string"},
         "document": {"type": "string", "enum": ["K", "M1", "O", "IR4"],
                      "description": "Optional: limit to one Approved Document."},
         "k": {"type": "integer", "description": "Number of results, 1-8 (default 5)."}},
         "required": ["query"]}},
    {"name": "read_paragraph",
     "description": "Return the full text of one paragraph or table by id (e.g. 'K:1.2').",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "check_stair",
     "description": "Check stair rise, going and pitch against Approved Document K.",
     "parameters": {"type": "object", "properties": {
         "stair_type": {"type": "string", "enum": ["private", "utility", "general_access"]},
         "jurisdiction": {"type": "string", "enum": ["england", "iran"], "description": "Default england."},
         "rise_mm": {"type": "number"}, "going_mm": {"type": "number"}},
         "required": ["stair_type", "rise_mm", "going_mm"]}},
    {"name": "check_door",
     "description": "Check a doorway's clear opening width against the corridor width it opens from "
                    "(Approved Document M Vol 1).",
     "parameters": {"type": "object", "properties": {
         "category": {"type": "string", "enum": ["M4(1)", "M4(2)"]},
         "jurisdiction": {"type": "string", "enum": ["england", "iran"], "description": "Default england."},
         "door_role": {"type": "string", "enum": ["internal", "main_entrance"]},
         "clear_width_mm": {"type": "number"},
         "corridor_width_mm": {"type": "number"},
         "approach": {"type": "string", "enum": ["head-on", "not head-on"]}},
         "required": ["category", "clear_width_mm", "corridor_width_mm", "approach"]}},
    {"name": "check_guarding",
     "description": "Check a guarding (balustrade) height against Approved Document K.",
     "parameters": {"type": "object", "properties": {
         "location": {"type": "string", "enum": rules.GUARD_LOCATIONS},
         "jurisdiction": {"type": "string", "enum": ["england", "iran"], "description": "Default england."},
         "height_mm": {"type": "number"}},
         "required": ["location", "height_mm"]}},
    {"name": "final_answer",
     "description": "Finish. Give the answer, the paragraph ids it relies on, and whether a person "
                    "should review it.",
     "parameters": {"type": "object", "properties": {
         "answer": {"type": "string"},
         "citations": {"type": "array", "items": {"type": "string"}},
         "compliant": {"type": "string", "enum": ["yes", "no", "not_applicable", "unknown"]},
         "needs_review": {"type": "boolean"}},
         "required": ["answer", "citations", "compliant", "needs_review"]}},
]


@dataclass
class Result:
    answer: str
    citations: list[str]
    compliant: str
    needs_review: bool
    tool_calls: list[dict] = field(default_factory=list)
    dropped_citations: list[str] = field(default_factory=list)
    seen_ids: list[str] = field(default_factory=list)
    steps: int = 0
    error: str | None = None

    def to_dict(self):
        return self.__dict__


class Agent:
    def __init__(self, index: Index, llm, max_steps: int = 8):
        self.index, self.llm, self.max_steps = index, llm, max_steps

    # ---- tools -------------------------------------------------------------------------
    def _run_tool(self, name: str, args: dict, seen: set) -> dict:
        if name == "search_guidance":
            k = max(1, min(8, int(args.get("k") or 5)))
            hits = self.index.search(args.get("query", ""), k=k, doc=args.get("document"))
            seen.update(h.id for h in hits)
            return {"results": [{"id": h.id, "ref": h.cite(), "section": h.title,
                                 "text": h.text[:900]} for h in hits]}
        if name == "read_paragraph":
            c = self.index.get(args.get("id", ""))
            if not c:
                return {"error": f"no paragraph with id {args.get('id')!r}"}
            seen.add(c.id)
            return {"id": c.id, "ref": c.cite(), "section": c.title, "text": c.text}
        if name in ("check_stair", "check_door", "check_guarding"):
            try:
                out = getattr(rules, name)(**args)
            except (TypeError, ValueError, KeyError) as e:
                return {"error": str(e)}
            seen.update(out.get("sources", []))
            return out
        return {"error": f"unknown tool {name}"}

    # ---- loop --------------------------------------------------------------------------
    def ask(self, question: str) -> Result:
        contents = [{"role": "user", "parts": [{"text": question}]}]
        seen: set[str] = set()
        calls: list[dict] = []
        for step in range(1, self.max_steps + 1):
            try:
                resp = self.llm.generate(contents, tools=TOOLS, system=SYSTEM)
            except RuntimeError as e:
                return Result("", [], "unknown", True, calls, [], sorted(seen), step, str(e))
            cand = (resp.get("candidates") or [{}])[0]
            content = cand.get("content") or {"role": "model", "parts": []}
            parts = content.get("parts") or []
            contents.append(content)                      # keep model turn verbatim (thought signatures)
            fcalls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not fcalls:                                # model answered in plain text
                text = " ".join(p.get("text", "") for p in parts).strip()
                return Result(text, [], "unknown", True, calls, [], sorted(seen), step,
                              None if text else f"empty response ({cand.get('finishReason')})")
            responses = []
            for fc in fcalls:
                name, args = fc.get("name"), fc.get("args") or {}
                calls.append({"name": name, "args": args})
                if name == "final_answer":
                    cites = [c for c in args.get("citations", []) if isinstance(c, str)]
                    ok = [c for c in cites if c in seen]
                    bad = [c for c in cites if c not in seen]
                    return Result(args.get("answer", ""), ok, args.get("compliant", "unknown"),
                                  bool(args.get("needs_review")) or bool(bad) or not ok,
                                  calls, bad, sorted(seen), step)
                out = self._run_tool(name, args, seen)
                responses.append({"functionResponse": {"name": name, "response": out}})
            contents.append({"role": "user", "parts": responses})
        return Result("Stopped: step limit reached.", [], "unknown", True, calls, [], sorted(seen),
                      self.max_steps, "max_steps")
