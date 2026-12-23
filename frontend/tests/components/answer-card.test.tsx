import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { AnswerCard } from "@/components/answer-card";
import {
  makeItemAnswer,
  makeLayerStatement,
  makeNotFound,
} from "@/tests/fixtures/answers";
import { DENVER_RECYCLING_URL } from "@/tests/fixtures/citations";

const STATE_URL = "https://cdphe.colorado.gov/recycling";

describe("AnswerCard -- answer", () => {
  it("shows each layer's quote, source and dated label", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          layers: [
            makeLayerStatement({
              layer: "state",
              place: { name: "Colorado", slug: "colorado" },
              quote: "Aluminum containers are on the Minimum List.",
              source: { title: "Colorado MRL", url: STATE_URL },
              dateLabel: "effective",
              date: "2024-01-01",
            }),
            makeLayerStatement({
              quote: "Aluminum cans are accepted curbside.",
              source: {
                title: "Denver Recycling Guide",
                url: DENVER_RECYCLING_URL,
              },
              dateLabel: "verified_on",
              date: "2025-06-01",
            }),
          ],
        })}
      />,
    );

    expect(
      screen.getByText("Aluminum containers are on the Minimum List."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Aluminum cans are accepted curbside."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Colorado MRL" })).toHaveAttribute(
      "href",
      STATE_URL,
    );
    const denver = screen.getByRole("link", { name: "Denver Recycling Guide" });
    expect(denver).toHaveAttribute("href", DENVER_RECYCLING_URL);
    expect(denver).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Effective 2024-01-01")).toBeInTheDocument();
    expect(screen.getByText("Verified on 2025-06-01")).toBeInTheDocument();
  });

  it("names each layer's place", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          layers: [
            makeLayerStatement({
              layer: "state",
              place: { name: "Colorado", slug: "colorado" },
            }),
            makeLayerStatement(),
          ],
        })}
      />,
    );
    expect(screen.getByText("State: Colorado")).toBeInTheDocument();
    expect(screen.getByText("Local: Denver")).toBeInTheDocument();
  });

  it("shows the status and the deciding action with its steps", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          status: "accepted",
          action: {
            disposition: "recycling",
            preparationSteps: ["Rinse the can"],
            stepSources: [],
          },
          layers: [makeLayerStatement({ action: null })],
        })}
      />,
    );
    expect(screen.getByText("Accepted")).toBeInTheDocument();
    expect(screen.getByText("What to do: recycling")).toBeInTheDocument();
    expect(screen.getByText("Rinse the can")).toBeInTheDocument();
  });

  it("links a step from another page to that page, and no other step", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          action: {
            disposition: "recycling",
            preparationSteps: ["Rinse the can", "Empty it."],
            stepSources: [
              {
                step: "Empty it.",
                source: { title: "Denver FAQ", url: "https://denver.gov/faq" },
              },
            ],
          },
          layers: [makeLayerStatement({ action: null })],
        })}
      />,
    );
    expect(screen.getByRole("link", { name: "Denver FAQ" })).toHaveAttribute(
      "href",
      "https://denver.gov/faq",
    );
    expect(screen.getByText("Rinse the can").querySelector("a")).toBeNull();
  });

  it("shows no action when none decides", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          status: "not_confirmed",
          decidingLayer: null,
          action: null,
          layers: [makeLayerStatement({ status: null, action: null })],
          notes: [{ code: "not_confirmed" }],
        })}
      />,
    );
    expect(screen.getByText("Not confirmed")).toBeInTheDocument();
    expect(screen.queryByText(/^What to do/)).not.toBeInTheDocument();
  });

  it("words each note", () => {
    render(
      <AnswerCard
        lookup={makeItemAnswer({
          notes: [
            { code: "hauler_may_differ" },
            { code: "state_requires_collection", by: "2030-01-01" },
            { code: "unverified_word", word: "greasy" },
            { code: "city_help", url: "https://denvergov.org/help" },
          ],
        })}
      />,
    );
    expect(screen.getByText(/private hauler/i)).toBeInTheDocument();
    expect(screen.getByText(/2030-01-01/)).toBeInTheDocument();
    expect(screen.getByText(/"greasy"/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /ask your city/i }),
    ).toHaveAttribute("href", "https://denvergov.org/help");
  });
});

describe("AnswerCard -- not found", () => {
  it("shows the closest items as suggestions", () => {
    render(
      <AnswerCard lookup={makeNotFound(["Aluminum Cans", "Aluminum Foil"])} />,
    );
    expect(screen.getByText(/did you mean/i)).toBeInTheDocument();
    const items = screen.getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      "Aluminum Cans",
      "Aluminum Foil",
    ]);
  });

  it("says no item matched when nothing is close", () => {
    render(<AnswerCard lookup={makeNotFound([])} />);
    expect(screen.getByText(/no known item matched/i)).toBeInTheDocument();
    expect(screen.queryByText(/did you mean/i)).not.toBeInTheDocument();
  });
});

describe("AnswerCard -- refusal", () => {
  it("words an out-of-jurisdiction refusal with no source link", () => {
    render(
      <AnswerCard
        lookup={{ kind: "refusal", reason: "out_of_jurisdiction" }}
      />,
    );
    expect(
      screen.getByText(/only cover places in colorado/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("falls back to cannot-verify for any other reason", () => {
    render(
      <AnswerCard lookup={{ kind: "refusal", reason: "incomplete_answer" }} />,
    );
    expect(screen.getByText(/cannot verify/i)).toBeInTheDocument();
  });
});

describe("AnswerCard -- candidates", () => {
  it("lists each candidate material with its own cited status", () => {
    render(
      <AnswerCard
        lookup={{
          kind: "candidates",
          place: { name: "Denver", slug: "denver-co-us" },
          candidates: [
            {
              material: { name: "Plastic Bags", slug: "plastic-bags" },
              qualifier: null,
              answer: makeItemAnswer({
                status: "rejected",
                layers: [
                  makeLayerStatement({
                    quote: "Plastic bags are not accepted curbside.",
                    source: {
                      title: "Denver Recycling Guide",
                      url: DENVER_RECYCLING_URL,
                    },
                    dateLabel: "verified_on",
                    date: "2025-06-01",
                  }),
                ],
              }),
            },
            {
              material: { name: "Plastic Bottles", slug: "plastic-bottles" },
              qualifier: "with cap",
              answer: { kind: "refusal", reason: "no_evidence" },
            },
          ],
        }}
      />,
    );
    expect(screen.getByText("Plastic Bags")).toBeInTheDocument();
    expect(screen.getByText("Not accepted")).toBeInTheDocument();
    expect(
      screen.getByText("Plastic bags are not accepted curbside."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Denver Recycling Guide" }),
    ).toHaveAttribute("href", DENVER_RECYCLING_URL);
    expect(screen.getByText("Verified on 2025-06-01")).toBeInTheDocument();
    expect(screen.getByText("Plastic Bottles (with cap)")).toBeInTheDocument();
    expect(screen.getByText(/no verified answer/i)).toBeInTheDocument();
  });
});

describe("AnswerCard -- place candidates", () => {
  it("asks which place the ZIP means", () => {
    render(
      <AnswerCard
        lookup={{
          kind: "place_candidates",
          places: [
            { name: "Denver", slug: "denver-co-us" },
            { name: "Aurora", slug: "aurora-co-us" },
          ],
        }}
      />,
    );
    expect(screen.getByText(/which place/i)).toBeInTheDocument();
    expect(screen.getByText("Denver")).toBeInTheDocument();
    expect(screen.getByText("Aurora")).toBeInTheDocument();
  });
});
