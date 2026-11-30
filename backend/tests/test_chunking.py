import pytest

from app.chunking import RecursiveCharacterSplitter, build_splitter


def spans(text, size, overlap, seps=None):
    return [(c.start, c.end) for c in RecursiveCharacterSplitter(size, overlap, seps).split(text)]


def test_empty_and_whitespace_docs_yield_no_chunks():
    assert spans("", 10, 0) == []
    assert spans("  \n\n ", 10, 0) == []


def test_tiny_doc_is_one_chunk():
    assert spans("hello", 100, 10) == [(0, 5)]


def test_doc_exactly_chunk_size_is_one_chunk():
    assert spans("a" * 10, 10, 0) == [(0, 10)]


def test_chunks_never_exceed_size():
    text = "word " * 500
    for c in RecursiveCharacterSplitter(50, 10).split(text):
        assert c.end - c.start <= 50


def test_no_overlap_chunks_tile_the_document():
    text = "alpha beta gamma delta epsilon zeta eta theta " * 5
    s = spans(text, 40, 0)
    assert s[0][0] == 0 and s[-1][1] == len(text)
    for (_, e), (nxt, _) in zip(s, s[1:]):
        assert e == nxt


def test_overlap_is_respected_and_bounded():
    text = " ".join(f"w{i:03d}" for i in range(200))
    s = spans(text, 50, 15)
    assert len(s) > 2
    for (_, e), (nxt, _) in zip(s, s[1:]):
        assert 0 <= e - nxt <= 15
    assert any(e - nxt > 0 for (_, e), (nxt, _) in zip(s, s[1:]))
    assert s[0][0] == 0 and s[-1][1] == len(text)


def test_prefers_paragraph_separator():
    text = "first para here.\n\nsecond para here."
    s = spans(text, 20, 0)
    assert [text[a:b] for a, b in s] == ["first para here.\n\n", "second para here."]


def test_falls_back_to_next_separator_for_long_paragraph():
    text = "one two three four five six seven eight"
    pieces = [text[a:b] for a, b in spans(text, 15, 0)]
    assert "".join(pieces) == text
    assert all(len(p) <= 15 for p in pieces)
    assert all(p.endswith(" ") or p == pieces[-1] for p in pieces)


def test_hard_splits_when_no_separator_matches():
    assert spans("a" * 25, 10, 0) == [(0, 10), (10, 20), (20, 25)]


def test_custom_separator_is_used():
    text = "a|b|c|d"
    s = spans(text, 3, 0, ["|"])
    assert all(b - a <= 3 for a, b in s)
    assert all(text[b - 1] == "|" for a, b in s[:-1])
    assert "".join(text[a:b] for a, b in s) == text


def test_offsets_index_original_text():
    text = "Hello world.\n\nSecond paragraph with more words in it.\nThird line."
    chunks = RecursiveCharacterSplitter(25, 5).split(text)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert all(text[c.start:c.end].strip() for c in chunks)


def test_unicode_text_is_split_by_characters():
    text = "日本語" * 20
    s = spans(text, 7, 0)
    assert all(b - a <= 7 for a, b in s)
    assert "".join(text[a:b] for a, b in s) == text


@pytest.mark.parametrize("size,overlap", [(0, 0), (10, 10), (10, -1), (10, 11)])
def test_invalid_knobs_rejected(size, overlap):
    with pytest.raises(ValueError):
        RecursiveCharacterSplitter(size, overlap)


def test_factory_rejects_unknown_splitter():
    with pytest.raises(ValueError):
        build_splitter("semantic", chunk_size=10, overlap=0, separators=None)


def test_factory_builds_recursive():
    s = build_splitter("recursive_character", chunk_size=10, overlap=0, separators=None)
    assert isinstance(s, RecursiveCharacterSplitter)
