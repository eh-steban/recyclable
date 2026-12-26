import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BatchReview } from "@/components/batch-review";
import {
  BATCH_ID,
  SOURCE_URL,
  makeAliasProposal,
  makeBatchReview,
  makeCatchAllProposal,
  makeParentProposal,
  makeRuleProposal,
} from "@/tests/fixtures/batches";

vi.mock("@/app/admin/ingestion/actions", () => ({
  approveBatch: vi.fn(),
  rejectRule: vi.fn(),
  rejectAlias: vi.fn(),
  approveAlias: vi.fn(),
  approveRule: vi.fn(),
}));

import {
  approveAlias,
  approveBatch,
  approveRule,
  rejectAlias,
  rejectRule,
} from "@/app/admin/ingestion/actions";

beforeEach(() => {
  vi.mocked(approveBatch).mockReset();
  vi.mocked(approveBatch).mockResolvedValue({ ok: true });
  vi.mocked(rejectRule).mockReset();
  vi.mocked(rejectRule).mockResolvedValue({ ok: true });
  vi.mocked(rejectAlias).mockReset();
  vi.mocked(rejectAlias).mockResolvedValue({ ok: true });
  vi.mocked(approveAlias).mockReset();
  vi.mocked(approveAlias).mockResolvedValue({ ok: true });
  vi.mocked(approveRule).mockReset();
  vi.mocked(approveRule).mockResolvedValue({ ok: true });
});

