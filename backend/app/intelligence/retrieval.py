"""Grounded knowledge retrieval: BM25 over policy and SOP sections, with citations.

Answers are extractive: every sentence returned comes from a cited knowledge-base section.
When the best match is below the confidence threshold the service says so instead of
guessing, the same evidence-gating pattern used in AI News Intel.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .. import config

KB_DIR = config.DATA_DIR / "kb"
MIN_SCORE = 2.0
MIN_TERMS = 2
STOP = set("a an the and or of to in on for is are be it its this that with by as at from your you we our "
           "i my me can will do does not no if when what how why which within up after before into than then "
           "must may should only every all any".split())
_TOKEN = re.compile(r"[a-z0-9]+")


# Small domain thesaurus: customer wording -> policy wording (applied to queries only).
SYNONYMS = {
    "late": ["delay"], "parcel": ["package"], "broken": ["damag"], "bill": ["charg"], "code": ["otp"],
    "money": ["refund"], "laptop": ["electronic"], "phone": ["mobile"], "cover": ["warranty"],
    "stop": ["defect"], "deliver": ["delivery"], "crash": ["error"],
}


def _stem(t: str) -> str:
    for suf in ("ing", "ied", "ed", "es", "s"):
        if len(t) > len(suf) + 2 and t.endswith(suf):
            t = t[: -len(suf)] + ("y" if suf == "ied" else "")
            break
    if len(t) > 3 and t[-1] == t[-2] and t[-1] not in "aeiou":  # stopp -> stop, gett -> get
        t = t[:-1]
    if len(t) > 4 and t.endswith("e"):  # arrive -> arriv, matching arrived -> arriv
        t = t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in STOP and len(t) >= 2]


def expand(tokens: list[str]) -> list[str]:
    out = list(tokens)
    for t in tokens:
        out += SYNONYMS.get(t, [])
    return out


@dataclass(frozen=True)
class Section:
    doc: str
    title: str
    text: str

    @property
    def citation(self) -> str:
        return f"{self.doc}#{self.title}"


def _split(path: Path) -> list[Section]:
    sections, title, buf = [], None, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if title and buf:
                sections.append(Section(path.stem, title, " ".join(buf).strip()))
            title, buf = line[3:].strip(), []
        elif title and line.strip() and not line.startswith("#"):
            buf.append(line.strip())
    if title and buf:
        sections.append(Section(path.stem, title, " ".join(buf).strip()))
    return sections


@lru_cache(maxsize=1)
def index() -> tuple[list[Section], list[Counter], dict[str, int], float]:
    paths = sorted(KB_DIR.glob("*.md")) + ([config.POLICY_PATH] if config.POLICY_PATH.exists() else [])
    secs = [s for p in paths for s in _split(p)]
    tfs = [Counter(tokenize(s.title + " " + s.text)) for s in secs]
    df: Counter = Counter()
    for tf in tfs:
        df.update(tf.keys())
    avg = sum(sum(tf.values()) for tf in tfs) / max(len(tfs), 1)
    return secs, tfs, dict(df), avg


def search(query: str, k: int = 3) -> list[dict]:
    secs, tfs, df, avg = index()
    q = expand(tokenize(query))
    n, k1, b = len(secs), 1.5, 0.75
    scored = []
    for sec, tf in zip(secs, tfs):
        length = sum(tf.values())
        s = 0.0
        for term in q:
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            s += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * length / avg))
        if s > 0:
            scored.append((s, sec))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [{"citation": sec.citation, "doc": sec.doc, "section": sec.title, "score": round(s, 3),
             "text": sec.text} for s, sec in scored[:k]]


def _best_sentences(text: str, query: str, limit: int = 2) -> list[str]:
    q = set(tokenize(query))
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    ranked = sorted(sents, key=lambda s: len(q & set(tokenize(s))), reverse=True)
    keep = [s for s in ranked[:limit] if q & set(tokenize(s))]
    return keep or sents[:1]


def answer(query: str, k: int = 3) -> dict:
    """Extractive, cited answer; refuses below MIN_SCORE."""
    hits = search(query, k)
    if hits:  # evidence must share at least MIN_TERMS distinct query terms, not one incidental word
        q = set(expand(tokenize(query)))
        top = next(sec for sec in index()[0] if sec.citation == hits[0]["citation"])
        hits[0]["matched_terms"] = sorted(q & set(tokenize(top.title + " " + top.text)))
    if not hits or hits[0]["score"] < MIN_SCORE or len(hits[0]["matched_terms"]) < MIN_TERMS:
        return {"query": query, "grounded": False, "confidence": "insufficient",
                "answer": "No approved policy covers this question. Escalate to a team lead instead of guessing.",
                "citations": [h["citation"] for h in hits]}
    top = hits[0]["score"]
    used = [h for h in hits if h["score"] >= max(MIN_SCORE, top * 0.6)][:2]
    parts = [f"{s} [{h['citation']}]" for h in used for s in _best_sentences(h["text"], query)]
    return {"query": query, "grounded": True, "confidence": "high" if top >= 6 else "medium",
            "answer": " ".join(parts), "citations": [h["citation"] for h in used], "matches": hits}
