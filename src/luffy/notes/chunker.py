from __future__ import annotations

import re
from dataclasses import dataclass


HEADING_RE = re.compile(
    r"^(#{1,6})\s+(.+?)\s*$"
)


@dataclass(slots=True)
class NoteChunk:
    heading: str
    content: str


def chunk_markdown(
        text: str,
        *,
        max_chars: int,
) -> list[NoteChunk]:
    chunks: list[NoteChunk] = []

    heading_stack: list[str] = []
    current_lines: list[str] = []

    def current_heading() -> str:
        return " > ".join(
            heading_stack
        )

    def flush() -> None:
        nonlocal current_lines

        content = "\n".join(
            current_lines
        ).strip()

        if not content:
            current_lines = []
            return

        for part in _split_large_chunk(
                content,
                max_chars=max_chars,
        ):
            chunks.append(
                NoteChunk(
                    heading=current_heading(),
                    content=part,
                )
            )

        current_lines = []

    for line in text.splitlines():
        match = HEADING_RE.match(line)

        if match:
            flush()

            level = len(match.group(1))
            title = match.group(2).strip()

            heading_stack = (
                heading_stack[: level - 1]
            )

            while len(heading_stack) < level - 1:
                heading_stack.append("")

            if len(heading_stack) == level - 1:
                heading_stack.append(title)
            else:
                heading_stack[level - 1] = title

            continue

        current_lines.append(line)

    flush()

    return chunks


def _split_large_chunk(
        content: str,
        *,
        max_chars: int,
) -> list[str]:
    if len(content) <= max_chars:
        return [content]

    paragraphs = content.split("\n\n")

    result: list[str] = []
    current: list[str] = []
    current_len = 0

    for paragraph in paragraphs:
        paragraph_len = len(paragraph)

        if (
                current
                and current_len + paragraph_len + 2
                > max_chars
        ):
            result.append(
                "\n\n".join(current)
            )
            current = []
            current_len = 0

        current.append(paragraph)
        current_len += paragraph_len + 2

    if current:
        result.append(
            "\n\n".join(current)
        )

    return result