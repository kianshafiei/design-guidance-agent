"""Thin client for the Gemini REST API with function calling.

Kept to the raw REST shape on purpose: the same request/response format is used by the C#
Revit add-in, so both sides of the project speak one protocol.
"""
from __future__ import annotations
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def load_key() -> str:
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    for p in (Path.cwd() / "gemini_key.txt", Path.home() / "Downloads" / "gemini_key.txt"):
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    raise RuntimeError("Set GEMINI_API_KEY or put the key in gemini_key.txt")


class Gemini:
    def __init__(self, model: str | None = None, key: str | None = None, min_interval: float = 4.5):
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.key = key or load_key()
        self.min_interval = min_interval      # free tier is rate-limited per minute
        self._last = 0.0
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def generate(self, contents: list, tools: list | None = None, system: str | None = None,
                 temperature: float = 0.0) -> dict:
        body = {"contents": contents, "generationConfig": {"temperature": temperature}}
        if tools:
            body["tools"] = [{"functionDeclarations": tools}]
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        data = json.dumps(body).encode()
        for attempt in range(6):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(API.format(model=self.model), data=data, method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "x-goog-api-key": self.key})
            self._last = time.time()
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    out = json.loads(r.read())
                self.calls += 1
                u = out.get("usageMetadata", {})
                self.tokens_in += u.get("promptTokenCount", 0)
                self.tokens_out += u.get("candidatesTokenCount", 0)
                return out
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")[:300]
                if e.code in (429, 500, 503) and attempt < 5:
                    time.sleep(min(60, 8 * 2 ** attempt))
                    continue
                raise RuntimeError(f"Gemini HTTP {e.code}: {msg}") from None
        raise RuntimeError("Gemini: retries exhausted")


class Ollama:
    """Local model through Ollama's /api/chat, adapted to the same Gemini-shaped interface.

    Lets the same agent run fully offline, so project documents never leave the machine.
    """

    def __init__(self, model: str = "qwen2.5:7b-instruct", host: str = "http://localhost:11434"):
        self.model, self.host = model, host
        self.calls = self.tokens_in = self.tokens_out = 0

    @staticmethod
    def _to_messages(contents, system):
        msgs = [{"role": "system", "content": system}] if system else []
        for c in contents:
            for p in c.get("parts", []):
                if "text" in p:
                    msgs.append({"role": "user" if c["role"] == "user" else "assistant", "content": p["text"]})
                elif "functionCall" in p:
                    fc = p["functionCall"]
                    msgs.append({"role": "assistant", "content": "",
                                 "tool_calls": [{"function": {"name": fc["name"], "arguments": fc.get("args", {})}}]})
                elif "functionResponse" in p:
                    fr = p["functionResponse"]
                    msgs.append({"role": "tool", "content": json.dumps(fr["response"]), "tool_name": fr["name"]})
        return msgs

    def generate(self, contents, tools=None, system=None, temperature=0.0):
        body = {"model": self.model, "stream": False, "options": {"temperature": temperature, "num_ctx": 16384},
                "messages": self._to_messages(contents, system)}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        req = urllib.request.Request(self.host + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                out = json.loads(r.read())
        except urllib.error.URLError as e:
            raise RuntimeError(f"Ollama: {e}") from None
        self.calls += 1
        self.tokens_in += out.get("prompt_eval_count", 0)
        self.tokens_out += out.get("eval_count", 0)
        m = out.get("message", {})
        parts = [{"functionCall": {"name": tc["function"]["name"], "args": tc["function"].get("arguments") or {}}}
                 for tc in m.get("tool_calls") or []]
        if not parts and m.get("content"):
            parts = [{"text": m["content"]}]
        return {"candidates": [{"content": {"role": "model", "parts": parts}}]}


class Scripted:
    """Replays fixed model turns. Used by the unit tests so they run offline and for free."""

    def __init__(self, turns: list[dict]):
        self.turns = list(turns)
        self.calls = 0
        self.seen: list[list] = []

    def generate(self, contents, tools=None, system=None, temperature=0.0):
        self.calls += 1
        self.seen.append(json.loads(json.dumps(contents)))
        parts = self.turns.pop(0)
        return {"candidates": [{"content": {"role": "model", "parts": parts}}]}
