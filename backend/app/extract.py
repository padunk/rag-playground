import io

from pypdf import PasswordType, PdfReader

from app.errors import UploadError


def extract_text(name: str, ext: str, data: bytes) -> str:
    if ext in ("txt", "md"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise UploadError(
                422,
                "not_utf8",
                f"'{name}' is not UTF-8 text. Save it as UTF-8 and upload again.",
            ) from None

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
            raise UploadError(
                422, "encrypted_pdf", f"'{name}' is password-protected. Upload an unlocked copy."
            )
        text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except UploadError:
        raise
    except Exception as exc:
        raise UploadError(
            422,
            "unreadable_pdf",
            f"'{name}' could not be read as a PDF. Check that the file is not damaged.",
        ) from exc

    if not text:
        raise UploadError(
            422,
            "no_text",
            f"'{name}' has no extractable text. Scanned or image-only PDFs are not supported yet.",
        )
    return text
