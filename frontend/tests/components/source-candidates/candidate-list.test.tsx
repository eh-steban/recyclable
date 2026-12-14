import { describe, it, expect, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { CandidateList } from "@/components/source-candidates";
import { PLACE_NAME, makeSourceCandidate } from "@/tests/fixtures/candidates";

vi.mock("@/app/admin/ingestion/actions", () => ({
  approveCandidate: vi.fn(),
}));

function rows() {
  return screen.getAllByRole("listitem");
}

describe("CandidateList", () => {
  it("shows each candidate ranked, with its official flag, layer and trust weight", () => {
    render(
      <CandidateList
        place={PLACE_NAME}
        candidates={[
          makeSourceCandidate({ id: "gov", title: "Accepted for Recycling" }),
          makeSourceCandidate({
            id: "hauler",
            url: "https://hauler.example/recycling",
            title: "Hauler recycling guide",
            official: false,
            domainClass: "hauler",
            trustWeight: 2,
          }),
          makeSourceCandidate({
            id: "state",
            url: "https://cdphe.colorado.gov/recycling",
            title: "Colorado recycling",
            layer: "state",
          }),
        ]}
      />,
    );

    expect(
      screen.getByRole("heading", { name: `Source candidates: ${PLACE_NAME}` }),
    ).toBeInTheDocument();
    const [first, second, third] = rows();
    expect(first).toHaveTextContent("1.");
    expect(first).toHaveTextContent("Accepted for Recycling");
    expect(first).toHaveTextContent("official");
    expect(first).toHaveTextContent("layer: local");
    expect(first).toHaveTextContent("trust weight: 3");
    expect(second).toHaveTextContent("2.");
    expect(second).toHaveTextContent("not official");
    expect(second).toHaveTextContent("hauler");
    expect(second).toHaveTextContent("trust weight: 2");
    expect(third).toHaveTextContent("layer: state");
  });

  it("offers approval on a listed candidate", () => {
    render(
      <CandidateList place={PLACE_NAME} candidates={[makeSourceCandidate()]} />,
    );

    expect(
      within(rows()[0]).getByRole("button", { name: "Approve candidate" }),
    ).toBeInTheDocument();
  });

  it("shows a refused candidate's reason and no approve control", () => {
    render(
      <CandidateList
        place={PLACE_NAME}
        candidates={[
          makeSourceCandidate({
            state: "refused",
            official: null,
            layer: null,
            domainClass: null,
            trustWeight: null,
            refusal: "resolves to a private address",
          }),
        ]}
      />,
    );

    const row = rows()[0];
    expect(row).toHaveTextContent("refused");
    expect(row).toHaveTextContent("resolves to a private address");
    expect(row).not.toHaveTextContent("trust weight");
    expect(
      within(row).queryByRole("button", { name: "Approve candidate" }),
    ).not.toBeInTheDocument();
  });

  it("marks an approved candidate and offers no approve control", () => {
    render(
      <CandidateList
        place={PLACE_NAME}
        candidates={[makeSourceCandidate({ state: "approved" })]}
      />,
    );

    const row = rows()[0];
    expect(row).toHaveTextContent("approved");
    expect(
      within(row).queryByRole("button", { name: "Approve candidate" }),
    ).not.toBeInTheDocument();
  });

  it("falls back to the address when a candidate has no title", () => {
    render(
      <CandidateList
        place={PLACE_NAME}
        candidates={[makeSourceCandidate({ title: null })]}
      />,
    );

    expect(
      screen.getByRole("link", {
        name: "https://www.denvergov.org/accepted-for-recycling",
      }),
    ).toBeInTheDocument();
  });

  it("says when discovery found nothing", () => {
    render(<CandidateList place={PLACE_NAME} candidates={[]} />);

    expect(screen.getByText("No candidates.")).toBeInTheDocument();
  });
});
