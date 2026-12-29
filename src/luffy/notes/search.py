from __future__ import annotations

import math

from ollama import Client

from ..config import Settings
from .storage import (
    NotesDB,
    decode_embedding,
)


def cosine_similarity(
        a: list[float],
        b: list[float],
) -> float:
    dot = sum(
        x * y
        for x, y in zip(a, b)
    )

    norm_a = math.sqrt(
        sum(x * x for x in a)
    )

    norm_b = math.sqrt(
        sum(y * y for y in b)
    )

    if norm_a == 0 or norm_b == 0:
        return 0.0

    return dot / (
            norm_a * norm_b
    )


class NotesSearch:
    def __init__(
            self,
            settings: Settings,
            client: Client,
    ) -> None:
        self.settings = settings
        self.client = client

        self.db = NotesDB(
            settings.notes.index_path
        )

    def search(
            self,
            query: str,
            limit: int | None = None,
    ) -> list[dict]:
        limit = (
                limit
                or self.settings.notes.search_limit
        )

        response = self.client.embed(
            model=self.settings.embedding_model,
            input=query,
            options={"num_ctx": self.settings.embedding_context_length},
        )

        query_embedding = (
            response.embeddings[0]
        )

        results = []

        rows = self.db.connection.execute(
            """
            SELECT
                path,
                heading,
                chunk_index,
                content,
                embedding
            FROM chunks
            """
        )

        for row in rows:
            score = cosine_similarity(
                query_embedding,
                decode_embedding(row[4]),
            )

            results.append(
                {
                    "path": row[0],
                    "heading": row[1],
                    "chunk_index": row[2],
                    "content": row[3],
                    "score": score,
                }
            )

        results.sort(
            key=lambda item: item["score"],
            reverse=True,
        )

        return results[:limit]