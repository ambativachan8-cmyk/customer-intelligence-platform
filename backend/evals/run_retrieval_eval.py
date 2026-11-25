"""Retrieval evaluation: hit@1 / hit@3 on labelled questions, refusal rate on off-topic ones.

Usage: python evals/run_retrieval_eval.py   (from backend/)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.intelligence import retrieval  # noqa: E402

DATA = json.loads((Path(__file__).parent / "retrieval_eval.json").read_text(encoding="utf-8"))


def run() -> dict:
    hit1 = hit3 = 0
    misses = []
    for case in DATA["answerable"]:
        cites = [h["citation"] for h in retrieval.search(case["q"], k=3)]
        hit1 += bool(cites[:1] == [case["expect"]])
        hit3 += case["expect"] in cites
        if case["expect"] not in cites:
            misses.append({"q": case["q"], "expected": case["expect"], "got": cites})
    refused = sum(not retrieval.answer(q)["grounded"] for q in DATA["unanswerable"])
    n = len(DATA["answerable"])
    return {"questions": n, "hit@1": round(hit1 / n, 3), "hit@3": round(hit3 / n, 3),
            "off_topic_refusal": round(refused / len(DATA["unanswerable"]), 3), "misses": misses}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
