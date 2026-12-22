import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LiveRules } from "@/components/live-rules";
import { SOURCE_URL } from "@/tests/fixtures/batches";
import {
  LIVE_RULE_ID,
  PLACE_SLUG,
  makeLiveRule,
} from "@/tests/fixtures/live-rules";

vi.mock("@/app/admin/ingestion/actions", () => ({
  retireRule: vi.fn(),
  proposeCorrection: vi.fn(),
  approveRule: vi.fn(),
  rejectRule: vi.fn(),
}));

import { retireRule } from "@/app/admin/ingestion/actions";

beforeEach(() => {
  vi.mocked(retireRule).mockReset();
  vi.mocked(retireRule).mockResolvedValue({ ok: true });
});

function ruleItem(material: string): HTMLElement {
  return screen.getByRole("listitem", { name: material });
}

describe("LiveRules", () => {
  beforeEach(() => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
  });

  it("asks before retiring and does nothing when the owner declines", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    vi.mocked(retireRule).mockClear();
    const user = userEvent.setup();
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{ place: "City and County of Denver", rules: [makeLiveRule()] }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Retire rule" }));

    expect(window.confirm).toHaveBeenCalled();
    expect(retireRule).not.toHaveBeenCalled();
  });

  it("names the place and shows each rule's quote, source and steps", () => {
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{
          place: "City and County of Denver",
          rules: [
            makeLiveRule({
              qualifier: "greasy",
              steps: ["All items should be empty."],
              effectiveFrom: "2027-01-01",
            }),
          ],
        }}
      />,
    );

    expect(
      screen.getByRole("heading", { name: /City and County of Denver/ }),
    ).toBeInTheDocument();
    const item = ruleItem("aluminum can");
    expect(within(item).getByText(/qualifier: greasy/)).toBeInTheDocument();
    expect(
      within(item).getByText("Aluminum beverage cans"),
    ).toBeInTheDocument();
    expect(
      within(item).getByRole("link", { name: SOURCE_URL }),
    ).toHaveAttribute("href", SOURCE_URL);
    expect(
      within(item).getByText("All items should be empty."),
    ).toBeInTheDocument();
    expect(
      within(item).getByText(/Effective from Jan 1, 2027/),
    ).toBeInTheDocument();
  });

  it("marks a rule approved while flagged failed as low confidence", () => {
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{
          place: "City and County of Denver",
          rules: [makeLiveRule({ confidence: "low" })],
        }}
      />,
    );

    expect(
      within(ruleItem("aluminum can")).getByText(/low confidence/i),
    ).toBeInTheDocument();
  });

  it("marks a hand-seeded rule, which has no extraction", () => {
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{
          place: "City and County of Denver",
          rules: [makeLiveRule({ extractionId: null })],
        }}
      />,
    );

    expect(
      within(ruleItem("aluminum can")).getByText(/hand-seeded/i),
    ).toBeInTheDocument();
  });

  it("retires a live rule", async () => {
    const user = userEvent.setup();
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{ place: "City and County of Denver", rules: [makeLiveRule()] }}
      />,
    );

    await user.click(
      within(ruleItem("aluminum can")).getByRole("button", {
        name: "Retire rule",
      }),
    );

    expect(retireRule).toHaveBeenCalledWith(PLACE_SLUG, LIVE_RULE_ID);
  });

  it("says the rule is no longer current when retiring is refused", async () => {
    vi.mocked(retireRule).mockResolvedValue({
      ok: false,
      error: "rule_not_current",
      detail: null,
    });
    const user = userEvent.setup();
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{ place: "City and County of Denver", rules: [makeLiveRule()] }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Retire rule" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /no longer current/i,
    );
  });

  it("offers a correction for each rule", () => {
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{ place: "City and County of Denver", rules: [makeLiveRule()] }}
      />,
    );

    expect(
      within(ruleItem("aluminum can")).getByRole("button", {
        name: "Correct rule",
      }),
    ).toBeInTheDocument();
  });

  it("says a place with no current rules has none", () => {
    render(
      <LiveRules
        slug={PLACE_SLUG}
        live={{ place: "City and County of Denver", rules: [] }}
      />,
    );

    expect(screen.getByText(/no current rules/i)).toBeInTheDocument();
  });
});