function section(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

describe("BatchReview -- header and approval", () => {
  it("names the batch's source place and links its page", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          source: { url: SOURCE_URL, place: "City and County of Denver" },
        })}
      />,
    );

    expect(
      screen.getByRole("heading", { name: /City and County of Denver/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: SOURCE_URL })).toHaveAttribute(
      "href",
      SOURCE_URL,
    );
  });

  it("names a demand batch, which has no source, by its origin", () => {
    render(
      <BatchReview
        batch={makeBatchReview({ origin: "demand", source: null })}
      />,
    );

    expect(
      screen.getByRole("heading", { name: /demand batch/i }),
    ).toBeInTheDocument();
  });

  it("approves a pending batch", async () => {
    const user = userEvent.setup();
    render(<BatchReview batch={makeBatchReview({ state: "pending" })} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(approveBatch).toHaveBeenCalledWith(BATCH_ID, []);
  });

  it("approves a pending batch with the checked aliases as analogies", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "pending",
          aliases: [
            makeAliasProposal({ id: "alias-1", alias: "soiled gift box" }),
            makeAliasProposal({ id: "alias-2", alias: "pop can" }),
          ],
        })}
      />,
    );

    await user.click(
      within(section("Aliases")).getAllByRole("checkbox", {
        name: "analogy",
      })[0],
    );
    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(approveBatch).toHaveBeenCalledWith(BATCH_ID, ["alias-1"]);
  });

  it("shows a refused batch approval", async () => {
    vi.mocked(approveBatch).mockResolvedValue({
      ok: false,
      error: "not_found",
      detail: "alias-1",
    });
    const user = userEvent.setup();
    render(<BatchReview batch={makeBatchReview({ state: "pending" })} />);

    await user.click(screen.getByRole("button", { name: "Approve batch" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Not found/);
  });

  it("offers no approval on an approved batch", () => {
    render(<BatchReview batch={makeBatchReview({ state: "approved" })} />);

    expect(
      screen.queryByRole("button", { name: "Approve batch" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/approved/)).toBeInTheDocument();
  });
});

describe("BatchReview -- rules", () => {
  it("lists failed rules before the rest", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [
            makeRuleProposal({ id: "r-ok", material: "glass bottle" }),
            makeRuleProposal({
              id: "r-failed",
              material: "plastic bag",
              state: "failed",
              jevFailures: 3,
            }),
          ],
        })}
      />,
    );

    const failed = section("Failed rules");
    const rules = section("Rules");
    expect(within(failed).getByText("plastic bag")).toBeInTheDocument();
    expect(within(failed).queryByText("glass bottle")).not.toBeInTheDocument();
    expect(within(rules).getByText("glass bottle")).toBeInTheDocument();
    expect(
      failed.compareDocumentPosition(rules) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("shows a rule's qualifier", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [
            makeRuleProposal({ material: "pizza box", qualifier: "greasy" }),
          ],
        })}
      />,
    );

    expect(within(section("Rules")).getByText(/greasy/)).toBeInTheDocument();
  });

  it("shows a rule's quote, source and Jev's read", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [
            makeRuleProposal({
              quote: "Rinse all cans before recycling",
              sourceUrl: "https://example.org/cans",
              jevRead: {
                model: "jev-1.13.0",
                answers: [
                  {
                    question: "same_meaning",
                    choice: "yes",
                    probability: 0.93,
                  },
                ],
              },
            }),
          ],
        })}
      />,
    );

    const rules = section("Rules");
    expect(
      within(rules).getByText("Rinse all cans before recycling"),
    ).toBeInTheDocument();
    expect(
      within(rules).getByRole("link", { name: "https://example.org/cans" }),
    ).toBeInTheDocument();
    expect(within(rules).getByText(/same_meaning/)).toHaveTextContent(
      /yes.*0\.93/,
    );
  });

  it("marks a rule that replaces a current rule", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [
            makeRuleProposal({
              replacesRuleId: "00000000-0000-0000-0000-00000000aaaa",
            }),
          ],
        })}
      />,
    );

    expect(
      within(section("Rules")).getByText(/replaces a current rule/i),
    ).toBeInTheDocument();
  });

  it("rejects a pending rule", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ id: "rule-7", state: "pending" })],
        })}
      />,
    );

    await user.click(
      within(section("Rules")).getByRole("button", { name: "Reject rule" }),
    );

    expect(rejectRule).toHaveBeenCalledWith(BATCH_ID, "rule-7");
  });

  it("offers no reject on a rule already rejected", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ state: "rejected" })],
        })}
      />,
    );

    expect(
      within(section("Rules")).queryByRole("button", { name: "Reject rule" }),
    ).not.toBeInTheDocument();
  });

  it("offers no reject once the batch is approved", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          rules: [makeRuleProposal({ state: "approved" })],
        })}
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Reject rule" }),
    ).not.toBeInTheDocument();
  });

  it("approves a pending rule alone", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ id: "rule-7", state: "pending" })],
        })}
      />,
    );

    await user.click(
      within(section("Rules")).getByRole("button", {
        name: "Approve rule alone",
      }),
    );

    expect(approveRule).toHaveBeenCalledWith(BATCH_ID, "rule-7");
  });

  it("approves a failed rule alone", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ id: "rule-8", state: "failed" })],
        })}
      />,
    );

    await user.click(
      within(section("Failed rules")).getByRole("button", {
        name: "Approve rule alone",
      }),
    );

    expect(approveRule).toHaveBeenCalledWith(BATCH_ID, "rule-8");
  });

  it("says the rule is already decided when approval alone is refused", async () => {
    vi.mocked(approveRule).mockResolvedValue({
      ok: false,
      error: "rule_not_pending",
      detail: null,
    });
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ state: "pending" })],
        })}
      />,
    );

    await user.click(
      within(section("Rules")).getByRole("button", {
        name: "Approve rule alone",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /already been decided/i,
    );
  });

  it("offers no approve-alone on a decided rule or an approved batch", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          rules: [
            makeRuleProposal({ id: "rule-1", state: "approved" }),
            makeRuleProposal({ id: "rule-2", state: "rejected" }),
          ],
        })}
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Approve rule alone" }),
    ).not.toBeInTheDocument();
  });
});

describe("BatchReview -- a rule from a line of several items", () => {
  it("shows the item's own words, with the whole line folded away", () => {
    const rule = makeRuleProposal({
      material: "eggshell",
      sourceWording: "Dairy, Eggshells, Fruits",
      quote: "Eggshells",
    });
    render(<BatchReview batch={makeBatchReview({ rules: [rule] })} />);

    expect(screen.getByText("Eggshells")).toBeInTheDocument();
    expect(screen.getByText("Full line")).toBeVisible();
    expect(screen.getByText(/Dairy/)).not.toHaveAttribute("open");
    expect(screen.queryByText(/Source wording/)).not.toBeInTheDocument();
  });

  it.each(["Egg shells", "No Eggshells"])(
    "shows the model's wording %s when the page says otherwise",
    (wording) => {
      const rule = makeRuleProposal({
        sourceWording: wording,
        quote: "Eggshells",
      });
      render(<BatchReview batch={makeBatchReview({ rules: [rule] })} />);

      expect(screen.getByText(`Source wording: ${wording}`)).toBeVisible();
      expect(screen.queryByText("Full line")).not.toBeInTheDocument();
    },
  );
});

