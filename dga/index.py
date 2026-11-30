"""Hybrid search over Approved Document paragraphs.

Keyword search (BM25) finds exact terms such as "M4(2)" or "going"; semantic search
(all-MiniLM-L6-v2 through ONNX) finds paragraphs that use different words from the question.
The two rankings are merged with reciprocal rank fusion, which needs no score calibration.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from .embed import Embedder

TOKEN = re.compile(r"[a-z0-9]+(?:\([0-9]\))?")
STOP = set("""a an and are as at be by for from has have if in into is it its of on or that the
their there these this to was were which will with should may can not no""".split())


def tokenize(s: str) -> list[str]:
    return [t for t in TOKEN.findall(s.lower()) if t not in STOP]


@dataclass
class Chunk:
    id: str          # e.g. "K:1.2" or "M1:Table 2.1"
    doc: str         # "K", "M1", "O"
    ref: str         # paragraph / table reference as printed
    title: str       # section heading
    page: int
    text: str

    def cite(self) -> str:
        names = {"K": "Approved Document K", "M1": "Approved Document M Vol 1", "O": "Approved Document O",
                 "IR4": "Iran National Building Regulations, Topic 4"}
        return f"{names.get(self.doc, self.doc)}, {self.ref} (p.{self.page})"


def load_chunks(path: Path) -> list[Chunk]:
    return [Chunk(**json.loads(l)) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


class Index:
    def __init__(self, chunks: list[Chunk], embedder: Embedder | None = None, rrf_k: int = 60):
        self.chunks = chunks
        self.by_id = {c.id: c for c in chunks}
        self.rrf_k = rrf_k
        self.emb = embedder or Embedder()
        docs = [f"{c.title}. {c.ref}. {c.text}" for c in chunks]
        self.bm25 = BM25Okapi([tokenize(d) for d in docs])
        self.vecs = self.emb.encode(docs)

    def _mask(self, doc: str | None) -> np.ndarray:
        if not doc:
            return np.ones(len(self.chunks), bool)
        return np.array([c.doc == doc for c in self.chunks])

    def rank(self, q: str, method: str = "hybrid", doc: str | None = None) -> list[int]:
        mask = self._mask(doc)
        kw = self.bm25.get_scores(tokenize(q))
        dn = self.vecs @ self.emb.encode([q])[0]
        if method == "bm25":
            s = kw
        elif method == "dense":
            s = dn
        else:
            r_kw = np.empty(len(kw), int); r_kw[np.argsort(-kw, kind="stable")] = np.arange(len(kw))
            r_dn = np.empty(len(dn), int); r_dn[np.argsort(-dn, kind="stable")] = np.arange(len(dn))
            s = 1 / (self.rrf_k + r_kw) + 1 / (self.rrf_k + r_dn)
        s = np.where(mask, s, -np.inf)
        return [int(i) for i in np.argsort(-s, kind="stable") if mask[i]]

    def search(self, q: str, k: int = 5, doc: str | None = None, method: str = "hybrid") -> list[Chunk]:
        return [self.chunks[i] for i in self.rank(q, method, doc)[:k]]

    def get(self, cid: str) -> Chunk | None:
        return self.by_id.get(cid)
