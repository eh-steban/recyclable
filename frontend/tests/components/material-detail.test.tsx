import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MaterialDetail } from "@/components/material-detail";
import { makePage, makeRule } from "@/tests/fixtures/materials";
import { makeCitation } from "@/tests/fixtures/citations";
import { makeLayerStatement } from "@/tests/fixtures/answers";
import type { MaterialPage } from "@/lib/api";

const COLORADO = { name: "Colorado", slug: "colorado-us" };
const STATE_URL = "https://cdphe.colorado.gov/statewide-list";
const stateLayer = makeLayerStatement({
  layer: "state",
  place: COLORADO,
  status: "accepted",
  quote: "Aluminum cans are on the statewide recyclables list.",
  source: { title: "Colorado Statewide List", url: STATE_URL },
  dateLabel: "verified_on",
  date: "2026-11-02",
});

describe("MaterialDetail -- headline status", () => {
  it("shows the deciding layer's status, labeled with that layer", () => {
    render(
      <MaterialDetail
        page={makePage({
          rule: makeRule({ acceptedStatus: "accepted" }),
          status: "rejected",
          decidingLayer: "state",
          layers: [
            makeLayerStatement({ status: "accepted" }),
            { ...stateLayer, status: "rejected" },
          ],
        })}
      />,
    );
    const headline = screen.getByTestId("headline-status");
    expect(headline).toHaveTextContent("Not accepted");
    expect(headline).toHaveTextContent("State rule decides");
    expect(screen.queryByText(/^accepted$/)).not.toBeInTheDocument();
  });

  it("shows the local layer's status when the local rule decides", () => {
    render(
      <MaterialDetail
        page={makePage({
          status: "conditional",
          decidingLayer: "local",
          layers: [makeLayerStatement({ status: "conditional" })],
        })}
      />,
    );
    const headline = screen.getByTestId("headline-status");
    expect(headline).toHaveTextContent("Conditional");
    expect(headline).toHaveTextContent("Local rule decides");
  });

  it("shows no single status when the answer is split or refused", () => {
    render(
      <MaterialDetail
        page={makePage({
          rule: makeRule({ acceptedStatus: "accepted" }),
          decidingLayer: null,
          layers: [],
        })}
      />,
    );
    const headline = screen.getByTestId("headline-status");
    expect(headline).toHaveTextContent("No single answer");
    expect(headline).not.toHaveTextContent(/rule decides/);
    expect(screen.queryByText(/^accepted$/i)).not.toBeInTheDocument();
  });
});

describe("MaterialDetail -- disposition follows the deciding layer", () => {
  it("shows the local layer's action when the local rule decides", () => {
    render(
      <MaterialDetail
        page={makePage({
          decidingLayer: "local",
          layers: [
            makeLayerStatement({
              action: {
                disposition: "drop-off",
                preparationSteps: [],
                stepSources: [],
              },
            }),
          ],
        })}
      />,
    );
    expect(screen.getByTestId("disposition")).toHaveTextContent("drop-off");
  });

  it("shows the state layer's action, not the local rule's, when the state decides", () => {
    render(
      <MaterialDetail
        page={makePage({
          rule: makeRule({
            disposition: "curbside_recycle",
            preparationSteps: ["Rinse the can"],
          }),
          decidingLayer: "state",
          layers: [
            makeLayerStatement(),
            {
              ...stateLayer,
              status: "rejected",
              action: {
                disposition: "trash",
                preparationSteps: ["Bag it"],
                stepSources: [],
              },
            },
          ],
        })}
      />,
    );
    expect(screen.getByTestId("disposition")).toHaveTextContent("trash");
    expect(screen.queryByText("curbside recycle")).not.toBeInTheDocument();
    expect(screen.getByText("Bag it")).toBeInTheDocument();
    expect(screen.queryByText("Rinse the can")).not.toBeInTheDocument();
  });

  it("shows no disposition or local rule details when no layer decides", () => {
    render(
      <MaterialDetail
        page={makePage({
          rule: makeRule({
            disposition: "curbside_recycle",
            preparationSteps: ["Rinse the can"],
            exceptions: ["Not aerosol cans"],
            warnings: ["Do not crush"],
          }),
          decidingLayer: null,
          layers: [
            makeLayerStatement({ status: "accepted" }),
            { ...stateLayer, status: "rejected" },
          ],
        })}
      />,
    );
    expect(screen.queryByTestId("disposition")).not.toBeInTheDocument();
    expect(screen.queryByText("curbside recycle")).not.toBeInTheDocument();
    expect(screen.queryByText("Preparation steps")).not.toBeInTheDocument();
    expect(screen.queryByText("Exceptions")).not.toBeInTheDocument();
    expect(screen.queryByText("Warnings")).not.toBeInTheDocument();
  });

  it("headlines a conflicted answer as the row does", () => {
    render(
      <MaterialDetail
        page={makePage({
          status: "conflicted",
          decidingLayer: null,
          layers: [
            makeLayerStatement({ status: "accepted" }),
            { ...stateLayer, status: "rejected" },
          ],
        })}
      />,
    );
    expect(screen.getByTestId("headline-status")).toHaveTextContent(
      "Sources disagree",
    );
  });

  it("shows no disposition when the answer is refused", () => {
    render(
      <MaterialDetail page={makePage({ decidingLayer: null, layers: [] })} />,
    );
    expect(screen.queryByTestId("disposition")).not.toBeInTheDocument();
  });

  it("shows no local exceptions or warnings when the state decides", () => {
    render(
      <MaterialDetail
        page={makePage({
          rule: makeRule({
            exceptions: ["Not aerosol cans"],
            warnings: ["Do not crush"],
          }),
          decidingLayer: "state",
          layers: [makeLayerStatement(), stateLayer],
        })}
      />,
    );
    expect(screen.queryByText("Exceptions")).not.toBeInTheDocument();
    expect(screen.queryByText("Warnings")).not.toBeInTheDocument();
  });
});

