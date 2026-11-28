import os

from app.errors import UploadError

MAX_BYTES = 5 * 1024 * 1024  # D16: <=5 MB per file
MAX_FILES = 10  # D16: <=10 files per session
ALLOWED_EXTS = {"pdf", "txt", "md"}  # D16
MAX_NAME_LEN = 255
PDF_MAGIC = b"%PDF-"


def display_name(raw: str | None) -> str:
    """Keep only the base name the client sent; the stored path never uses it."""
    name = os.path.basename((raw or "").replace("\\", "/")).strip()
    if not name:
        raise UploadError(400, "missing_name", "The file has no name.")
    stem, ext = os.path.splitext(name)
    if len(ext) >= MAX_NAME_LEN:
        return name[:MAX_NAME_LEN]
    return stem[: MAX_NAME_LEN - len(ext)] + ext


def extension(name: str) -> str:
    return os.path.splitext(name)[1].lower().lstrip(".")


def check_type(name: str, head: bytes) -> str:
    ext = extension(name)
    if ext not in ALLOWED_EXTS:
        raise UploadError(
            400,
            "unsupported_type",
            f"'{name}' is not supported. Upload a PDF, TXT or MD file.",
        )
    if ext == "pdf" and not head.startswith(PDF_MAGIC):
        raise UploadError(
            400,
            "bad_pdf",
            f"'{name}' has a .pdf extension but is not a valid PDF file.",
        )
    return ext


def check_size(name: str, size: int) -> None:
    if size > MAX_BYTES:
        raise UploadError(
            413,
            "too_large",
            f"'{name}' is larger than 5 MB. Split it or upload a smaller file.",
        )


def check_capacity(name: str, existing_names: list[str], count: int) -> None:
    if name in existing_names:
        raise UploadError(
            409,
            "duplicate",
            f"A file named '{name}' is already in this session. Rename it or remove the other copy.",
        )
    if count >= MAX_FILES:
        raise UploadError(
            400,
            "too_many_files",
            f"This session already holds {MAX_FILES} files, the maximum. Start a new session to upload more.",
        )
