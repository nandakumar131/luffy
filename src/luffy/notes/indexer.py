# src/luffy/notes/indexer.py

from __future__ import annotations

from pathlib import Path

from ollama import Client

from ..config import Settings
from .chunker import chunk_markdown
from .storage import NotesDB, encode_embedding


class NotesIndexer:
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

    def sync(self) -> dict[str, int]:
        discovered: set[str] = set()

        stats = {
            "unchanged": 0,
            "updated": 0,
            "added": 0,
            "removed": 0,
            "chunks": 0,
        }

        for root_value in self.settings.notes.paths:
            root = Path(root_value).expanduser()

            if not root.exists():
                continue

            for path in root.rglob("*"):
                if not path.is_file():
                    continue

                if path.suffix not in self.settings.notes.extensions:
                    continue

                absolute = str(path.resolve())
                discovered.add(absolute)

                stat = path.stat()

                row = self.db.connection.execute(
                    """
                    SELECT modified_ns, size
                    FROM files
                    WHERE path = ?
                    """,
                    (absolute,),
                ).fetchone()

                if (
                        row
                        and row[0] == stat.st_mtime_ns
                        and row[1] == stat.st_size
                ):
                    stats["unchanged"] += 1
                    continue

                is_new = row is None

                count = self._index_file(
                    path,
                    stat.st_mtime_ns,
                    stat.st_size,
                )

                if is_new:
                    stats["added"] += 1
                else:
                    stats["updated"] += 1

                stats["chunks"] += count

        existing = {
            row[0]
            for row in self.db.connection.execute(
                "SELECT path FROM files"
            )
        }

        for missing in existing - discovered:
            self.db.connection.execute(
                "DELETE FROM files WHERE path = ?",
                (missing,),
            )
            stats["removed"] += 1

        self.db.connection.commit()

        return stats

    def _index_file(
            self,
            path: Path,
            modified_ns: int,
            size: int,
    ) -> int:
        text = path.read_text(
            encoding="utf-8",
            errors="replace",
        )

        chunks = chunk_markdown(
            text,
            max_chars=self.settings.notes.chunk_max_chars,
        )

        absolute = str(path.resolve())

        self.db.connection.execute(
            "DELETE FROM chunks WHERE path = ?",
            (absolute,),
        )

        self.db.connection.execute(
            """
            INSERT INTO files (
                path,
                modified_ns,
                size
            )
            VALUES (?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                modified_ns = excluded.modified_ns,
                size = excluded.size
            """,
            (
                absolute,
                modified_ns,
                size,
            ),
        )

        if not chunks:
            self.db.connection.commit()
            return 0

        inputs = [
            f"Heading: {chunk.heading}\n\n{chunk.content}"
            for chunk in chunks
        ]

        response = self.client.embed(
            model=self.settings.embedding_model,
            input=inputs,
            options={"num_ctx": self.settings.embedding_context_length},
        )

        for index, (chunk, embedding) in enumerate(
                zip(
                    chunks,
                    response.embeddings,
                    strict=True,
                )
        ):
            self.db.connection.execute(
                """
                INSERT INTO chunks (
                    path,
                    heading,
                    chunk_index,
                    content,
                    embedding
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    absolute,
                    chunk.heading,
                    index,
                    chunk.content,
                    encode_embedding(embedding),
                ),
            )

        self.db.connection.commit()

        return len(chunks)