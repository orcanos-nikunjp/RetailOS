import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/api-client/client";
import { mockFetch } from "@/test/helpers";
import { PinApprovalProvider } from "./PinApproval";

afterEach(() => vi.unstubAllGlobals());

describe("PIN approval dialog (POS-06, USR-05)", () => {
  it("asks for the admin PIN, says when it is wrong, and completes the action", async () => {
    const user = userEvent.setup();
    const { calls } = mockFetch([
      { method: "POST", path: ":cancel", status: 403, body: { title: "Approval needed", status: 403, code: "APPROVAL_REQUIRED" } },
      { method: "POST", path: ":cancel", status: 403, body: { title: "Wrong PIN", status: 403, code: "APPROVAL_PIN_INVALID" } },
      { method: "POST", path: ":cancel", body: { status: "CANCELLED" } },
    ]);
    render(<PinApprovalProvider><span>app</span></PinApprovalProvider>);
    let result: unknown;
    act(() => {
      void api.post("/invoices/i:cancel", { reason: "wrong item" }).then((r) => (result = r));
    });
    const pin = await screen.findByLabelText("Admin PIN");
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    await user.type(pin, "1111");
    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/That PIN is not valid/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Admin PIN"), "1234");
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await vi.waitFor(() => expect(result).toEqual({ status: "CANCELLED" }));
    expect(calls.map((c) => c.headers["X-Approval-Pin"])).toEqual([undefined, "1111", "1234"]);
  });

  it("cancelling the dialog fails the action with the server's message", async () => {
    const user = userEvent.setup();
    mockFetch([{ method: "POST", path: ":cancel", status: 403, body: { title: "Admin approval is needed", status: 403, code: "APPROVAL_REQUIRED" } }]);
    render(<PinApprovalProvider><span>app</span></PinApprovalProvider>);
    let error: Error | undefined;
    act(() => {
      void api.post("/invoices/i:cancel", {}).catch((e: Error) => (error = e));
    });
    await screen.findByLabelText("Admin PIN");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await vi.waitFor(() => expect(error?.message).toBe("Admin approval is needed"));
  });
});
