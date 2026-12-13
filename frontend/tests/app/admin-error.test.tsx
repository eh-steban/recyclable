import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AdminIngestionError from "@/app/admin/ingestion/error.admin";

describe("admin ingestion error boundary", () => {
  it("says the batches could not be loaded and logs the error", () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const error = new Error("fetchBatches: HTTP 500");

    render(<AdminIngestionError error={error} retry={vi.fn()} />);

    expect(screen.getByRole("alert")).toHaveTextContent(/could not load/i);
    expect(logged).toHaveBeenCalledWith(
      "admin ingestion: render failed",
      expect.objectContaining({ message: "fetchBatches: HTTP 500" }),
    );
    logged.mockRestore();
  });

  it("retries when asked", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    const retry = vi.fn();

    render(<AdminIngestionError error={new Error("x")} retry={retry} />);
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(retry).toHaveBeenCalledTimes(1);
  });
});