const localDecides = (
  action = makeLayerStatement().action,
): Pick<MaterialPage, "decidingLayer" | "layers"> => ({
  decidingLayer: "local",
  layers: [makeLayerStatement({ action })],
});

describe("MaterialDetail -- empty arrays render no section", () => {
  it("renders no Preparation steps section when array is empty", () => {
    render(
      <MaterialDetail
        page={makePage(
          localDecides({
            disposition: "recycling",
            preparationSteps: [],
            stepSources: [],
          }),
        )}
      />,
    );
    expect(screen.queryByText("Preparation steps")).not.toBeInTheDocument();
  });

  it("renders no Exceptions section when array is empty", () => {
    render(
      <MaterialDetail
        page={makePage({
          ...localDecides(),
          rule: makeRule({ exceptions: [] }),
        })}
      />,
    );
    expect(screen.queryByText("Exceptions")).not.toBeInTheDocument();
  });

  it("renders no Warnings section when array is empty", () => {
    render(
      <MaterialDetail
        page={makePage({ ...localDecides(), rule: makeRule({ warnings: [] }) })}
      />,
    );
    expect(screen.queryByText("Warnings")).not.toBeInTheDocument();
  });
});

describe("MaterialDetail -- non-empty arrays render their items", () => {
  it("renders the deciding layer's preparation steps when present", () => {
    render(
      <MaterialDetail
        page={makePage(
          localDecides({
            disposition: "recycling",
            preparationSteps: ["Rinse the can", "Remove the lid"],
            stepSources: [],
          }),
        )}
      />,
    );
    expect(screen.getByText("Preparation steps")).toBeInTheDocument();
    expect(screen.getByText("Rinse the can")).toBeInTheDocument();
    expect(screen.getByText("Remove the lid")).toBeInTheDocument();
  });

  it("renders exceptions when present", () => {
    render(
      <MaterialDetail
        page={makePage({
          ...localDecides(),
          rule: makeRule({
            acceptedStatus: "conditional",
            exceptions: ["Not aerosol cans"],
          }),
        })}
      />,
    );
    expect(screen.getByText("Exceptions")).toBeInTheDocument();
    expect(screen.getByText("Not aerosol cans")).toBeInTheDocument();
  });

  it("renders warnings when present", () => {
    render(
      <MaterialDetail
        page={makePage({
          ...localDecides(),
          rule: makeRule({ warnings: ["Do not crush"] }),
        })}
      />,
    );
    expect(screen.getByText("Warnings")).toBeInTheDocument();
    expect(screen.getByText("Do not crush")).toBeInTheDocument();
  });
});

describe("MaterialDetail -- citations", () => {
  it("renders a blockquote when citation has a quote", () => {
    render(
      <MaterialDetail
        page={makePage({
          citations: [
            makeCitation({ quote: "Aluminum cans are accepted curbside." }),
          ],
        })}
      />,
    );
    const blockquote = screen.getByRole("blockquote");
    expect(blockquote).toHaveTextContent(
      "Aluminum cans are accepted curbside.",
    );
  });

  it("renders no blockquote when citation quote is null", () => {
    render(
      <MaterialDetail
        page={makePage({ citations: [makeCitation({ quote: null })] })}
      />,
    );
    expect(screen.queryByRole("blockquote")).not.toBeInTheDocument();
  });

  it("renders no Sources section when citations array is empty (INV-PROD-001 regression)", () => {
    render(<MaterialDetail page={makePage({ citations: [] })} />);
    expect(screen.queryByText("Sources")).not.toBeInTheDocument();
  });
});

describe("MaterialDetail -- state layer", () => {
  it("shows the state layer with its quote, source and dated label", () => {
    render(
      <MaterialDetail
        page={makePage({
          decidingLayer: "local",
          layers: [makeLayerStatement(), stateLayer],
        })}
      />,
    );
    expect(screen.getByText("State: Colorado")).toBeInTheDocument();
    expect(
      screen.getByText("Aluminum cans are on the statewide recyclables list."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Colorado Statewide List" }),
    ).toHaveAttribute("href", STATE_URL);
    expect(screen.getByText("Verified on 2026-11-02")).toBeInTheDocument();
  });

  it("shows each layer's own status", () => {
    render(
      <MaterialDetail
        page={makePage({
          decidingLayer: "local",
          layers: [makeLayerStatement({ status: "rejected" }), stateLayer],
        })}
      />,
    );
    const localBlock = screen.getByText("Local: Denver").parentElement;
    const stateBlock = screen.getByText("State: Colorado").parentElement;
    expect(localBlock).toHaveTextContent("Not accepted");
    expect(stateBlock).toHaveTextContent("Accepted");
  });

  it("marks the deciding layer", () => {
    render(
      <MaterialDetail
        page={makePage({
          decidingLayer: "state",
          layers: [makeLayerStatement(), stateLayer],
        })}
      />,
    );
    expect(screen.getAllByText("Decides")).toHaveLength(1);
    const stateBlock = screen.getByText("State: Colorado").parentElement;
    expect(stateBlock).toHaveTextContent("Decides");
  });

  it("shows no layers when the layered answer is refused or split", () => {
    render(<MaterialDetail page={makePage({ layers: [] })} />);
    expect(screen.queryByText(/^State:/)).not.toBeInTheDocument();
    expect(screen.queryByText("Decides")).not.toBeInTheDocument();
    expect(screen.getByText("No single answer")).toBeInTheDocument();
    expect(screen.queryByText(/^accepted$/i)).not.toBeInTheDocument();
  });
});
