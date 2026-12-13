import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ReviewButton } from "@/components/batch-review/review-button";

describe("ReviewButton", () => {
  it("runs its step when clicked", async () => {
    const user = userEvent.setup();
    const step = vi.fn().mockResolvedValue({ ok: true });
    render(<ReviewButton label="Approve batch" step={step} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(step).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the conflict the backend names when approval is refused", async () => {
    const user = userEvent.setup();
    const step = vi.fn().mockResolvedValue({
      ok: false,
      error: "approval_conflict",
      detail: "Denver, aluminum can, no effective date",
    });
    render(<ReviewButton label="Approve batch" step={step} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Denver, aluminum can, no effective date",
    );
  });

  it("says the batch state no longer allows the step on batch_wrong_state", async () => {
    const user = userEvent.setup();
    const step = vi.fn().mockResolvedValue({
      ok: false,
      error: "batch_wrong_state",
      detail: null,
    });
    render(<ReviewButton label="Reject rule" step={step} />);

    await user.click(screen.getByRole("button", { name: "Reject rule" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This batch's state no longer allows this. Reload the page.",
    );
  });

  it("says the run has not finished on run_not_finished", async () => {
    const user = userEvent.setup();
    const step = vi.fn().mockResolvedValue({
      ok: false,
      error: "run_not_finished",
      detail: null,
    });
    render(<ReviewButton label="Approve batch" step={step} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /run has not finished/i,
    );
  });

  it("clears the error when a retry succeeds", async () => {
    const user = userEvent.setup();
    const step = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        error: "network_error",
        detail: null,
      })
      .mockResolvedValueOnce({ ok: true });
    render(<ReviewButton label="Approve batch" step={step} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /could not reach/i,
    );
    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
    expect(step).toHaveBeenCalledTimes(2);
  });
});