describe("BatchReview -- dropped rules", () => {
  it("lists dropped rules in their own section with no controls", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          dropped: [
            makeRuleProposal({
              material: "styrofoam",
              sourceWording: "Foam cups",
              state: "dropped",
              quote: null,
            }),
          ],
        })}
      />,
    );

    const dropped = section("Dropped rules");
    expect(within(dropped).getByText("styrofoam")).toBeInTheDocument();
    expect(within(dropped).getByText(/Foam cups/)).toBeInTheDocument();
    expect(within(dropped).queryByRole("button")).not.toBeInTheDocument();
    expect(
      within(section("Rules")).queryByText("styrofoam"),
    ).not.toBeInTheDocument();
  });
});

describe("BatchReview -- aliases", () => {
  it("marks an alias Jev rejected and shows Jev's read", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          aliases: [
            makeAliasProposal({
              alias: "tin foil",
              state: "jev_rejected",
              jevRead: {
                model: "jev-1.13.0",
                answers: [
                  { question: "same_thing", choice: "no", probability: 0.81 },
                ],
              },
            }),
          ],
        })}
      />,
    );

    const aliases = section("Aliases");
    expect(within(aliases).getByText(/rejected by Jev/i)).toBeInTheDocument();
    expect(within(aliases).getByText(/same_thing/)).toHaveTextContent(
      /no.*0\.81/,
    );
  });

  it("shows the doubtful aliases and folds a long list of sure ones", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          aliases: [
            ...Array.from({ length: 11 }, (_, i) =>
              makeAliasProposal({ id: `sure-${i}`, alias: `sure name ${i}` }),
            ),
            makeAliasProposal({
              id: "doubt",
              alias: "hot dog",
              state: "jev_rejected",
            }),
          ],
        })}
      />,
    );

    const aliases = within(section("Aliases"));
    expect(aliases.getByText("hot dog")).toBeVisible();
    expect(aliases.getByText("sure name 0")).not.toBeVisible();
    expect(aliases.getByText(/11 other names/)).toBeVisible();
  });

  it("keeps an analogy ticked when rejecting a doubtful alias grows the list", async () => {
    const sure = Array.from({ length: 10 }, (_, i) =>
      makeAliasProposal({ id: `sure-${i}`, alias: `sure name ${i}` }),
    );
    const doubtful = makeAliasProposal({ id: "doubt", state: "jev_rejected" });
    const review = (state: string) => (
      <BatchReview
        batch={makeBatchReview({ aliases: [...sure, { ...doubtful, state }] })}
      />
    );
    const { rerender } = render(review("jev_rejected"));
    const [first] = within(section("Aliases")).getAllByRole("checkbox", {
      name: "analogy",
    });
    await userEvent.click(first);

    rerender(review("rejected"));

    expect(first).toBeInTheDocument();
    expect(first).toBeChecked();
  });

  it("approves an alias Jev rejected by itself", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          aliases: [
            makeAliasProposal({ id: "alias-3", state: "jev_rejected" }),
          ],
        })}
      />,
    );

    await user.click(
      within(section("Aliases")).getByRole("button", {
        name: "Approve alias alone",
      }),
    );

    expect(approveAlias).toHaveBeenCalledWith(BATCH_ID, "alias-3", false);
  });

  it("approves an alias Jev rejected as an analogy", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          aliases: [
            makeAliasProposal({ id: "alias-3", state: "jev_rejected" }),
          ],
        })}
      />,
    );

    await user.click(
      within(section("Aliases")).getByRole("button", {
        name: "Approve as analogy",
      }),
    );

    expect(approveAlias).toHaveBeenCalledWith(BATCH_ID, "alias-3", true);
  });

  it("offers the analogy checkbox on a pending alias only", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "pending",
          aliases: [
            makeAliasProposal({ id: "alias-1", alias: "soiled gift box" }),
            makeAliasProposal({
              id: "alias-2",
              alias: "pop can",
              state: "jev_rejected",
            }),
          ],
        })}
      />,
    );

    const boxes = within(section("Aliases")).getAllByRole("checkbox", {
      name: "analogy",
    });
    expect(boxes).toHaveLength(1);
    expect(boxes[0]).toHaveAttribute("value", "alias-1");
  });

  it("offers no analogy checkbox once the batch is approved", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          aliases: [makeAliasProposal({ state: "pending" })],
        })}
      />,
    );

    expect(
      within(section("Aliases")).queryByRole("checkbox"),
    ).not.toBeInTheDocument();
  });

  it("offers no approve-alone on a pending batch", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          aliases: [makeAliasProposal({ state: "jev_rejected" })],
        })}
      />,
    );

    const aliases = section("Aliases");
    expect(within(aliases).getByText(/rejected by Jev/i)).toBeInTheDocument();
    expect(
      within(aliases).getByRole("button", { name: "Reject alias" }),
    ).toBeInTheDocument();
    expect(
      within(aliases).queryByRole("button", { name: "Approve alias alone" }),
    ).not.toBeInTheDocument();
  });

  it("offers approve-alone once the batch is approved", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          state: "approved",
          aliases: [makeAliasProposal({ state: "jev_rejected" })],
        })}
      />,
    );

    const aliases = section("Aliases");
    expect(
      within(aliases).getByRole("button", { name: "Approve alias alone" }),
    ).toBeInTheDocument();
    expect(
      within(aliases).queryByRole("button", { name: "Reject alias" }),
    ).not.toBeInTheDocument();
  });

  it("rejects a pending alias and offers it no approve-alone", async () => {
    const user = userEvent.setup();
    render(
      <BatchReview
        batch={makeBatchReview({
          aliases: [
            makeAliasProposal({
              id: "alias-4",
              alias: "pop can",
              state: "pending",
            }),
          ],
        })}
      />,
    );

    const aliases = section("Aliases");
    expect(
      within(aliases).queryByRole("button", { name: "Approve alias alone" }),
    ).not.toBeInTheDocument();
    await user.click(
      within(aliases).getByRole("button", { name: "Reject alias" }),
    );

    expect(rejectAlias).toHaveBeenCalledWith(BATCH_ID, "alias-4");
  });

  it("shows the alias's material and reason", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          aliases: [
            makeAliasProposal({
              alias: "pop can",
              material: "aluminum can",
              reason: "regional word for a soda can",
            }),
          ],
        })}
      />,
    );

    const aliases = section("Aliases");
    expect(within(aliases).getByText("pop can")).toBeInTheDocument();
    expect(within(aliases).getByText(/aluminum can/)).toBeInTheDocument();
    expect(
      within(aliases).getByText(/regional word for a soda can/),
    ).toBeInTheDocument();
  });
});

