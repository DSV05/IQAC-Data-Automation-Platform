"""
Module 7 — RAG Chatbot
=======================
Thin manager around a single on-disk FAISS index shared by every
ingested document. An asyncio lock serializes writes so two uploads
processed at the same time can't corrupt the index file — this is a
single-process safeguard (fine for the one Uvicorn worker this app
runs today; a multi-worker deployment would need a real lock, e.g. Redis).
"""
import asyncio
import math
import os
import re
from collections import Counter
from pathlib import Path

from app.core.config import get_settings
from app.utils.llm_provider import get_embeddings

settings = get_settings()
_write_lock = asyncio.Lock()


def _index_exists() -> bool:
    index_path = Path(settings.RAG_INDEX_DIR) / "index.faiss"
    return index_path.exists()


def _load_or_create(embeddings):
    from langchain_community.vectorstores import FAISS
    from langchain_community.docstore.in_memory import InMemoryDocstore
    import faiss

    if _index_exists():
        return FAISS.load_local(
            settings.RAG_INDEX_DIR, embeddings, allow_dangerous_deserialization=True
        )

    # Bootstrap an empty index sized for the embedding model's output dimension.
    probe_vec = embeddings.embed_query("dimension probe")
    dim = len(probe_vec)
    index = faiss.IndexFlatL2(dim)
    return FAISS(
        embedding_function=embeddings,
        index=index,
        docstore=InMemoryDocstore({}),
        index_to_docstore_id={},
    )


async def add_documents(langchain_docs: list) -> list[str]:
    """Embeds and adds LangChain Document objects to the shared index. Returns their ids."""
    async with _write_lock:
        os.makedirs(settings.RAG_INDEX_DIR, exist_ok=True)
        embeddings = get_embeddings()
        store = await asyncio.to_thread(_load_or_create, embeddings)
        ids = await asyncio.to_thread(store.add_documents, langchain_docs)
        await asyncio.to_thread(store.save_local, settings.RAG_INDEX_DIR)
        return ids


async def delete_ids(ids: list[str]) -> None:
    """Removes vectors by id (e.g. when a document is deleted) and persists the index."""
    if not ids or not _index_exists():
        return
    async with _write_lock:
        embeddings = get_embeddings()
        store = await asyncio.to_thread(_load_or_create, embeddings)
        await asyncio.to_thread(store.delete, ids)
        await asyncio.to_thread(store.save_local, settings.RAG_INDEX_DIR)


_STOP_WORDS = set("a an and are as at be by did do does document for from how in is of on or "
                  "report that the this to was were what which who with".split())


def _terms(text):
    # PDF table cells sometimes join labels to names (e.g. "coordinatorSubrat").
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return re.findall(r"[^\W_]+", text.casefold())


def _keyword_ranking(query, documents):
    terms = set(_terms(query)) - _STOP_WORDS
    if not terms:
        return []
    counts = {}
    frequencies = Counter()
    for row, doc in documents.items():
        hits = Counter(t for t in _terms(doc.page_content) if t in terms)
        if hits:
            counts[row] = hits
            frequencies.update(hits.keys())
    # Rare terms such as an acronym carry more evidence than common report vocabulary.
    weights = {t: math.log1p((len(documents) - n + 0.5) / (n + 0.5))
               for t, n in frequencies.items()}
    return sorted(counts, key=lambda row: sum(weights[t] * n / (n + 1)
                  for t, n in counts[row].items()), reverse=True)


def matching_field_row(question, passage):
    """Recognize an explicit lookup of a PDF heading repeated as a row label."""
    words = " " + " ".join(_terms(question)) + " "
    lines = [line.strip() for line in passage.splitlines() if line.strip()]
    for heading, row in zip(lines, lines[1:]):
        label = _terms(heading)
        if not 2 <= len(label) <= 12 or " " + " ".join(label) + " " not in words:
            continue
        if row.casefold().startswith(heading.casefold() + " "):
            return row
    return None


async def similarity_search(query: str, k: int, document_id: str | None = None):
    """Rank passages by semantic and keyword evidence. Return their original L2 distances."""
    if not _index_exists():
        return []
    embeddings = get_embeddings()
    store = await asyncio.to_thread(_load_or_create, embeddings)

    def search():
        import faiss
        import numpy as np

        # IndexFlatL2 accepts a selector before it chooses the nearest neighbors.
        documents = {}
        for row, key in store.index_to_docstore_id.items():
            doc = store.docstore.search(key)
            if document_id is None or doc.metadata.get("document_id") == document_id:
                documents[row] = doc
        if not documents:
            return []
        rows = np.fromiter(documents, dtype=np.int64)
        selector = faiss.IDSelectorBatch(rows)
        params = faiss.SearchParameters(sel=selector)
        vector = np.asarray([embeddings.embed_query(query)], dtype=np.float32)
        distances, indices = store.index.search(vector, len(rows), params=params)
        distance_by_row = dict(zip(indices[0], distances[0]))
        # Reciprocal rank fusion keeps a strong match from either search in the context.
        scores = {row: 1 / rank for rank, row in enumerate(indices[0], 1)}
        for rank, row in enumerate(_keyword_ranking(query, documents), 1):
            scores[row] += 1 / rank
        field_rows = {row for row, doc in documents.items() if matching_field_row(query, doc.page_content)}
        best = sorted(scores, key=lambda row: (row in field_rows, scores[row]), reverse=True)[:k]
        return [(documents[row], distance_by_row[row]) for row in best]

    return await asyncio.to_thread(search)
