"""Recognize uploaded files by their content, so a PDF chosen as a CSV is caught before import."""

from __future__ import annotations

import hashlib
from pathlib import Path

KINDS = {
    "clarity_csv": "Clarity CSV export",
    "clarity_pdf": "Clarity PDF report",
    "labs_csv": "Lab results CSV",
}


def detect_kind(head: bytes) -> str | None:
    """Guess the upload kind from the first few KB of the file. None when it is not recognized."""
    if head.lstrip().startswith(b"%PDF-"):
        return "clarity_pdf"
    text = head.decode("utf-8-sig", errors="ignore").lstrip()
    first = text.splitlines()[0].casefold() if text else ""
    if "timestamp (yyyy-mm-ddthh:mm:ss)" in first or ("event type" in first and "glucose value" in first):
        return "clarity_csv"
    columns = [c.strip().strip('"') for c in first.split(",")]
    if {"collected", "analyte", "value"} <= set(columns):
        return "labs_csv"
    return None


def file_facts(path: str | Path) -> tuple[int, str, bytes]:
    """Size, sha256 and the first 8 KB of a file."""
    digest = hashlib.sha256()
    size = 0
    head = b""
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            if not head:
                head = chunk[:8192]
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest(), head
