"""PrinterDriver port: raw ESC/POS (receipts) and TSPL (labels) bytes sent to network printers on port 9100.

USB printers are shared on the server as raw network printers or through the OS spooler.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from typing import Any, Protocol


class PrinterError(Exception):
    pass


class PrinterDriver(Protocol):
    def send(self, printer: dict[str, Any], data: bytes) -> None: ...


class NetworkPrinterDriver:
    def send(self, printer: dict[str, Any], data: bytes) -> None:
        host, port = printer.get("host"), int(printer.get("port", 9100))
        if not host:
            raise PrinterError("Printer host is not configured")
        try:
            with socket.create_connection((host, port), timeout=5) as conn:
                conn.sendall(data)
        except OSError as exc:
            raise PrinterError(f"Printer {host}:{port} is not reachable: {exc}") from exc


@dataclass
class FakePrinterDriver:
    """Used in tests and when no printer is configured; keeps what was printed."""

    jobs: list[tuple[dict[str, Any], bytes]] = field(default_factory=list)

    def send(self, printer: dict[str, Any], data: bytes) -> None:
        self.jobs.append((printer, data))


_driver: PrinterDriver | None = None


def get_printer_driver() -> PrinterDriver:
    global _driver
    if _driver is None:
        _driver = NetworkPrinterDriver()
    return _driver


def set_printer_driver(driver: PrinterDriver | None) -> None:
    global _driver
    _driver = driver
