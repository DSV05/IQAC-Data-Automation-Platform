"""
Module 7 — RAG Chatbot
=======================
Extracts per-page text from a PDF so it can be chunked and embedded.
Kept as a thin wrapper around pypdf so the rest of the ingestion
pipeline doesn't care which PDF library is underneath.
"""
import io
import re
import subprocess
from pathlib import Path


class PDFExtractionError(Exception):
    pass


def _table_rows(layout: str) -> list[str]:
    """Label cells in aligned, single-line tables with a textual header row."""
    headers = []
    rows = []
    for line in layout.splitlines():
        if not line.strip():
            continue
        cells = list(re.finditer(r"\S+(?: \S+)*", line.expandtabs()))
        if len(cells) < 2:
            headers = []
            continue
        if headers and len(cells) == len(headers) and all(
            abs(cell.start() - header.start()) <= 3
            for cell, header in zip(cells, headers)
        ):
            rows.append(" | ".join(
                f"{header.group()}: {cell.group()}" for header, cell in zip(headers, cells)
            ))
        else:
            headers = cells if all(any(c.isalpha() for c in cell.group()) for cell in cells) else []
    return rows


def _prepare_ocr_image(rendered: bytes) -> tuple[bytes, bool]:
    """Clear long grid strokes that can hide entire rows from Tesseract."""
    import numpy as np
    from PIL import Image

    gray = np.array(Image.open(io.BytesIO(rendered)).convert("L"))
    strokes = []
    for pixels, minimum in ((gray.T, max(65, gray.shape[0] // 25)),
                            (gray, max(80, gray.shape[1] // 10))):
        segments = []
        for index, mask in enumerate(pixels < 150):
            edges = np.flatnonzero(np.diff(mask, prepend=False, append=False))
            for start, end in edges.reshape(-1, 2):
                if end - start >= minimum:
                    segments.append((index, start, end))
        if not segments:
            return rendered, False
        strokes.append((pixels, segments))
    for pixels, segments in strokes:
        for index, start, end in segments:
            pixels[index, start:end] = 255
    output = io.BytesIO()
    Image.fromarray(gray).save(output, format="PNG")
    return output.getvalue(), True


def _ocr_page(path: Path, number: int) -> str:
    try:
        rendered = subprocess.run(
            ["pdftoppm", "-f", str(number), "-l", str(number), "-singlefile",
             "-scale-to", "2400", "-gray", str(path.resolve())],
            capture_output=True, check=True, timeout=60,
        )
        image, has_grid = _prepare_ocr_image(rendered.stdout)
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6" if has_grid else "3",
             "-c", "preserve_interword_spaces=1"],
            input=image, capture_output=True, check=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PDFExtractionError(
            f"OCR could not read page {number}. Upload a searchable PDF or check the OCR installation."
        ) from exc
    return result.stdout.decode("utf-8").strip()


def extract_pages(file_path: str | Path) -> list[str]:
    """
    Returns a list of strings, one per page, in page order (index 0 = page 1).
    Pages without a text layer are rendered and read using English OCR.
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(file_path))
    except Exception as exc:  # noqa: BLE001
        raise PDFExtractionError(f"Could not open PDF: {exc}") from exc

    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:  # noqa: BLE001
            raise PDFExtractionError("PDF is password-protected and could not be opened.") from exc

    pages: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        if text.strip():
            try:
                layout = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                layout = ""
        else:
            text = layout = _ocr_page(Path(file_path), number)
        rows = _table_rows(layout)
        pages.append("\n\n".join([*rows, text.strip()]).strip())

    if not any(p for p in pages):
        raise PDFExtractionError(
            "No readable text was found in this PDF after text extraction and OCR."
        )

    return pages
