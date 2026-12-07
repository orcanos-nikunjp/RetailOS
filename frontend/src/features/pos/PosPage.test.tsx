import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { invoice, line, mockFetch, renderWithProviders } from "@/test/helpers";
import { PosPage } from "./PosPage";

vi.mock("@/lib/scanFeedback", () => ({ scanOk: vi.fn(), scanError: vi.fn() }));
afterEach(() => vi.unstubAllGlobals());

describe("POS billing screen (POS-01, POS-02, journey 3)", () => {
  it("starts a bill on the first scan, adds the line and shows the total", async () => {
    const user = userEvent.setup();
    const withLine = invoice({ lines: [line()], subtotal: "1299.00", grandTotal: "1299.00", taxTotal: "139.18" });
    const { calls } = mockFetch([
      { method: "POST", path: /\/invoices$/, body: invoice() },
      { method: "POST", path: "/invoices/inv-1/lines", body: withLine },
    ]);
    renderWithProviders(<PosPage />);
    const scan = screen.getByLabelText("Scan or type barcode / item code");
    expect(scan).toHaveFocus();
    await user.type(scan, "8901234567890{enter}");
    expect(await screen.findByText("Linen shirt")).toBeInTheDocument();
    expect(screen.getByTestId("grand-total")).toHaveTextContent("₹1,299.00");
    expect(calls[1]!.body).toEqual({ barcode: "8901234567890", qty: "1" });
    expect(localStorage.getItem("retailos.pos.invoiceId")).toBe("inv-1");
    expect(scan).toHaveValue("");
  });

  it("explains an unknown barcode without losing the bill", async () => {
    const user = userEvent.setup();
    mockFetch([
      { method: "POST", path: /\/invoices$/, body: invoice() },
      { method: "POST", path: "/invoices/inv-1/lines", status: 404, body: { title: "Item not found", status: 404, code: "ITEM_NOT_FOUND" } },
    ]);
    renderWithProviders(<PosPage />);
    await user.type(screen.getByLabelText("Scan or type barcode / item code"), "000{enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/No item has that barcode/);
  });

  it("opens payment with F12 and shows the paid screen with the invoice number", async () => {
    const user = userEvent.setup();
    localStorage.setItem("retailos.pos.invoiceId", "inv-1");
    const draft = invoice({ lines: [line()], subtotal: "1299.00", grandTotal: "1299.00" });
    mockFetch([
      { path: "/invoices/inv-1", body: draft },
      { method: "POST", path: ":pay", body: { invoice: { ...draft, status: "PAID", number: "INV/26-27/0042" }, printStatus: { status: "PRINTED" }, whatsappStatus: "SKIPPED" } },
    ]);
    renderWithProviders(<PosPage />);
    expect(await screen.findByText("Linen shirt")).toBeInTheDocument();
    await user.keyboard("{F12}");
    await user.click(await screen.findByRole("button", { name: "Confirm payment" }));
    expect(await screen.findByTestId("invoice-number")).toHaveTextContent("INV/26-27/0042");
    expect(screen.getByText("Printed")).toBeInTheDocument();
    expect(localStorage.getItem("retailos.pos.invoiceId")).toBeNull();
  });

  it("keeps every scan when the scanner is faster than the server, on one bill", async () => {
    const user = userEvent.setup();
    const one = invoice({ lines: [line()], grandTotal: "1299.00" });
    const two = invoice({ lines: [line({ qty: "2.000", lineTotal: "2598.00" })], grandTotal: "2598.00" });
    const { calls } = mockFetch([
      { method: "POST", path: /\/invoices$/, body: invoice() },
      { method: "POST", path: "/invoices/inv-1/lines", body: one },
      { method: "POST", path: "/invoices/inv-1/lines", body: two },
    ]);
    renderWithProviders(<PosPage />);
    const scan = screen.getByLabelText("Scan or type barcode / item code");
    // Two reads back to back, before the first answer arrives.
    await user.type(scan, "111{enter}222{enter}");
    expect(await screen.findByText("₹2,598.00", { selector: "[data-testid=grand-total]" })).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST" && c.url.endsWith("/invoices"))).toHaveLength(1);
    expect(calls.filter((c) => c.url.endsWith("/lines")).map((c) => (c.body as { barcode: string }).barcode)).toEqual(["111", "222"]);
  });
});
