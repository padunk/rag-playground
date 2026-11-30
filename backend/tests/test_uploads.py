import io

import pytest
from pypdf import PdfReader, PdfWriter

from app.uploads import MAX_BYTES, MAX_FILES
from tests.helpers import blank_pdf, make_text_pdf


def upload(client, name, data, mime="application/octet-stream"):
    return client.post("/api/files", files={"file": (name, data, mime)})


# --- format -----------------------------------------------------------------

def test_rejects_unsupported_extension(client):
    r = upload(client, "virus.exe", b"MZ")
    assert r.status_code == 400
    assert r.json()["code"] == "unsupported_type"
    assert "PDF, TXT or MD" in r.json()["message"]


def test_rejects_pdf_extension_without_pdf_magic(client):
    r = upload(client, "fake.pdf", b"just text")
    assert r.status_code == 400
    assert r.json()["code"] == "bad_pdf"


def test_accepts_txt_and_md(client):
    assert upload(client, "notes.txt", b"hello").status_code == 201
    assert upload(client, "README.MD", b"# hi").status_code == 201


# --- size -------------------------------------------------------------------

def test_accepts_file_exactly_at_size_cap(client):
    r = upload(client, "big.txt", b"a" * MAX_BYTES)
    assert r.status_code == 201
    assert r.json()["size"] == MAX_BYTES


def test_rejects_file_one_byte_over_size_cap(client):
    r = upload(client, "big.txt", b"a" * (MAX_BYTES + 1))
    assert r.status_code == 413
    assert r.json()["code"] == "too_large"
    assert "5 MB" in r.json()["message"]


# --- count ------------------------------------------------------------------

def test_allows_ten_files_and_rejects_the_eleventh(client):
    for i in range(MAX_FILES):
        assert upload(client, f"doc{i}.txt", b"x").status_code == 201
    r = upload(client, "one-too-many.txt", b"x")
    assert r.status_code == 400
    assert r.json()["code"] == "too_many_files"
    assert len(client.get("/api/files").json()) == MAX_FILES


# --- duplicates -------------------------------------------------------------

def test_rejects_duplicate_name_in_same_session(client):
    assert upload(client, "a.txt", b"one").status_code == 201
    r = upload(client, "a.txt", b"two")
    assert r.status_code == 409
    assert r.json()["code"] == "duplicate"


# --- extraction -------------------------------------------------------------

def test_txt_and_md_text_is_extracted_to_disk(client, data_dir):
    rec = upload(client, "notes.md", "héllo wörld".encode()).json()
    assert rec["chars"] == len("héllo wörld")
    stored = list((data_dir / "sessions").rglob(f"{rec['id']}.txt"))
    assert stored and stored[0].read_text(encoding="utf-8") == "héllo wörld"


def test_non_utf8_text_is_rejected(client):
    r = upload(client, "latin.txt", "café".encode("latin-1"))
    assert r.status_code == 422
    assert r.json()["code"] == "not_utf8"


def test_pdf_text_is_extracted(client):
    r = upload(client, "paper.pdf", make_text_pdf("Retrieval augmented generation"))
    assert r.status_code == 201
    body = r.json()
    assert body["ext"] == "pdf"
    assert body["chars"] > 0


def test_pdf_without_text_is_rejected(client):
    r = upload(client, "scan.pdf", blank_pdf())
    assert r.status_code == 422
    assert r.json()["code"] == "no_text"


def test_owner_password_only_pdf_is_accepted(client):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_text_pdf("readable"))))
    writer.encrypt(user_password="", owner_password="owner-only")
    buf = io.BytesIO()
    writer.write(buf)
    r = upload(client, "restricted.pdf", buf.getvalue())
    assert r.status_code == 201


def test_corrupt_pdf_is_rejected(client):
    r = upload(client, "broken.pdf", b"%PDF-1.4\ngarbage that is not a pdf")
    assert r.status_code == 422
    assert r.json()["code"] == "unreadable_pdf"


def test_rejected_upload_is_not_stored(client):
    upload(client, "scan.pdf", blank_pdf())
    assert client.get("/api/files").json() == []


def test_list_reflects_accepted_files(client):
    upload(client, "a.txt", b"alpha")
    upload(client, "b.md", b"beta")
    names = [f["name"] for f in client.get("/api/files").json()]
    assert names == ["a.txt", "b.md"]


def test_long_name_keeps_its_extension(client):
    r = upload(client, "x" * 300 + ".pdf", make_text_pdf("long name"))
    assert r.status_code == 201
    assert r.json()["name"] == "x" * 251 + ".pdf"


def test_client_path_components_are_stripped(client, data_dir):
    r = upload(client, "../../etc/evil.txt", b"x")
    assert r.status_code == 201
    assert r.json()["name"] == "evil.txt"
    assert not any(p.name == "evil.txt" for p in data_dir.rglob("*"))
