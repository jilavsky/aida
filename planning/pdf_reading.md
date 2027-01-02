# AIDA — reading PDFs from the web, and PDF extraction quality

**Status: proposal, 2027-01-02. Items 1–3 are in `TODO.md` §2; item 4 is a
spike, listed in `TODO.md` §5 until decided.** No code yet.

This document answers two questions:

1. Why did an agent in the Paper-reviews workspace conclude it "cannot read
   PDFs", when `read_file` has read PDFs since Phase 6?
2. Is AIDA's PDF extraction falling behind current PDF-to-Markdown tools?

The short version: **local PDFs are fine; web PDFs have no path.**
`fetch_url` returns a PDF's raw bytes as text, there is no tool that saves a
URL to disk, and the model is never told which PDF library its scripts can
import. Fixing `fetch_url` (item 1) and two tool descriptions (item 2) closes
the failure. Separately, **PyMuPDF 2.x is already installed for every new
user**, with new required dependencies, and it ships a Markdown extractor
that is a real improvement for tables and units (item 4). The scanned-page
side (vision-model conversion, shipped 2026-11-21) is current.

---

## 1. What happened

Conversation "Jhih-Min Lin scientific performance review" (Paper-reviews
workspace, Splash profile, `python_interpreter: null`,
`script_timeout_seconds: 30`). The task needed the NSRRC 2024 annual report,
a 180-page, 13.6 MB PDF on a slow server in Taiwan. The agent tried, in order
(message seq 91–119):

| Step | Tool | Result |
|---|---|---|
| 1 | `Tavily-web-search__tavily_extract` on the PDF URL | Query-focused excerpts only, not the publication list |
| 2 | `browser-mcp__browser` goto the PDF | Empty text |
| 3 | `run_python_script` with `import pypdf` / `PyPDF2` | `ModuleNotFoundError`. The script ran under AIDA's own Python, which **has** `pymupdf` 2.3 and `pymupdf4llm`; the model guessed the wrong library |
| 4 | `run_command`: `which pdftotext pdfinfo mutool qpdf` | None installed |
| 5 | `run_python_script`: `urllib` download, then `read_file` | Killed at 30 s. The model asked for 120 s; the workspace cap wins |
| 6 | `fetch_url` on the PDF | `%PDF-1.6 … xref 0000000017 00000 n …`: the binary decoded as UTF-8, cut at 20,000 characters |

The agent's reasoning was sound: step 5 ("a direct download will let the
file reader extract the reports") is exactly the right plan. Every route to
it was blocked by AIDA, not by the environment or by context length.

### The gaps

- **`fetch_url` is HTML/text only** (`workspace/web.py`, `_fetch_sync`). Any
  other content type is decoded as text anyway. Its description says "Fetch
  a web page *or document*", which invites exactly step 6.
- **No tool saves a URL to a file.** The only route is a script, which is
  bounded by the workspace script timeout and needs its own write.
- **The model does not know `pymupdf` is importable.**
  `coding/tools.py::_available_packages_note` lists only `numpy`, `scipy`,
  `matplotlib`, `h5py`.
- **Nothing says "use `read_file` for documents".** The `read_file`
  description lists the formats but not that it is the preferred route over
  a script.

---

## 2. Proposed work

### Item 1 — `fetch_url` handles documents

When the response is a document `read_file` can read, save it and return its
extracted text instead of the bytes.

- **Detect** by `Content-Type` (`application/pdf`, the Office types) *and* by
  content, since many servers send PDFs as `application/octet-stream`:
  `%PDF-` magic, or a `.pdf`/`.docx`/… suffix on the final URL path.
- **Save** the body to the conversation's attachments folder (the same
  place GUI attachments go), under the URL's file name, de-duplicated.
  Stream it to disk; do not hold it in memory.
- **Read** it through the same function `read_file` uses, so it gets the
  readers, vision-model conversion of scanned pages, the missing-equation
  note and offset/length paging for free. Return the first window of text
  plus a line such as `Saved to <path> (180 pages). Continue with
  read_file(path=..., offset=...).`
- **Never return binary as text.** An unsupported non-text type returns an
  error naming the content type and size.
- **Limits.** A separate byte cap for documents (about 100 MB, against the
  4 MB for HTML). The current 15 s is a socket timeout, not a total one,
  which is right for a slow server; add an overall ceiling of a few minutes
  for documents.
- **Safety.** The fetch already asks for confirmation; the write goes
  through `SafetyGuard.authorize_write` like any other. Headless runs keep
  today's behaviour (the confirmation decides).
- **Tests** against a local HTTP server serving a small PDF with each of
  `application/pdf`, `application/octet-stream` and no content type, plus a
  binary that is not a document.

