"""HTTP service: the web page and the Revit add-in both call this.

    uvicorn dga.api:app --port 8000
"""
from __future__ import annotations
import os
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import rules
from .agent import Agent
from .index import Index, load_chunks

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="design-guidance-agent")


@lru_cache(1)
def index() -> Index:
    return Index(load_chunks(ROOT / "data" / "chunks.jsonl"))


@lru_cache(1)
def agent() -> Agent:
    from .llm import Gemini, Ollama
    llm = Ollama(os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct")) \
        if os.environ.get("DGA_BACKEND") == "ollama" else Gemini()
    return Agent(index(), llm)


class Ask(BaseModel):
    question: str


class Search(BaseModel):
    query: str
    k: int = 5
    document: str | None = None


@app.get("/health")
def health():
    return {"ok": True, "paragraphs": len(index().chunks)}


@app.post("/search")
def search(s: Search):
    return [{"id": c.id, "ref": c.cite(), "section": c.title, "text": c.text}
            for c in index().search(s.query, k=max(1, min(10, s.k)), doc=s.document)]


@app.get("/paragraph/{cid:path}")
def paragraph(cid: str):
    c = index().get(cid)
    if not c:
        raise HTTPException(404, "unknown id")
    return {"id": c.id, "ref": c.cite(), "section": c.title, "text": c.text}


@app.post("/ask")
def ask(a: Ask):
    r = agent().ask(a.question)
    out = r.to_dict()
    out["sources"] = [{"id": c, "ref": index().get(c).cite()} for c in r.citations if index().get(c)]
    return out


@app.post("/check/stair")
def check_stair(body: dict):
    try:
        return rules.check_stair(**body)
    except (TypeError, ValueError, KeyError) as e:
        raise HTTPException(422, str(e))


@app.post("/check/door")
def check_door(body: dict):
    try:
        return rules.check_door(**body)
    except (TypeError, ValueError, KeyError) as e:
        raise HTTPException(422, str(e))


@app.post("/check/guarding")
def check_guarding(body: dict):
    try:
        return rules.check_guarding(**body)
    except (TypeError, ValueError, KeyError) as e:
        raise HTTPException(422, str(e))


WEB = ROOT / "web" / "dist"
if WEB.exists():
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html")
