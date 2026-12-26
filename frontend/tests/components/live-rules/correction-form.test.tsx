import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CorrectionForm } from "@/components/live-rules/correction-form";
import {
  BATCH_ID,
  makeBatchReview,
  makeRuleProposal,
} from "@/tests/fixtures/batches";
import { LIVE_RULE_ID, makeLiveRule } from "@/tests/fixtures/live-rules";

vi.mock("@/app/admin/ingestion/actions", () => ({
  proposeCorrection: vi.fn(),
  approveRule: vi.fn(),
  rejectRule: vi.fn(),
}));

import {
  approveRule,
  proposeCorrection,
  rejectRule,
} from "@/app/admin/ingestion/actions";

const PROPOSAL_ID = "00000000-0000-0000-0000-0000000000d9";

function correctionBatch() {
  return makeBatchReview({
    origin: "correction",
    rules: [
      makeRuleProposal({
        id: PROPOSAL_ID,
        quote: "Aluminum cans go in the purple cart",
        steps: [
          {
            statedSupport: "Rinse the can.",
            quote: "rinse cans",
            sourceUrl: null,
          },
        ],
        state: "failed",
        jevRead: {
          model: "jev-1.13.0",
          answers: [
            { question: "same_meaning", choice: "no", probability: 0.71 },
          ],
        },
        replacesRuleId: LIVE_RULE_ID,
      }),
    ],
  });
}

beforeEach(() => {
  vi.mocked(proposeCorrection).mockReset();
  vi.mocked(proposeCorrection).mockResolvedValue({
    ok: true,
    batch: correctionBatch(),
  });
  vi.mocked(approveRule).mockReset();
  vi.mocked(approveRule).mockResolvedValue({ ok: true });
  vi.mocked(rejectRule).mockReset();
  vi.mocked(rejectRule).mockResolvedValue({ ok: true });
});

async function openForm() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Correct rule" }));
  return user;
}

describe("CorrectionForm", () => {
  it("starts closed and opens filled with the live rule's fields", async () => {
    render(
      <CorrectionForm
        rule={makeLiveRule({
          acceptedStatus: "conditional",
          disposition: "dropoff",
          qualifier: "greasy",
          effectiveFrom: "2027-01-01",
          steps: ["Empty it.", "Rinse it."],
        })}
      />,
    );
    expect(screen.queryByRole("form")).not.toBeInTheDocument();

    await openForm();

    expect(screen.getByLabelText("Accepted status")).toHaveValue("conditional");
    expect(screen.getByLabelText("Disposition")).toHaveValue("dropoff");
    expect(screen.getByLabelText("Qualifier")).toHaveValue("greasy");
    expect(screen.getByLabelText("Effective from")).toHaveValue("2027-01-01");
    expect(screen.getByLabelText("Steps, one per line")).toHaveValue(
      "Empty it.\nRinse it.",
    );
    expect(screen.getByLabelText("Stated support")).toHaveValue("");
  });

  it("proposes the correction with blank fields sent as null", async () => {
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();

    await user.selectOptions(screen.getByLabelText("Disposition"), "landfill");
    await user.type(
      screen.getByLabelText("Steps, one per line"),
      "Rinse the can.{enter}{enter}Crush it.",
    );
    await user.type(
      screen.getByLabelText("Stated support"),
      "Aluminum cans are accepted in the purple cart.",
    );
    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    expect(proposeCorrection).toHaveBeenCalledWith(LIVE_RULE_ID, {
      acceptedStatus: "accepted",
      disposition: "landfill",
      qualifier: null,
      effectiveFrom: null,
      steps: ["Rinse the can.", "Crush it."],
      statedSupport: "Aluminum cans are accepted in the purple cart.",
    });
  });

  it("shows the found quote and Jev's read before approval", async () => {
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();

    await user.type(screen.getByLabelText("Stated support"), "Cans go purple.");
    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    const proposal = await screen.findByRole("region", {
      name: "Proposed correction",
    });
    expect(
      within(proposal).getByText("Aluminum cans go in the purple cart"),
    ).toBeInTheDocument();
    expect(within(proposal).getByText("rinse cans")).toBeInTheDocument();
    expect(within(proposal).getByText(/same_meaning/)).toHaveTextContent(
      /no.*0\.71/,
    );
    expect(within(proposal).getByText(/state: failed/)).toBeInTheDocument();
    expect(
      within(proposal).getByRole("link", { name: /batch/i }),
    ).toHaveAttribute("href", `/admin/ingestion/${BATCH_ID}`);
  });

  it("approves the proposed correction", async () => {
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();
    await user.type(screen.getByLabelText("Stated support"), "Cans go purple.");
    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    await user.click(
      await screen.findByRole("button", { name: "Approve correction" }),
    );

    expect(approveRule).toHaveBeenCalledWith(BATCH_ID, PROPOSAL_ID);
  });

  it("rejects the proposed correction", async () => {
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();
    await user.type(screen.getByLabelText("Stated support"), "Cans go purple.");
    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    await user.click(
      await screen.findByRole("button", { name: "Reject correction" }),
    );

    expect(rejectRule).toHaveBeenCalledWith(BATCH_ID, PROPOSAL_ID);
  });

  it("says nothing was stored when the support is not anchored", async () => {
    vi.mocked(proposeCorrection).mockResolvedValue({
      ok: false,
      error: "not_anchored",
      detail: null,
    });
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();
    await user.type(screen.getByLabelText("Stated support"), "Made up.");

    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /no passage of the source/i,
    );
    expect(
      screen.queryByRole("region", { name: "Proposed correction" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the input and clears the error when a retry after Jev was unavailable succeeds", async () => {
    vi.mocked(proposeCorrection)
      .mockResolvedValueOnce({
        ok: false,
        error: "jev_unavailable",
        detail: null,
      })
      .mockResolvedValueOnce({ ok: true, batch: correctionBatch() });
    render(<CorrectionForm rule={makeLiveRule()} />);
    const user = await openForm();
    await user.type(screen.getByLabelText("Stated support"), "Cans go purple.");

    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(/Jev/);
    expect(screen.getByLabelText("Stated support")).toHaveValue(
      "Cans go purple.",
    );
    await user.click(
      screen.getByRole("button", { name: "Propose correction" }),
    );

    await screen.findByRole("region", { name: "Proposed correction" });
    await waitFor(() => {
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
    expect(proposeCorrection).toHaveBeenCalledTimes(2);
  });
});
