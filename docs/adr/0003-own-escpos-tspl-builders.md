# 0003. Own ESC/POS and TSPL byte builders behind PrinterDriver

- Status: accepted
- Date: 2026-12-07

## Context
The stack table names python-escpos. We need receipts (ESC/POS) and barcode labels (TSPL), sent over a network
socket to the printer. python-escpos pulls in USB and image libraries we don't use, and has no TSPL support.

## Decision
- `app/shared/printing.py` defines the `PrinterDriver` interface with a socket implementation and a fake.
- Small pure-domain builders produce the bytes: `pos/domain/receipt.py` (`render_escpos`) and
  `catalogue/domain/labels.py` (TSPL). Unit tests in `tests/unit` check the output.

## Consequences
- A small amount of code we own, no USB stack. USB printers need a print server or a network-capable model; recorded in
  the install runbook.
- New printer languages are new builders behind the same interface.
