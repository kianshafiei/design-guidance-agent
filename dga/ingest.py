"""Turn Approved Document PDFs into citable chunks: one per numbered paragraph, table or diagram.

    python -m dga.ingest docs/ data/chunks.jsonl

Uses poppler's `pdftotext -layout` page by page, so table columns stay on one line.
Each chunk keeps the paragraph number as printed (e.g. "1.2", "Table 1.1"), the section heading
it falls under, and the page number printed on the page, so an answer can be checked against the
paper document.
"""
from __future__ import annotations
import json
import re
import subprocess
import sys
from pathlib import Path

DOCS = {"ADK.pdf": "K", "ADM1.pdf": "M1", "ADO.pdf": "O"}

NOISE = re.compile(r"ONLINE VERSION|Approved Docu(?:ment)?t? ?[A-Z]?.*edition|^Building Regulations 2010|"
                   r"^\s*Document [A-Z].*edition|^\s*[A-Z]\d(?:\(\d\))?\s*$|^\s*M4\(\d\)\s*$|^\s*\d{1,3}\s*$")
PARA = re.compile(r"^\s{0,12}(\d{1,2}\.\d{1,2})\s{1,8}(?=[A-Z(a-z])")
CAPTION = re.compile(r"^\s{0,16}(Table|Diagram)\s+(\d{1,2}\.\d{1,2})\s+(\S.*)$")
SECTION = re.compile(r"^\s{0,8}(Section\s+\d+:?\s+.*|Appendix\s+[A-Z]:?\s+.*|Requirement\s+[A-Z]\d.*)$")
SUBHEAD = re.compile(r"^\s{0,8}([A-Z][a-z][A-Za-z ,’'()/–-]{3,70})$")
PRINTED_PAGE = re.compile(r"(?:edition\s+(\d{1,3})\s*$)|(?:^\s*(\d{1,3})\s+Approved Docu)")


def pages(pdf: Path) -> list[str]:
    out = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    out = re.sub(r"[\x00-\x08\x0b\x0e-\x1f]", "", out)
    return out.split("\f")


def printed_page(raw: str, fallback: int) -> int:
    for line in raw.splitlines()[:6] + raw.splitlines()[-6:]:
        m = PRINTED_PAGE.search(line)
        if m:
            return int(m.group(1) or m.group(2))
    return fallback


def clean(lines: list[str]) -> str:
    keep = [l.rstrip() for l in lines if l.strip() and not NOISE.search(l)]
    # drop common indentation but keep table column alignment
    ind = min((len(l) - len(l.lstrip()) for l in keep), default=0)
    text = "\n".join(l[ind:] for l in keep)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def chunk_doc(pdf: Path, doc: str) -> list[dict]:
    chunks: list[dict] = []
    section, sub = "", ""
    cur: dict | None = None

    def flush():
        nonlocal cur
        if cur and cur["lines"]:
            text = clean(cur["lines"])
            if len(text) > 25:
                chunks.append({"id": f"{doc}:{cur['ref']}", "doc": doc, "ref": cur["ref"], "title": cur["title"],
                               "page": cur["page"], "text": text})
        cur = None

    for pno, raw in enumerate(pages(pdf), start=1):
        page = printed_page(raw, pno)
        lines = raw.splitlines()
        pending: list[str] = []          # lines since the last boundary, for diagrams drawn above their caption
        for line in lines:
            if NOISE.search(line):
                continue
            m_sec = SECTION.match(line)
            if m_sec and not PARA.match(line):
                flush()
                section, sub = re.sub(r"\s{2,}.*", "", m_sec.group(1)).strip(), ""
                pending = []
                continue
            m_cap = CAPTION.match(line)
            if m_cap and not re.search(r"\b(see|in|of|with)\s*$", line.split(m_cap.group(2))[0]):
                kind, num, title = m_cap.groups()
                title = re.sub(r"\s{2,}.*", "", title).strip()
                if kind == "Table":
                    flush()
                    cur = {"ref": f"Table {num}", "title": f"{title} ({section})", "page": page, "lines": [title]}
                else:   # diagrams: the drawing's text comes before the caption in reading order
                    body = pending if len(pending) < 60 else pending[-60:]
                    flush()
                    cur = {"ref": f"Diagram {num}", "title": f"{title} ({section})", "page": page,
                           "lines": [title] + body}
                    flush()
                pending = []
                continue
            m_par = PARA.match(line)
            if m_par:
                flush()
                ref = m_par.group(1)
                cur = {"ref": ref, "title": f"{section} – {sub}" if sub else section, "page": page, "lines": [line]}
                pending = []
                continue
            m_sub = SUBHEAD.match(line)
            if m_sub and (cur is None or cur["ref"].startswith(("Table", "Diagram")) is False) and len(line.strip()) < 60 \
                    and not line.strip().endswith((".", ",", ";")) and line.strip()[0].isupper() and len(line.split()) <= 9:
                # a short heading line between paragraphs
                if cur and len(cur["lines"]) > 1 and not cur["lines"][-1].strip():
                    flush()
                sub = m_sub.group(1).strip()
            if cur is not None:
                cur["lines"].append(line)
            pending.append(line)
        # paragraphs may run over a page break; tables rarely do
        if cur and cur["ref"].startswith("Table"):
            flush()
    flush()
    # de-duplicate ids (a number can repeat across appendices); keep the longest text
    best: dict[str, dict] = {}
    for c in chunks:
        if c["id"] not in best or len(c["text"]) > len(best[c["id"]]["text"]):
            best[c["id"]] = c
    return [c for c in chunks if best[c["id"]] is c]


def main(src: str = "docs", dst: str = "data/chunks.jsonl"):
    out = []
    for name, doc in DOCS.items():
        cs = chunk_doc(Path(src) / name, doc)
        print(f"{name}: {len(cs)} chunks")
        out += cs
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    Path(dst).write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
