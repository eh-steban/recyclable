import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { approveBatch } from "@/app/admin/ingestion/actions";
import { BatchList } from "@/components/batch-review";
import { makeBatchSummary } from "@/tests/fixtures/batches";

vi.mock("@/app/admin/ingestion/actions", () => ({ approveBatch: vi.fn() }));

const NAMED = makeBatchSummary({
  id: "b7",
  origin: "demand",
  source: null,
  proposedName: {
    id: "a1",
    alias: "glass spray bottle",
    material: "glass bottle",
    reason: "An empty glass bottle",
    state: "pending",
  },
});

describe("BatchList", () => {
  beforeEach(() => {
    vi.mocked(approveBatch).mockReset();
    vi.mocked(approveBatch).mockResolvedValue({ ok: true });
  });

  it("names a batch of one name and the material it is for", () => {
    render(<BatchList batches={[NAMED]} />);

    expect(
      screen.getByRole("link", { name: "Name: glass spray bottle" }),
    ).toBeInTheDocument();
    expect(screen.getByText("for glass bottle")).toBeInTheDocument();
  });

  it("approves a name from its row, unmarked unless ticked", async () => {
    render(<BatchList batches={[NAMED]} />);

    const approve = screen.getByRole("button", { name: "Approve batch" });
    await userEvent.click(approve);
    expect(approveBatch).toHaveBeenLastCalledWith("b7", []);

    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(approve);
    expect(approveBatch).toHaveBeenLastCalledWith("b7", ["a1"]);
  });

  it.each([
    ["approved", "approved"],
    ["pending", "rejected"],
  ])("offers no approval on a %s batch, name %s", (state, name) => {
    const proposedName = { ...NAMED.proposedName!, state: name };
    render(<BatchList batches={[{ ...NAMED, state, proposedName }]} />);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("links each batch to its review page", () => {
    render(
      <BatchList
        batches={[
          makeBatchSummary({
            id: "00000000-0000-0000-0000-0000000000b7",
            source: {
              url: "https://x.org",
              place: "City and County of Denver",
            },
          }),
        ]}
      />,
    );

    expect(
      screen.getByRole("link", { name: /City and County of Denver/ }),
    ).toHaveAttribute(
      "href",
      "/admin/ingestion/00000000-0000-0000-0000-0000000000b7",
    );
  });

  it("shows each batch's state and its failed and dropped counts", () => {
    render(
      <BatchList
        batches={[
          makeBatchSummary({
            state: "pending",
            runState: "finished",
            counts: {
              rules: 90,
              failed: 2,
              dropped: 1,
              aliases: 30,
              parents: 1,
              catchAlls: 1,
            },
          }),
        ]}
      />,
    );

    const row = screen.getAllByRole("row")[1];
    expect(within(row).getByText("pending")).toBeInTheDocument();
    expect(within(row).getByText("finished")).toBeInTheDocument();
    expect(within(row).getByText("90")).toBeInTheDocument();
    expect(within(row).getByText("2")).toBeInTheDocument();
    expect(within(row).getByText("30")).toBeInTheDocument();
  });

  it("names a demand batch, which has no source, by its origin", () => {
    render(
      <BatchList
        batches={[makeBatchSummary({ origin: "demand", source: null })]}
      />,
    );

    expect(
      screen.getByRole("link", { name: /demand batch/i }),
    ).toBeInTheDocument();
  });

  it("says when there are no batches", () => {
    render(<BatchList batches={[]} />);

    expect(screen.getByText(/no batches yet/i)).toBeInTheDocument();
  });
});
