from dataclasses import dataclass
from typing import Protocol

DEFAULT_SEPARATORS = ["\n\n", "\n", " ", ""]


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int
    end: int


class Splitter(Protocol):
    def split(self, text: str) -> list[Chunk]: ...


class RecursiveCharacterSplitter:
    def __init__(
        self,
        chunk_size: int,
        overlap: int,
        separators: list[str] | None = None,
    ) -> None:
        if chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be >= 0 and smaller than chunk_size")
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.separators = list(DEFAULT_SEPARATORS if separators is None else separators)
        if "" not in self.separators:
            self.separators.append("")

    def _pieces(self, text: str, start: int, end: int, seps: list[str]) -> list[tuple[int, int]]:
        if end - start <= self.chunk_size:
            return [(start, end)]
        sep_idx = next(
            (i for i, s in enumerate(seps) if s == "" or text.find(s, start, end) != -1),
            len(seps) - 1,
        )
        sep = seps[sep_idx]
        rest = seps[sep_idx + 1 :]
        if sep == "":
            return [
                (i, min(i + self.chunk_size, end))
                for i in range(start, end, self.chunk_size)
            ]
        out: list[tuple[int, int]] = []
        pos = start
        while pos < end:
            hit = text.find(sep, pos, end)
            stop = end if hit == -1 else hit + len(sep)
            out.extend(self._pieces(text, pos, stop, rest))
            pos = stop
        return out

    def split(self, text: str) -> list[Chunk]:
        if not text.strip():
            return []
        pieces = self._pieces(text, 0, len(text), self.separators)
        spans: list[tuple[int, int]] = []
        window: list[tuple[int, int]] = []
        for piece in pieces:
            if window and piece[1] - window[0][0] > self.chunk_size:
                spans.append((window[0][0], window[-1][1]))
                while window and (
                    window[-1][1] - window[0][0] > self.overlap
                    or piece[1] - window[0][0] > self.chunk_size
                ):
                    window.pop(0)
            window.append(piece)
        if window:
            spans.append((window[0][0], window[-1][1]))
        kept = [(s, e) for s, e in spans if text[s:e].strip()]
        return [Chunk(index=i, start=s, end=e) for i, (s, e) in enumerate(kept)]


SPLITTERS = {"recursive_character": RecursiveCharacterSplitter}


def build_splitter(
    kind: str, *, chunk_size: int, overlap: int, separators: list[str] | None
) -> Splitter:
    try:
        factory = SPLITTERS[kind]
    except KeyError:
        raise ValueError(f"unknown splitter: {kind}") from None
    return factory(chunk_size, overlap, separators)