describe("BatchReview -- parents and catch-all", () => {
  it("shows each parent with its children", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          parents: [
            makeParentProposal({
              name: "metal can",
              children: ["aluminum can", "steel can"],
            }),
          ],
        })}
      />,
    );

    const parents = section("Parents");
    expect(within(parents).getByText("metal can")).toBeInTheDocument();
    expect(within(parents).getByText("aluminum can")).toBeInTheDocument();
    expect(within(parents).getByText("steel can")).toBeInTheDocument();
  });

  it("shows the catch-all's quote and source", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          catchAlls: [
            makeCatchAllProposal({
              quote: "Everything else goes in the trash.",
              sourceUrl: "https://example.org/trash",
            }),
          ],
        })}
      />,
    );

    const catchAll = section("Catch-all");
    expect(
      within(catchAll).getByText("Everything else goes in the trash."),
    ).toBeInTheDocument();
    expect(
      within(catchAll).getByRole("link", { name: "https://example.org/trash" }),
    ).toBeInTheDocument();
  });

  it("says a catch-all no passage anchors will not be written", () => {
    render(
      <BatchReview
        batch={makeBatchReview({
          catchAlls: [makeCatchAllProposal({ quote: null })],
        })}
      />,
    );

    expect(
      within(section("Catch-all")).getByText(/no passage.*not be written/i),
    ).toBeInTheDocument();
  });

  it("says None for an empty section", () => {
    render(<BatchReview batch={makeBatchReview({ parents: [] })} />);

    expect(within(section("Parents")).getByText("None.")).toBeInTheDocument();
  });
});

