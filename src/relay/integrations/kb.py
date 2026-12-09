"""Local knowledge base for the support agent when Atlas is not configured.

Same interface as ``AtlasRAG`` (``query`` → cited answer with a verification block, ``search`` →
evidence passages), over the markdown files in ``demo/kb``. Retrieval is lexical (BM25-style
term weighting over sections); the answer is written by the LLM from numbered sources.

Confidence is grounding-based and deliberately conservative:
    supported_ratio = (answer sentences supported by cited sources) × (question terms covered by them)
An answer that is fluent but only addresses part of the question (e.g. the KB covers SAML SSO but
the customer asked about SCIM) gets a low ratio, so the support agent routes it to a human.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from relay.llm.client import LLM

_WORD = re.compile(r"[a-z0-9]+")
STOP = {"the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "was", "what", "which", "who", "how", "for",
        "on", "with", "does", "do", "did", "be", "by", "it", "this", "that", "as", "at", "from", "i", "you", "we",
        "our", "your", "my", "me", "can", "could", "should", "would", "will", "there", "any", "if", "is", "not",
        "please", "hi", "hello", "thanks", "thank", "us", "get", "have", "has", "when", "where", "why", "so",
        "use", "using", "there", "their", "them", "they", "its", "into", "about", "need", "want"}


def stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def terms(text: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(text.lower()) if w not in STOP and len(w) > 1]


@dataclass(slots=True)
class Passage:
    doc: str
    title: str
    section: str
    text: str
    tf: Counter[str]


def load_passages(kb_dir: Path) -> list[Passage]:
    out: list[Passage] = []
    for f in sorted(kb_dir.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        m = re.search(r"^#\s+(.+)$", text, re.M)
        title = m.group(1).strip() if m else f.stem
        for chunk in re.split(r"(?m)^##\s+", text)[1:]:
            head, _, body = chunk.partition("\n")
            body = " ".join(body.split())
            if body:
                out.append(Passage(f.name, title, head.strip(), body, Counter(terms(f"{head} {body}"))))
    return out


class LocalKnowledgeBase:
    live = False

    def __init__(self, kb_dir: Path, llm: LLM | None, *, abstain_below: float = 0.34) -> None:
        self.passages = load_passages(kb_dir)
        self.llm = llm
        self.abstain_below = abstain_below
        n = len(self.passages) or 1
        df = Counter(t for p in self.passages for t in p.tf)
        self.idf = {t: math.log(1 + n / c) for t, c in df.items()}
        self.avg_len = sum(sum(p.tf.values()) for p in self.passages) / n

    def _score(self, q: list[str], p: Passage, k1: float = 1.2, b: float = 0.75) -> float:
        dl = sum(p.tf.values())
        s = 0.0
        for t in set(q):
            f = p.tf.get(t, 0)
            if f:
                s += self.idf.get(t, 0.0) * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / self.avg_len))
        return s

    async def search(self, query: str, top_k: int = 6) -> list[dict[str, Any]]:
        q = terms(query)
        ranked = sorted(((self._score(q, p), i, p) for i, p in enumerate(self.passages)), key=lambda x: (-x[0], x[1]))
        return [{"title": p.title, "section_path": p.section, "page_start": None, "doc": p.doc, "text": p.text,
                 "score": round(s, 3)} for s, _, p in ranked[:top_k] if s > 0]

    @staticmethod
    def coverage(question: str, evidence: str) -> float:
        q = set(terms(question))
        return len(q & set(terms(evidence))) / len(q) if q else 0.0

    async def query(self, question: str) -> dict[str, Any]:
        hits = await self.search(question, 3)
        cov = self.coverage(question, " ".join(h["text"] + " " + h["section_path"] for h in hits))
        if not hits or cov < self.abstain_below:
            return {"answer": "I couldn't find this in the knowledge base.", "citations": [], "abstained": True,
                    "verification": {"supported_ratio": 0.0, "question_coverage": round(cov, 3)}}
        sources = "\n".join(f'<source id="{i}" title="{h["title"]} › {h["section_path"]}">\n{h["text"]}\n</source>'
                            for i, h in enumerate(hits, 1))
        answer = hits[0]["text"]
        if self.llm is not None:
            resp = await self.llm.chat("answer", [
                {"role": "system", "content": "Answer the customer's question using ONLY the numbered sources. Cite "
                                              "each sentence with [n]. If the sources don't answer it, say so."},
                {"role": "user", "content": f"{sources}\n\n<question>{question}</question>"}], max_tokens=600)
            answer = resp.content.strip() or answer
        cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 0 < int(n) <= len(hits)}) or [1]
        evidence = " ".join(hits[i - 1]["text"] for i in cited)
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\[\d+\]", "", answer)) if len(s.strip()) > 15]
        supported = [s for s in sentences if self.coverage(s, evidence) >= 0.5]
        grounded = len(supported) / len(sentences) if sentences else 0.0
        q_cov = self.coverage(question, " ".join(hits[i - 1]["text"] + " " + hits[i - 1]["section_path"]
                                                 for i in cited))
        return {"answer": answer, "abstained": False,
                "citations": [{"title": f"{hits[i - 1]['title']} › {hits[i - 1]['section_path']}",
                               "doc": hits[i - 1]["doc"], "page_start": None, "source_id": i} for i in cited],
                "verification": {"supported_ratio": round(grounded * q_cov, 3), "grounded_sentences": round(grounded, 3),
                                 "question_coverage": round(q_cov, 3)}}

    async def aclose(self) -> None:
        return None
