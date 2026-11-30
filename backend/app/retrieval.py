from dataclasses import dataclass, field

from app.embeddings import Embedder
from app.index import SessionIndex
from app.translation import NoTranslation, QueryTranslator, RuleBasedMultiQuery


@dataclass
class Hit:
    chunk_id: str
    file_id: str
    file_name: str
    chunk_index: int
    start: int
    end: int
    text: str
    score: float  # cosine similarity, best across the expanded queries
    matched_queries: list[int] = field(default_factory=list)  # indexes into Trace.queries


@dataclass
class Trace:
    queries: list[str]
    k: int
    multi_query: bool
    translator: str
    hits: list[Hit]


def retrieve(
    index: SessionIndex,
    embedder: Embedder,
    query: str,
    *,
    k: int,
    multi_query: bool,
) -> Trace:
    translator: QueryTranslator = RuleBasedMultiQuery() if multi_query else NoTranslation()
    queries = translator.translate(query)
    vectors = embedder.embed(queries)
    per_query = index.query(vectors, k)  # one ranked list of Hit-like rows per query

    best: dict[str, Hit] = {}
    for qi, rows in enumerate(per_query):
        for row in rows:
            hit = best.get(row["chunk_id"])
            if hit is None:
                best[row["chunk_id"]] = Hit(**row, matched_queries=[qi])
            else:
                hit.matched_queries.append(qi)
                hit.score = max(hit.score, row["score"])
    # Stable, deterministic order: score desc, then chunk id.
    hits = sorted(best.values(), key=lambda h: (-h.score, h.chunk_id))[:k]
    return Trace(queries=queries, k=k, multi_query=multi_query, translator=translator.name, hits=hits)
