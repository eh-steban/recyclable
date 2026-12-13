import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { BatchList } from "@/components/batch-review";
import { makeBatchSummary } from "@/tests/fixtures/batches";

describe("BatchList", () => {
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
