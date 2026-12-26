import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApproveCandidateForm } from "@/components/source-candidates/approve-candidate-form";
import { CANDIDATE_ID } from "@/tests/fixtures/candidates";

vi.mock("@/app/admin/ingestion/actions", () => ({
  approveCandidate: vi.fn(),
}));

import { approveCandidate } from "@/app/admin/ingestion/actions";

beforeEach(() => {
  vi.mocked(approveCandidate).mockReset();
  vi.mocked(approveCandidate).mockResolvedValue({ ok: true });
});

async function approveWith(region: string, pages: string) {
  const user = userEvent.setup();
  render(<ApproveCandidateForm candidateId={CANDIDATE_ID} />);
  if (region) await user.type(screen.getByLabelText("Region"), region);
  if (pages) await user.type(screen.getByLabelText("Pages (PDF)"), pages);
  await user.click(screen.getByRole("button", { name: "Approve candidate" }));
}

describe("ApproveCandidateForm", () => {
  it("approves the candidate with its region and no pages", async () => {
    await approveWith("Colorado", "");

    await waitFor(() =>
      expect(approveCandidate).toHaveBeenCalledWith(CANDIDATE_ID, {
        region: "Colorado",
        pages: null,
        dropOff: false,
        inColumns: false,
      }),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sends a page range for a PDF", async () => {
    await approveWith("Colorado", "102-106");

    await waitFor(() =>
      expect(approveCandidate).toHaveBeenCalledWith(CANDIDATE_ID, {
        region: "Colorado",
        pages: "102-106",
        dropOff: false,
        inColumns: false,
      }),
    );
  });

  it("marks a drop-off site's page", async () => {
    render(<ApproveCandidateForm candidateId={CANDIDATE_ID} />);
    await userEvent.click(screen.getByLabelText("Drop-off site"));
    await userEvent.type(screen.getByLabelText("Region"), "Colorado");
    await userEvent.click(
      screen.getByRole("button", { name: "Approve candidate" }),
    );

    await waitFor(() =>
      expect(approveCandidate).toHaveBeenCalledWith(CANDIDATE_ID, {
        region: "Colorado",
        pages: null,
        dropOff: true,
        inColumns: false,
      }),
    );
  });

  it("marks a PDF set in columns", async () => {
    render(<ApproveCandidateForm candidateId={CANDIDATE_ID} />);
    await userEvent.click(screen.getByLabelText("Set in columns (PDF)"));
    await userEvent.type(screen.getByLabelText("Region"), "Colorado");
    await userEvent.click(
      screen.getByRole("button", { name: "Approve candidate" }),
    );

    await waitFor(() =>
      expect(approveCandidate).toHaveBeenCalledWith(CANDIDATE_ID, {
        region: "Colorado",
        pages: null,
        dropOff: false,
        inColumns: true,
      }),
    );
  });

  it("does not send an approval without a region", async () => {
    await approveWith("", "");

    expect(approveCandidate).not.toHaveBeenCalled();
  });

  it("shows why registration was refused", async () => {
    vi.mocked(approveCandidate).mockResolvedValue({
      ok: false,
      error: "registration_refused",
      detail: "the document belongs to Boulder",
    });

    await approveWith("Colorado", "");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "the document belongs to Boulder",
    );
  });

  it("says the candidate is already decided on candidate_not_listed", async () => {
    vi.mocked(approveCandidate).mockResolvedValue({
      ok: false,
      error: "candidate_not_listed",
      detail: null,
    });

    await approveWith("Colorado", "");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This candidate is no longer listed. Reload the page.",
    );
  });

  it("clears the refusal when a retry succeeds", async () => {
    vi.mocked(approveCandidate).mockResolvedValueOnce({
      ok: false,
      error: "network_error",
      detail: null,
    });
    const user = userEvent.setup();
    render(<ApproveCandidateForm candidateId={CANDIDATE_ID} />);
    await user.type(screen.getByLabelText("Region"), "Colorado");
    const approve = screen.getByRole("button", { name: "Approve candidate" });

    await user.click(approve);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not reach the backend. Try again.",
    );

    await user.click(approve);
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(approveCandidate).toHaveBeenCalledTimes(2);
  });
});
