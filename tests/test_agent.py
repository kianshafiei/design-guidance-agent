from pathlib import Path
import pytest
from dga.agent import Agent
from dga.index import Index, load_chunks
from dga.llm import Scripted

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def index():
    return Index(load_chunks(ROOT / "data" / "chunks.jsonl"))


def fc(name, **args):
    return [{"functionCall": {"name": name, "args": args}}]


def test_search_finds_stair_table(index):
    ids = [c.id for c in index.search("maximum rise and minimum going of a private stair", k=5)]
    assert "K:Table 1.1" in ids


def test_loop_keeps_only_seen_citations(index):
    llm = Scripted([
        fc("check_stair", stair_type="private", rise_mm=225, going_mm=230),
        fc("final_answer", answer="No: 225 mm exceeds the 220 mm maximum rise.",
           citations=["K:Table 1.1", "K:9.9"], compliant="no", needs_review=False),
    ])
    r = Agent(index, llm).ask("Is a 225 mm rise OK?")
    assert r.citations == ["K:Table 1.1"]
    assert r.dropped_citations == ["K:9.9"]
    assert r.needs_review is True            # an untraceable citation forces review
    assert [t["name"] for t in r.tool_calls] == ["check_stair", "final_answer"]
    # the tool result was sent back to the model as a functionResponse
    sent = llm.seen[1][-1]["parts"][0]["functionResponse"]
    assert sent["name"] == "check_stair" and sent["response"]["compliant"] is False


def test_tool_errors_are_returned_not_raised(index):
    llm = Scripted([
        fc("check_door", category="M4(9)", clear_width_mm=800, corridor_width_mm=900, approach="head-on"),
        fc("final_answer", answer="Unknown category.", citations=[], compliant="unknown", needs_review=True),
    ])
    r = Agent(index, llm).ask("?")
    assert "error" in llm.seen[1][-1]["parts"][0]["functionResponse"]["response"]
    assert r.needs_review


def test_step_limit(index):
    llm = Scripted([fc("search_guidance", query="stairs")] * 3)
    r = Agent(index, llm, max_steps=3).ask("loop forever")
    assert r.error == "max_steps"
