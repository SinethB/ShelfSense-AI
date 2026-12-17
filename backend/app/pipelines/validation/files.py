"""Upload validation: type, size, structure. Never trusts the client-supplied content type."""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass

import pandas as pd

from app.core.errors import DomainError

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
XLSX_MAGIC = b"PK\x03\x04"


@dataclass(slots=True)
class ValidatedFile:
    filename: str
    extension: str
    sha256: str
    frame: pd.DataFrame


def _safe_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in "._- ").strip()
    return (cleaned or "upload")[:200]


def validate_and_read(filename: str, content: bytes, *, max_bytes: int, max_rows: int) -> ValidatedFile:
    safe = _safe_filename(filename)
    ext = ("." + safe.rsplit(".", 1)[-1].lower()) if "." in safe else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise DomainError("Only .csv and .xlsx files are supported", code="unsupported_file")
    if not content:
        raise DomainError("The file is empty", code="empty_file")
    if len(content) > max_bytes:
        raise DomainError(f"File exceeds the {max_bytes // (1024 * 1024)} MB limit", code="file_too_large", status_code=413)

    if ext == ".xlsx":
        if not content.startswith(XLSX_MAGIC):
            raise DomainError("File content is not a valid .xlsx workbook", code="invalid_file")
        try:
            frame = pd.read_excel(io.BytesIO(content), dtype=str, engine="openpyxl", nrows=max_rows + 1)
        except Exception as exc:  # openpyxl raises many types
            raise DomainError("Could not read the Excel workbook", code="invalid_file") from exc
    else:
        if b"\x00" in content[:4096]:
            raise DomainError("File content is not valid CSV text", code="invalid_file")
        text = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        assert text is not None
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
            sep = dialect.delimiter
        except csv.Error:
            sep = ","
        try:
            frame = pd.read_csv(io.StringIO(text), dtype=str, sep=sep, nrows=max_rows + 1, keep_default_na=False)
        except Exception as exc:
            raise DomainError("Could not parse the CSV file", code="invalid_file") from exc

    if len(frame) > max_rows:
        raise DomainError(f"File has more than {max_rows:,} rows; split it into smaller files", code="too_many_rows")
    frame = frame.dropna(how="all")
    frame.columns = [str(c).strip() for c in frame.columns]
    if frame.empty or not len(frame.columns):
        raise DomainError("The file has no data rows", code="empty_file")
    frame = frame.fillna("")
    return ValidatedFile(safe, ext, hashlib.sha256(content).hexdigest(), frame.reset_index(drop=True))
