# 0004. WeasyPrint for PDFs, with an fpdf2 fallback

- Status: accepted
- Date: 2026-12-07

## Context
The spec chooses WeasyPrint (HTML templates to PDF). WeasyPrint needs Pango/GTK system libraries, which are present
in the Docker image but not on a plain Windows developer machine.

## Decision
- WeasyPrint is an optional extra (`pip install -e ".[pdf]"`), installed in the Docker image.
- If it can't be imported, `documents.render_pdf` and report PDF exports fall back to a simple fpdf2 layout with the
  same content.

## Consequences
- Development and tests run anywhere. Production (Docker) gives the full HTML/CSS invoice.
- Two renderers to keep in step. The fallback is plain on purpose; its tests check the content, not the layout.
