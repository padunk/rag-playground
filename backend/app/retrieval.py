import time
from dataclasses import dataclass, field

from opentelemetry.context import Context

from app.embeddings import Embedder
from app.index import SessionIndex
from app.tracing import fail, set_attrs, stage, start_root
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
    parent: Context | None = None,
) -> Trace:
    if parent is None:
        # Standalone call (/api/retrieve): give the stages a common root instead of two orphan traces.
        root, root_ctx = start_root("rag.retrieve", **{"openinference.span.kind": "CHAIN", "rag.k": k, "rag.multi_query": multi_query, "input.value": query})
        try:
            return retrieve(index, embedder, query, k=k, multi_query=multi_query, parent=root_ctx)
        except Exception:
            fail(root, "retrieval_failed")
            raise
        finally:
            root.end()
    translator: QueryTranslator = RuleBasedMultiQuery() if multi_query else NoTranslation()
    with stage("query.translate", parent, **{"openinference.span.kind": "CHAIN", "rag.translator": translator.name, "rag.multi_query": multi_query}) as sp:
        queries = translator.translate(query)
        set_attrs(sp, **{"rag.query_count": len(queries)})
    with stage("retrieval", parent, **{"openinference.span.kind": "RETRIEVER", "rag.k": k}) as sp:
        t0 = time.perf_counter()
        vectors = embedder.embed(queries)
        t1 = time.perf_counter()
        per_query = index.query(vectors, k)  # one ranked list of Hit-like rows per query
        set_attrs(
            sp,
            **{
                "rag.embed_ms": round((t1 - t0) * 1000, 2),
                "rag.search_ms": round((time.perf_counter() - t1) * 1000, 2),
                "rag.raw_hits": sum(len(r) for r in per_query),
            },
        )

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
