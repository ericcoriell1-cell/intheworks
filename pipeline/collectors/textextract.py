"""Text extraction shared by every collector.

The PDF text layer first; OCR (OCRmyPDF, falling back to Tesseract per page) only for pages
with almost no text. Word (.docx) files are read directly. PDFs are never kept.
"""
import os
import pathlib
import re
import subprocess
import tempfile
import zipfile
from xml.etree import ElementTree

PAGE_BREAK = "\f"  # form feed between pages in .txt files, so page numbers can be recovered


def page_texts(path):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    try:
        return [page.get_textpage().get_text_range() for page in pdf]
    finally:
        pdf.close()


def ocr_pdf(src, dest, cfg):
    """OCR only the pages that have no text layer (--skip-text). Needs ocrmypdf + tesseract."""
    cmd = [cfg.get("ocrmypdf_command", "ocrmypdf"), "--skip-text", "--output-type", "pdf",
           "--invalidate-digital-signatures",  # we only keep the text, never the OCR'd PDF
           "--optimize", "0", "-l", cfg.get("ocr_language", "eng"), "--quiet",
           "--jobs", str(cfg.get("ocr_jobs") or os.cpu_count() or 1), str(src), str(dest)]
    subprocess.run(cmd, check=True, timeout=cfg.get("ocr_timeout_seconds", 3600),
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def ocr_pages_directly(pdf_path, page_numbers, cfg):
    """Fallback when ocrmypdf rejects a file (e.g. damaged JPEG2000 images): render each
    page with pdfium and run tesseract on it directly."""
    import pypdfium2 as pdfium
    out = {}
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        with tempfile.TemporaryDirectory() as td:
            for i in page_numbers:
                img = pathlib.Path(td) / f"p{i}.png"
                pdf[i].render(scale=300 / 72).to_pil().save(img)
                r = subprocess.run([cfg.get("tesseract_command", "tesseract"), str(img), "stdout",
                                    "-l", cfg.get("ocr_language", "eng")],
                                   capture_output=True, timeout=300)
                if r.returncode == 0:
                    out[i] = r.stdout.decode(errors="replace")
    finally:
        pdf.close()
    return out


def extract_text(pdf_path, cfg):
    """Return (pages, info). Pages with almost no text are OCR'd if OCR is on."""
    info = {"pages": 0, "ocr_pages": 0, "error": None}
    try:
        pages = page_texts(pdf_path)
    except Exception as e:
        info["error"] = f"could not open PDF: {e.__class__.__name__}"
        return [], info
    info["pages"] = len(pages)
    min_chars = cfg.get("ocr_min_chars_per_page", 25)
    blank = [i for i, t in enumerate(pages) if len(t.strip()) < min_chars]
    if blank and cfg.get("ocr", True):
        with tempfile.TemporaryDirectory() as td:
            ocr_out = pathlib.Path(td) / "ocr.pdf"
            try:
                ocr_pdf(pdf_path, ocr_out, cfg)
                redone = page_texts(ocr_out)
                for i in blank:
                    if i < len(redone) and len(redone[i].strip()) > len(pages[i].strip()):
                        pages[i] = redone[i]
                        info["ocr_pages"] += 1
            except FileNotFoundError:
                info["error"] = "ocrmypdf not installed; scanned pages left blank"
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                try:
                    redone = ocr_pages_directly(pdf_path, blank, cfg)
                    for i, t in redone.items():
                        if len(t.strip()) > len(pages[i].strip()):
                            pages[i] = t
                            info["ocr_pages"] += 1
                    info["ocr_method"] = "tesseract fallback"
                except Exception as e2:
                    info["error"] = f"ocr failed: {e.__class__.__name__}; fallback failed: {e2}"
    return pages, info


def docx_text(path):
    """Paragraph text of a .docx file, without extra dependencies."""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    paras = []
    for p in root.iter(ns + "p"):
        t = "".join(x.text or "" for x in p.iter(ns + "t"))
        paras.append(t)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(paras)).strip()


def extract_any(path, cfg):
    """Return (text, info) for a downloaded PDF or .docx. Pages are joined with PAGE_BREAK."""
    suffix = pathlib.Path(path).suffix.lower()
    if suffix == ".pdf":
        pages, info = extract_text(path, cfg)
        return PAGE_BREAK.join(pages), info
    if suffix == ".docx":
        try:
            return docx_text(path), {"pages": None, "ocr_pages": 0, "error": None}
        except Exception as e:
            return "", {"pages": None, "ocr_pages": 0, "error": f"could not read docx: {e.__class__.__name__}"}
    return "", {"pages": None, "ocr_pages": 0, "error": f"unsupported file type {suffix}"}
