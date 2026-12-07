import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Invoice } from "@/api-client/types";
import { invoice, line, mockFetch } from "@/test/helpers";
import { PaymentDialog } from "./PaymentDialog";

afterEach(() => vi.unstubAllGlobals());

const bill = invoice({ lines: [line()], subtotal: "1299.00", grandTotal: "1299.00", customerId: "c1", customerName: "Ravi" }) as unknown as Invoice;

describe("PaymentDialog (POS-05)", () => {
  it("shows change for cash and pays with one idempotency key", async () => {
    const user = userEvent.setup();
    const paid = invoice({ ...bill, status: "PAID", number: "INV-0001", changeGiven: "201.00" });
    const { calls } = mockFetch([{ method: "POST", path: ":pay", body: { invoice: paid, printStatus: { status: "PRINTED" }, whatsappStatus: "QUEUED" } }]);
    const onPaid = vi.fn();
    render(<PaymentDialog invoice={bill} open onOpenChange={() => undefined} onPaid={onPaid} />);
    await user.type(screen.getByLabelText("Cash received"), "1500");
    expect(screen.getByTestId("change")).toHaveTextContent("₹201.00");
    await user.click(screen.getByRole("button", { name: "Confirm payment" }));
    await vi.waitFor(() => expect(onPaid).toHaveBeenCalled());
    expect(calls[0]!.body).toMatchObject({ payments: [{ mode: "CASH", amount: "1299.00", tendered: "1500.00" }], print: true, sendWhatsapp: true });
    expect(calls[0]!.headers["Idempotency-Key"]).toMatch(/[0-9a-f-]{36}/);
  });

  it("blocks a split that does not add up and explains how to fix it", async () => {
    const user = userEvent.setup();
    const { fn } = mockFetch([]);
    render(<PaymentDialog invoice={bill} open onOpenChange={() => undefined} onPaid={vi.fn()} />);
    const amount = screen.getByLabelText("Payment 1 amount");
    await user.clear(amount);
    await user.type(amount, "1000");
    await user.click(screen.getByRole("button", { name: "+ Split payment" }));
    await user.selectOptions(screen.getByLabelText("Payment 2 mode"), "UPI");
    await user.click(screen.getByRole("button", { name: "Confirm payment" }));
    expect(await screen.findByText(/enter the transaction reference/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Payment 2 reference"), "UPI998");
    const second = screen.getByLabelText("Payment 2 amount");
    await user.clear(second);
    await user.type(second, "200");
    await user.click(screen.getByRole("button", { name: "Confirm payment" }));
    expect(await screen.findByText(/₹99.00 still to collect/)).toBeInTheDocument();
    expect(fn).not.toHaveBeenCalled();
  });

  it("reuses the same key when the connection drops and the cashier retries", async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response(JSON.stringify({ invoice: { ...bill, status: "PAID" }, printStatus: null, whatsappStatus: "SKIPPED" }), { status: 200, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const onPaid = vi.fn();
    render(<PaymentDialog invoice={bill} open onOpenChange={() => undefined} onPaid={onPaid} />);
    await user.click(screen.getByRole("button", { name: "Confirm payment" }));
    expect(await screen.findByText(/will not be charged twice/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm payment" }));
    await vi.waitFor(() => expect(onPaid).toHaveBeenCalled());
    const keys = fetchMock.mock.calls.map((c) => (c[1] as RequestInit & { headers: Record<string, string> }).headers["Idempotency-Key"]);
    expect(keys[0]).toBe(keys[1]);
  });
});
