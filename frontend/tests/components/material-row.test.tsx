import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MaterialRow } from "@/components/material-row";
import { makeMaterialSummary } from "@/tests/fixtures/materials";
import { makeCitation, DENVER_RECYCLING_URL } from "@/tests/fixtures/citations";

const aluminumCans = makeMaterialSummary({
  canonicalName: "Aluminum Cans",
  acceptedStatus: "accepted",
  needsPreparation: false,
  citation: makeCitation({
    title: "Denver Recycling -- What to Recycle",
    url: DENVER_RECYCLING_URL,
    quote: null,
  }),
});

const HREF = "/recycling/colorado/denver/aluminum-cans";

describe("MaterialRow", () => {
  it("renders the canonical name", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    expect(screen.getByText("Aluminum Cans")).toBeInTheDocument();
  });

  it("renders the layered status badge", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    expect(screen.getByText("Accepted")).toBeInTheDocument();
  });

  it("labels the citation as the local rule's source", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    const citationLink = screen.getByRole("link", {
      name: "Denver Recycling -- What to Recycle",
    });
    expect(citationLink.parentElement).toHaveTextContent(
      "Local rule source: Denver Recycling -- What to Recycle",
    );
  });

  it("renders the material name as a link to the detail page", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    const nameLink = screen.getByRole("link", { name: "Aluminum Cans" });
    expect(nameLink).toHaveAttribute("href", HREF);
  });

  it("renders the citation as a separate link with citation.url", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    const citationLink = screen.getByRole("link", {
      name: "Denver Recycling -- What to Recycle",
    });
    expect(citationLink).toHaveAttribute(
      "href",
      "https://www.denvergov.org/recycling",
    );
  });

  it("citation link and name link are not nested -- two sibling links", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", HREF);
    expect(links[1]).toHaveAttribute(
      "href",
      "https://www.denvergov.org/recycling",
    );
  });

  it("renders the citation title", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    expect(
      screen.getByText("Denver Recycling -- What to Recycle"),
    ).toBeInTheDocument();
  });

  it("does not show prep-needed badge when needsPreparation is false", () => {
    render(<MaterialRow material={aluminumCans} href={HREF} />);
    expect(screen.queryByText("prep needed")).not.toBeInTheDocument();
  });

  it("shows prep-needed badge when needsPreparation is true", () => {
    const prepMaterial = { ...aluminumCans, needsPreparation: true };
    render(<MaterialRow material={prepMaterial} href={HREF} />);
    expect(screen.getByText("prep needed")).toBeInTheDocument();
  });

  it("hides the local prep badge when the state rule decides", () => {
    const stateDecided = {
      ...aluminumCans,
      needsPreparation: true,
      decidingLayer: "state" as const,
    };
    render(<MaterialRow material={stateDecided} href={HREF} />);
    expect(screen.queryByText("prep needed")).not.toBeInTheDocument();
  });

  it("renders rejected status with correct badge text", () => {
    const rejectedMaterial = {
      ...aluminumCans,
      canonicalName: "Plastic Bags",
      slug: "plastic-bags",
      acceptedStatus: "rejected",
      status: "rejected" as const,
    };
    render(
      <MaterialRow
        material={rejectedMaterial}
        href="/recycling/colorado/denver/plastic-bags"
      />,
    );
    expect(screen.getByText("Not accepted")).toBeInTheDocument();
    expect(screen.getByText("Plastic Bags")).toBeInTheDocument();
  });

  it("renders conditional status badge", () => {
    const conditionalMaterial = {
      ...aluminumCans,
      canonicalName: "Motor Oil",
      slug: "motor-oil",
      acceptedStatus: "conditional",
      status: "conditional" as const,
    };
    render(
      <MaterialRow
        material={conditionalMaterial}
        href="/recycling/colorado/denver/motor-oil"
      />,
    );
    expect(screen.getByText("Conditional")).toBeInTheDocument();
    expect(screen.getByText("Motor Oil")).toBeInTheDocument();
  });
});

describe("MaterialRow -- layered status", () => {
  it("shows the status the layered answer gives", () => {
    render(
      <MaterialRow
        material={{
          ...aluminumCans,
          status: "conflicted",
          decidingLayer: null,
        }}
        href={HREF}
      />,
    );
    expect(screen.getByText("Sources disagree")).toBeInTheDocument();
  });

  it("names the deciding layer", () => {
    render(
      <MaterialRow
        material={{
          ...aluminumCans,
          status: "rejected",
          decidingLayer: "state",
        }}
        href={HREF}
      />,
    );
    expect(screen.getByText("Not accepted")).toBeInTheDocument();
    expect(screen.getByText("State rule decides")).toBeInTheDocument();
  });

  it("shows no single status for an unknown answer", () => {
    render(
      <MaterialRow
        material={{ ...aluminumCans, status: "unknown", decidingLayer: null }}
        href={HREF}
      />,
    );
    expect(screen.getByText("No single answer")).toBeInTheDocument();
    expect(screen.queryByText(/rule decides/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^accepted$/i)).not.toBeInTheDocument();
  });

  it("shows only the layered verdict when the local rule disagrees", () => {
    render(
      <MaterialRow
        material={{
          ...aluminumCans,
          acceptedStatus: "accepted",
          status: "rejected",
          decidingLayer: "state",
        }}
        href={HREF}
      />,
    );
    expect(screen.getByText("Not accepted")).toBeInTheDocument();
    expect(screen.queryByText(/^accepted$/i)).not.toBeInTheDocument();
  });
});
