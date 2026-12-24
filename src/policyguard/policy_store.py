from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from .models import PolicyClause

TOKEN_RE = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset({
    "the", "a", "an", "of", "to", "in", "for", "on", "and", "or", "is", "are",
    "be", "as", "by", "with", "that", "this", "from", "at", "it", "i", "my",
    "can", "will", "would", "please", "want", "get", "me", "have", "been",
})


def _tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]


def _parse_frontmatter(raw: str) -> tuple[dict[str, object], str, int]:
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, raw, 1
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, raw, 1
    meta: dict[str, object] = {}
    for line in lines[1:end_idx]:
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            meta[key] = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
        else:
            meta[key] = val.strip('"').strip("'")
    body = "\n".join(lines[end_idx + 1 :])
    return meta, body, end_idx + 2


class PolicyStore:
    """Loads versioned Markdown policy documents with line-accurate sections."""

    def __init__(self, policies_dir: Path) -> None:
        self.policies_dir = Path(policies_dir)
        self.clauses: list[PolicyClause] = []
        self._load()

    def _load(self) -> None:
        self.clauses.clear()
        for path in sorted(self.policies_dir.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            meta, body, body_start_line = _parse_frontmatter(raw)
            policy_id = str(meta.get("policy_id", path.stem))
            version = str(meta.get("version", "1.0"))
            policy_key = f"{policy_id}@{version}"
            status = str(meta.get("status", "active")).lower()
            effective_from = str(meta.get("effective_from", "1970-01-01"))
            effective_until = str(meta.get("effective_until", ""))
            superseded_by = str(meta.get("superseded_by", ""))
            title = str(meta.get("title", policy_id))
            raw_tags = meta.get("tags", [])
            tags = tuple(str(t).lower() for t in raw_tags) if isinstance(raw_tags, list) else ()

            section_name = "Overview"
            buf: list[tuple[int, str]] = []
            for offset, line in enumerate(body.splitlines()):
                line_no = body_start_line + offset
                if line.startswith("## "):
                    self._flush(
                        buf, policy_key, policy_id, version, status,
                        effective_from, effective_until, superseded_by,
                        title, section_name, tags, path.name,
                    )
                    buf = []
                    section_name = line[3:].strip()
                elif line.startswith("# "):
                    continue
                elif line.strip():
                    buf.append((line_no, line.strip()))
            self._flush(
                buf, policy_key, policy_id, version, status,
                effective_from, effective_until, superseded_by,
                title, section_name, tags, path.name,
            )

    def _flush(
        self,
        buf: list[tuple[int, str]],
        policy_key: str,
        policy_id: str,
        version: str,
        status: str,
        effective_from: str,
        effective_until: str,
        superseded_by: str,
        title: str,
        section: str,
        tags: tuple[str, ...],
        source_file: str,
    ) -> None:
        if not buf:
            return
        text = " ".join(line for _, line in buf)
        self.clauses.append(
            PolicyClause(
                policy_key=policy_key,
                policy_id=policy_id,
                version=version,
                status=status,
                effective_from=effective_from,
                effective_until=effective_until,
                superseded_by=superseded_by,
                title=title,
                section=section,
                text=text,
                tags=tags,
                source_file=source_file,
                line_start=buf[0][0],
                line_end=buf[-1][0],
            )
        )

    def is_effective(self, clause: PolicyClause, as_of_date: str) -> bool:
        if clause.status != "active":
            return False
        if clause.effective_from and as_of_date < clause.effective_from:
            return False
        if clause.effective_until and as_of_date > clause.effective_until:
            return False
        return True

    def get_by_key(self, policy_key: str, section_prefix: str = "") -> PolicyClause | None:
        for clause in self.clauses:
            if clause.policy_key == policy_key:
                if not section_prefix or clause.section.lower().startswith(section_prefix.lower()):
                    return clause
        return None

    def get_policy_clauses(self, policy_key: str) -> list[PolicyClause]:
        return [c for c in self.clauses if c.policy_key == policy_key]

    def search(
        self,
        query: str,
        *,
        as_of_date: str = "2026-12-24",
        include_superseded: bool = False,
        top_k: int = 5,
    ) -> list[tuple[PolicyClause, float]]:
        candidates = (
            list(self.clauses)
            if include_superseded
            else [c for c in self.clauses if self.is_effective(c, as_of_date)]
        )
        if not candidates:
            return []
        q_tokens = _tokenize(query)
        if not q_tokens:
            return [(c, 0.0) for c in candidates[:top_k]]

        doc_tokens = [
            _tokenize(f"{c.title} {c.section} {' '.join(c.tags)} {c.text}")
            for c in candidates
        ]
        n_docs = len(doc_tokens)
        avgdl = sum(len(d) for d in doc_tokens) / max(n_docs, 1)
        df: Counter[str] = Counter()
        for toks in doc_tokens:
            for tok in set(toks):
                df[tok] += 1

        k1 = 1.5
        b = 0.75
        scored: list[tuple[PolicyClause, float]] = []
        for clause, toks in zip(candidates, doc_tokens):
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for qt in q_tokens:
                if qt not in tf:
                    continue
                idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
                num = tf[qt] * (k1 + 1.0)
                den = tf[qt] + k1 * (1.0 - b + b * (dl / max(avgdl, 1.0)))
                score += idf * (num / den)
            if score > 0:
                scored.append((clause, round(score, 4)))

        scored.sort(key=lambda pair: (-pair[1], pair[0].policy_key, pair[0].section))
        return scored[:top_k]

    def verify_quote_exists(self, policy_key: str, quote: str, *, allow_superseded: bool = False, as_of_date: str = "2026-12-24") -> bool:
        norm_quote = " ".join(quote.split())
        if not norm_quote:
            return False
        for clause in self.clauses:
            if clause.policy_key != policy_key:
                continue
            if not allow_superseded and not self.is_effective(clause, as_of_date):
                return False
            if norm_quote in " ".join(clause.text.split()):
                return True
        return False
