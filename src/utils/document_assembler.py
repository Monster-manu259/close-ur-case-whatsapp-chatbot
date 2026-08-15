"""
assemble_document() — plain function, NOT an agent (CLAUDE.md §6.8, §10).

Pure formatting logic with zero LLM reasoning: order the sections 1-14
(skipping any that did not apply), apply consistent headings and spacing, and
render the final Markdown document.

Sections that ran out of verification retries are still included, but carry a
visible review banner — silently shipping unverified prose would defeat the
verifier loop, and silently dropping the section would leave a hole with no
explanation.
"""

from __future__ import annotations

import os

from src.models.graph_state import GraphState
from src.models.sections import (
    STATUS_NEEDS_HUMAN_REVIEW,
    STATUS_VERIFIED,
    applicable_sections,
    section_heading,
)

_REVIEW_BANNER = (
    "> ⚠️ **Needs human review** — this section could not be automatically "
    "verified against the codebase.\n>\n> _{notes}_"
)


def _project_title(state: GraphState) -> str:
    """
    Human-facing project name for the document title.

    Prefers the repo/zip name captured at ingestion time over the job folder's
    path, since the job folder is named after job_id (a UUID), not the source.
    """
    snapshot = state.project_snapshot or {}
    name = snapshot.get("project_name")
    if name:
        return name
    root = snapshot.get("root_path") or state.source_path
    return (os.path.basename(str(root).rstrip("/\\")) if root else "") or "Project"


def assemble_document(state: GraphState) -> str:
    """Render the final Markdown document from the verified section drafts."""
    parts: list[str] = [f"# {_project_title(state)} — Project Documentation", ""]

    for section_id in applicable_sections(state.section_plan):
        record = state.sections.get(section_id) or {}
        draft = (record.get("draft") or "").strip()
        status = record.get("status")

        parts.append(f"## {section_heading(section_id)}")
        parts.append("")

        if status == STATUS_NEEDS_HUMAN_REVIEW:
            notes = (record.get("verification_notes") or "No details recorded.").strip()
            parts.append(_REVIEW_BANNER.format(notes=notes.replace("\n", " ")))
            parts.append("")
        elif status != STATUS_VERIFIED and draft:
            parts.append("> ⚠️ _Unverified draft._")
            parts.append("")

        parts.append(draft or "_This section could not be generated._")
        parts.append("")

    return "\n".join(parts).rstrip() + "\n"


def write_document(state: GraphState, directory: str, filename: str = "DOCUMENTATION.md") -> str:
    """Write the assembled document to disk and return its path."""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, filename)
    # newline="" disables the platform newline translation that would otherwise
    # rewrite \n as \r\n on Windows, so the file on disk byte-matches the
    # document the API returns.
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(state.final_document or assemble_document(state))
    return path


# --------------------------------------------------------------------------- #
# PDF export                                                                  #
# --------------------------------------------------------------------------- #
# Print styling for the generated document. Times New Roman is one of
# xhtml2pdf/reportlab's built-in base-14 fonts (mapped internally to
# Times-Roman), so it renders correctly with no font embedding and no
# dependency on what's installed on the host.
_PDF_CSS = """
@page { size: a4 portrait; margin: 2cm 1.8cm; }
body { font-family: 'Times New Roman', Times, serif; font-size: 11.5pt;
       line-height: 1.5; color: #1a1a1a; }
h1 { font-family: 'Times New Roman', Times, serif; font-size: 22pt;
     font-weight: bold; color: #14243d; border-bottom: 2px solid #14243d;
     padding-bottom: 6px; margin-bottom: 20px; }
h2 { font-family: 'Times New Roman', Times, serif; font-size: 16pt;
     font-weight: bold; color: #1d4e89; margin-top: 22px; margin-bottom: 10px;
     border-bottom: 1px solid #d4d9e0; padding-bottom: 4px; }
h3 { font-family: 'Times New Roman', Times, serif; font-size: 13pt;
     font-weight: bold; color: #24405e; margin-top: 16px; margin-bottom: 7px; }
h4 { font-family: 'Times New Roman', Times, serif; font-size: 11.5pt;
     font-weight: bold; font-style: italic; color: #24405e;
     margin-top: 12px; margin-bottom: 5px; }
p { text-align: justify; margin: 0 0 8px 0; }
strong, b { font-weight: bold; }
em, i { font-style: italic; }
ul, ol { margin-top: 4px; margin-bottom: 10px; padding-left: 22px; }
li { text-align: left; margin-bottom: 4px; }
li > ul, li > ol { margin-top: 4px; margin-bottom: 4px; }
ol { list-style-type: decimal; }
ul { list-style-type: disc; }
code { font-family: Courier, monospace; font-size: 9.5pt;
       background-color: #f2f4f7; }
pre { font-family: Courier, monospace; font-size: 9pt;
      background-color: #f2f4f7; border: 1px solid #dde1e6;
      padding: 8px; margin: 8px 0; }
table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 10pt; }
th { background-color: #eef1f5; border: 1px solid #c8cfd8; padding: 6px;
     text-align: left; font-weight: bold; }
td { border: 1px solid #c8cfd8; padding: 6px; }
blockquote { background-color: #fff8e6; border-left: 3px solid #e0a800;
             padding: 6px 10px; margin: 8px 0; }
a { color: #1d4e89; text-decoration: none; }
"""


def markdown_to_pdf_html(markdown_text: str) -> str:
    """Render the document's Markdown to the HTML subset xhtml2pdf supports."""
    import markdown as markdown_lib

    body = markdown_lib.markdown(
        markdown_text,
        extensions=["tables", "fenced_code", "sane_lists", "toc"],
    )
    return (
        "<html><head><meta charset='utf-8'>"
        f"<style>{_PDF_CSS}</style></head><body>{body}</body></html>"
    )


def write_pdf(markdown_text: str, output_path: str) -> str:
    """
    Render assembled Markdown to a PDF at output_path.

    Raises RuntimeError if the renderer reports errors, so a silently corrupt
    or empty PDF is never left behind.
    """
    from xhtml2pdf import pisa

    directory = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(directory, exist_ok=True)

    html = markdown_to_pdf_html(markdown_text)
    with open(output_path, "wb") as handle:
        result = pisa.CreatePDF(html, dest=handle, encoding="utf-8")

    if result.err:
        raise RuntimeError(f"PDF rendering failed with {result.err} error(s).")
    return output_path
