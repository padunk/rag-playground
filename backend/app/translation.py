import re
from typing import Protocol

# Heads-up for ticket 06: an LLM-backed MultiQuery slots in behind this same protocol (D2).
STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it of on or that the this to was "
    "what when where which who whom why with you your about into than then there these those".split()
)


class QueryTranslator(Protocol):
    name: str

    def translate(self, query: str) -> list[str]:
        """Return the queries to run, original first, de-duplicated."""
        ...


class NoTranslation:
    name = "none"

    def translate(self, query: str) -> list[str]:
        return [query]


class RuleBasedMultiQuery:
    """Deterministic, LLM-free multi-query: the original plus keyword-focused rewrites."""

    name = "multi_query_rules"

    def translate(self, query: str) -> list[str]:
        words = re.findall(r"[\w'-]+", query.lower())
        keywords = [w for w in words if w not in STOPWORDS]
        candidates = [query.strip()]
        if keywords:
            candidates.append(" ".join(keywords))
            candidates.append("information about " + " ".join(keywords))
        seen: set[str] = set()
        out = []
        for q in candidates:
            if q and q not in seen:
                seen.add(q)
                out.append(q)
        return out
