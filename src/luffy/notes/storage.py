from __future__ import annotations

import array
import sqlite3
from pathlib import Path


def encode_embedding(
        values: list[float],
) -> bytes:
    data = array.array("f", values)
    return data.tobytes()


def decode_embedding(
        data: bytes,
) -> list[float]:
    values = array.array("f")
    values.frombytes(data)
    return values.tolist()


class NotesDB:
    def __init__(self, path: str) -> None:
        db_path = Path(path).expanduser()

        db_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.connection = sqlite3.connect(
            db_path
        )

        self.connection.execute(
            "PRAGMA foreign_keys = ON"
        )

        self._init_schema()

    def _init_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                modified_ns INTEGER NOT NULL,
                size INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL,
                heading TEXT,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                embedding BLOB NOT NULL,

                FOREIGN KEY(path)
                    REFERENCES files(path)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS
                idx_chunks_path
            ON chunks(path);
            """
        )

        self.connection.commit()