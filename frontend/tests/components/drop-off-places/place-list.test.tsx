import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { reviewPlace } from "@/app/admin/drop-off/actions";
import { PlaceList } from "@/components/drop-off-places";
import type { DropOffPlace } from "@/lib/api";

vi.mock("@/app/admin/drop-off/actions", () => ({ reviewPlace: vi.fn() }));

const URL = "https://depot.example/take";

const DEPOT: DropOffPlace = {
  name: "Depot",
  mark: "m1",
  place: null,
  address: "1 Main St",
  phone: null,
  who: null,
  fee: "$20",
  hours: null,
  takes: ["mattress", "box spring"].map((kind) => ({
    kind,
    only: [],
    limit: null,
    quote: "drop-off, all beds",
    sourceUrl: URL,
  })),
  review: null,
  changed: false,
};

const SHOWN = { name: "Depot", mark: "m1" };

describe("PlaceList", () => {
  beforeEach(() => {
    vi.mocked(reviewPlace).mockReset();
    vi.mocked(reviewPlace).mockResolvedValue({ ok: true });
  });

  it("opens the page in a new tab, at the quote", () => {
    render(<PlaceList places={[DEPOT]} />);

    const link = screen.getByRole("link", { name: URL });

    expect(link).toHaveAttribute(
      "href",
      `${URL}#:~:text=drop%2Doff%2C%20all%20beds`,
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows a quote once for all the items it covers", () => {
    render(<PlaceList places={[DEPOT]} />);

    expect(screen.getByText("mattress, box spring")).toBeInTheDocument();
    expect(screen.getAllByText("drop-off, all beds")).toHaveLength(1);
  });

  it("names the items when a place takes only some of a kind", () => {
    const some = {
      ...DEPOT.takes[0]!,
      kind: "furniture",
      only: ["couch", "sofa"],
    };
    render(<PlaceList places={[{ ...DEPOT, takes: [some] }]} />);

    expect(screen.getByText("furniture: couch, sofa")).toBeInTheDocument();
  });

  it("links a PDF as it is", () => {
    const sourceUrl = "https://depot.example/list.pdf";
    const takes = [{ ...DEPOT.takes[0]!, sourceUrl }];
    render(<PlaceList places={[{ ...DEPOT, takes }]} />);

    expect(screen.getByRole("link")).toHaveAttribute("href", sourceUrl);
  });

  it("sends a place marked right", async () => {
    render(<PlaceList places={[DEPOT]} />);

    await userEvent.click(screen.getByRole("button", { name: "Looks right" }));

    expect(reviewPlace).toHaveBeenCalledWith(SHOWN, "right", "");
  });

  it("sends what is wrong with a place, and says when it was refused", async () => {
    vi.mocked(reviewPlace).mockResolvedValue({
      ok: false,
      error: "not_found",
      detail: null,
    });
    render(<PlaceList places={[DEPOT]} />);

    await userEvent.type(screen.getByLabelText("What is wrong"), "Closed");
    await userEvent.click(screen.getByRole("button", { name: "Mark wrong" }));

    expect(reviewPlace).toHaveBeenCalledWith(SHOWN, "wrong", "Closed");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("folds a reviewed place away with its verdict", () => {
    const review = { verdict: "wrong", note: "Closed" } as const;
    render(<PlaceList places={[{ ...DEPOT, review }]} />);

    expect(screen.getByText("Depot: wrong (Closed)")).toBeVisible();
    expect(
      screen.getByText("1 of 1 reviewed.", { exact: false }),
    ).toBeVisible();
  });

  it("asks again about a place changed since its review", () => {
    const review = { verdict: "wrong", note: "Closed" } as const;
    render(<PlaceList places={[{ ...DEPOT, review, changed: true }]} />);

    expect(
      screen.getByText("Changed since you marked it wrong (Closed)."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Looks right" })).toBeVisible();
    expect(screen.getByText(/0 of 1 reviewed/)).toBeVisible();
  });
});