**To decide:** the attachments folder or the workspace's target folder, and
whether a conversation with no attachments folder yet creates one (it
should: the GUI already does this on first attach).

### Item 2 — tell the model which route to take

Two small description changes, no behaviour change:

- `read_file`: "Use this, not a script, to read PDF/DOCX/XLSX/PPTX files; it
  handles long documents in parts and scanned pages."
- `_available_packages_note`: also name `pymupdf` (as "pymupdf, for PDFs")
  when it is importable in AIDA's own Python. Same rule as today: say
  nothing for a workspace `python_interpreter`, whose packages AIDA cannot
  see cheaply.
- `fetch_url`: once item 1 ships, "Fetch a web page, or a PDF/Office
  document, and return its readable text; documents are also saved."

### Item 3 — decide the PyMuPDF version

The `docs` extra says `pymupdf>=1.24` with no upper bound, so every new
install now gets PyMuPDF 2.3. In 2.x:

- the layout model (formerly the `pymupdf_layout` package) is part of
  `pymupdf` itself, and `pymupdf_layout` is an empty shim;
- `pymupdf` **requires** `onnxruntime` (85 MB installed), `numpy`,
  `networkx`, `psutil`, `pyyaml`, `tabulate` and `pymupdf4llm`;
- the licence is unchanged: AGPL-3.0 or Artifex commercial, as for 1.x.

Options:

- **Accept 2.x deliberately:** require `pymupdf>=2.3`, note the new
  transitive weight in `pyproject.toml` and `planning/DESIGN.md` §8, and
  correct AGENTS.md ("NumPy is an optional soft import") for installs with
  the `docs` extra. This makes item 4 free.
- **Cap at `<2`:** keeps the install small, closes off item 4.

Either way, check `onnxruntime` wheels exist for every platform CI covers
(Python 3.11–3.13 on macOS arm64, Windows x64, Linux x64) before tagging a
release.

### Item 4 — spike: Markdown extraction for PDFs with a text layer

`pymupdf4llm.to_markdown()` (already installed with PyMuPDF 2.x) compared
with today's `page.get_text()` on *Altering the Microstructure of Conjugated
Polymers in Solution via Microwave Irradiation* (Macromolecules 2025, 11
pages, two-column). Options used: `header=False, footer=False,
use_ocr=False`, link URLs stripped afterwards.

| | `get_text()` (today) | `pymupdf4llm` |
|---|---|---|
| Tables | One cell per line, structure lost | Markdown tables; numeric rows correct, multi-line headers partly garbled |
| Units and exponents | `0.45 cm2 V−1 s−1` | `cm<sup>2</sup> V<sup>−1</sup> s<sup>−1</sup>` |
| Structure | Flat text, running heads mixed in | Section headings; running heads and footers dropped |
| Reading order (two-column) | Correct on this paper | Correct on this paper |
| Size | 56,491 characters | 56,995 characters (67,106 with link URLs) |
| Time | 0.06 s | 2.9–3.8 s, about 0.3 s per page |
| Glitches | — | Lost spaces in some headings (`RESULTSANDDISCUSSION`) |

The table and exponent gains matter for scientific reading: a unit that
loses its exponent is a wrong number. The costs:

- **Speed.** A 180-page report would take about 50 s. It needs a cache
  keyed by content hash, like `~/.aida/cache/ocr`, and probably a page
  threshold above which it falls back to plain text or runs in the
  background.
- **Merging.** Use `page_chunks=True` so each page can be replaced by its
  vision-model conversion where `pdf_pages_to_convert` selects it, and keep
  the missing-equation and dropped-images notes.
- **OCR.** Always pass `use_ocr=False`; scanned pages stay with AIDA's
  vision-model route, which is better and already configured.
- **Link noise.** Strip link URLs (or keep only DOIs).

**Spike scope:** run both extractors over 5–10 documents: two-column
papers with tables (ACS, IUCr, APS), a long facility report, a proposal PDF,
a slide deck saved as PDF. Judge table fidelity, reading order and units by
eye; measure time. If Markdown wins, add it behind a setting
(`pdf_text_mode: plain | markdown`, default decided by the spike) for
`read_file`, attachments and knowledge-base ingestion, where headings would
also give better chunk boundaries.

### Not proposed

- **docling, marker, MinerU, olmOCR, nougat in-tree.** All need PyTorch and
  model weights; the decision in `planning/completed/document_images.md`
  ("never in-tree") still holds. Anyone who wants one can run it as an MCP
  server or from a workspace `python_interpreter`.
- **A higher default script timeout.** Item 1 removes the reason the agent
  needed one.
- **System PDF tools** (`pdftotext`, `mutool`). Not installable through pip
  on every platform, and unnecessary once item 1 exists.