describe("BatchReview -- what changed since the previous batch", () => {
  const previous = {
    material: "tray",
    qualifier: "pie",
    quote: "Pie trays",
    acceptedStatus: "rejected",
    disposition: "landfill",
    steps: [
      { statedSupport: "rinse it", quote: "Rinse trays.", sourceUrl: null },
    ],
    effectiveFrom: null,
  };
  const batch = makeBatchReview({
    rules: [
      makeRuleProposal({ id: "r1", material: "old jar", state: "failed" }),
      makeRuleProposal({
        id: "r2",
        material: "foil tray",
        change: { previous, differences: ["name", "answer", "steps"] },
      }),
      makeRuleProposal({
        id: "r3",
        material: "new cup",
        change: { previous: null, differences: [] },
      }),
    ],
    aliases: [
      makeAliasProposal({ id: "a1", alias: "soda can" }),
      makeAliasProposal({ id: "a2", alias: "pop can", changed: true }),
    ],
    comparedWith: {
      startedAt: "2026-12-12T09:00:00Z",
      state: "retired",
      gone: [previous],
    },
  });

  it("shows only the changed proposals, each with what it was", () => {
    render(<BatchReview batch={batch} />);

    expect(screen.queryByText("old jar")).not.toBeInTheDocument();
    expect(screen.queryByText("soda can")).not.toBeInTheDocument();
    expect(screen.getByText("pop can")).toBeInTheDocument();
    const rules = within(section("Rules, changed only"));
    expect(rules.getByText("Name was: tray (pie)")).toBeInTheDocument();
    expect(
      rules.getByText("Answer was: rejected, landfill"),
    ).toBeInTheDocument();
    expect(rules.getByText("Steps were: Rinse trays.")).toBeInTheDocument();
    expect(rules.getByText("New rule")).toBeInTheDocument();
    expect(
      within(section("Rules no longer proposed")).getByText("tray (pie)"),
    ).toBeInTheDocument();
  });

  it("says what is hidden and that approval covers it", () => {
    render(<BatchReview batch={batch} />);

    expect(
      screen.getByText(/2 of 3 rules and 1 of 2 aliases are new or changed/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/1 of them flagged by Jev.*approves them too/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Show everything" }),
    ).toHaveAttribute("href", `/admin/ingestion/${BATCH_ID}?show=all`);
  });

  it("says how many hidden names Jev rejected", () => {
    const rejected = makeAliasProposal({
      id: "00000000-0000-0000-0000-0000000000a9",
      alias: "yogurt lid",
      state: "jev_rejected",
    });
    render(
      <BatchReview
        batch={{ ...batch, aliases: [...batch.aliases, rejected] }}
      />,
    );

    expect(screen.queryByText("yogurt lid")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /1 of them a name Jev rejected.*approves them too, but not the names Jev rejected/,
      ),
    ).toBeVisible();
  });

  it.each([
    ["retired", 1],
    ["approved", 0],
  ])("warns when the compared run is %s, not approved", (state, warnings) => {
    const comparedWith = { startedAt: "2026-12-12T09:00:00Z", state, gone: [] };
    render(<BatchReview batch={{ ...batch, comparedWith }} />);

    expect(screen.queryAllByText(/That run was never approved/)).toHaveLength(
      warnings,
    );
  });

  it("shows every proposal on request", () => {
    render(<BatchReview batch={batch} showAll />);

    expect(screen.getByText("old jar")).toBeInTheDocument();
    expect(screen.getByText("soda can")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Show only what changed" }),
    ).toHaveAttribute("href", `/admin/ingestion/${BATCH_ID}`);
  });

  it("shows every rule of a batch with no previous one", () => {
    render(<BatchReview batch={{ ...batch, comparedWith: null }} />);

    expect(screen.getByText("old jar")).toBeInTheDocument();
    expect(screen.queryByText(/changed since/)).not.toBeInTheDocument();
  });
});

describe("BatchReview -- a step no passage supports", () => {
  it("is marked as not found on the page", () => {
    const step = { statedSupport: "rinse it", quote: null, sourceUrl: null };
    render(
      <BatchReview
        batch={makeBatchReview({
          rules: [makeRuleProposal({ steps: [step] })],
        })}
      />,
    );

    expect(screen.getByText("not found on the page")).toBeInTheDocument();
  });
});
