import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AskBox } from "@/components/ask-box/ask-box";
import {
  makeItemAnswer,
  makeNotFound,
  makeOkLookup,
} from "@/tests/fixtures/answers";

// Mock the Server Action so tests don't hit the network.
vi.mock("@/app/ask/actions", () => ({
  submitLookup: vi.fn(),
}));

import { submitLookup } from "@/app/ask/actions";
const mockSubmitLookup = vi.mocked(submitLookup);

describe("AskBox -- form renders", () => {
  it("renders location input with placeholder", () => {
    render(<AskBox />);
    expect(
      screen.getByPlaceholderText("Colorado city or ZIP"),
    ).toBeInTheDocument();
  });

  it("renders the item input with placeholder", () => {
    render(<AskBox />);
    expect(
      screen.getByPlaceholderText("e.g. aluminum can"),
    ).toBeInTheDocument();
  });

  it("renders a submit button", () => {
    render(<AskBox />);
    expect(screen.getByRole("button", { name: /ask/i })).toBeInTheDocument();
  });
});

describe("AskBox -- happy path renders answer card", () => {
  beforeEach(() => {
    mockSubmitLookup.mockResolvedValue(
      makeOkLookup(
        makeItemAnswer({
          action: {
            disposition: "recycling",
            preparationSteps: [],
            stepSources: [],
          },
        }),
      ),
    );
  });

  it("sends the item and location to the lookup", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(
      screen.getByPlaceholderText("e.g. aluminum can"),
      "aluminum can",
    );
    await user.click(screen.getByRole("button", { name: /ask/i }));

    expect(mockSubmitLookup).toHaveBeenCalledWith({
      item: "aluminum can",
      location: "Denver",
    });
  });

  it("renders the answer card after submit", async () => {
    // delay: null eliminates inter-keystroke delays that cause
    // timeouts under full-suite vitest worker contention.
    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(
      screen.getByPlaceholderText("e.g. aluminum can"),
      "aluminum can",
    );
    await user.click(screen.getByRole("button", { name: /ask/i }));

    await waitFor(() => {
      expect(screen.getByText("What to do: recycling")).toBeInTheDocument();
    });
  });

  it("disables button and shows Checking... while in-flight", async () => {
    const okAnswer = makeOkLookup();
    let resolve: (v: typeof okAnswer) => void;
    const deferred = new Promise<typeof okAnswer>((res) => (resolve = res));
    mockSubmitLookup.mockReturnValueOnce(deferred);

    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(
      screen.getByPlaceholderText("e.g. aluminum can"),
      "aluminum can",
    );
    await user.click(screen.getByRole("button", { name: /ask/i }));

    const btn = screen.getByRole("button", { name: /checking/i });
    expect(btn).toBeDisabled();

    resolve!(okAnswer);
    await waitFor(() => {
      expect(screen.getByText("What to do: recycling")).toBeInTheDocument();
    });
  });
});

describe("AskBox -- no match", () => {
  it("shows the closest items as suggestions", async () => {
    mockSubmitLookup.mockResolvedValue(
      makeOkLookup(makeNotFound(["Aluminum Cans"])),
    );
    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(screen.getByPlaceholderText("e.g. aluminum can"), "alumnm");
    await user.click(screen.getByRole("button", { name: /ask/i }));

    await waitFor(() => {
      expect(screen.getByText(/did you mean/i)).toBeInTheDocument();
    });
    expect(screen.getByText("Aluminum Cans")).toBeInTheDocument();
  });
});

describe("AskBox -- error state", () => {
  beforeEach(() => {
    mockSubmitLookup.mockResolvedValue({
      ok: false,
      error: "internal_error",
    });
  });

  it("renders error message when action returns ok:false", async () => {
    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(
      screen.getByPlaceholderText("e.g. aluminum can"),
      "aluminum can",
    );
    await user.click(screen.getByRole("button", { name: /ask/i }));

    await waitFor(() => {
      expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
    });

    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });
});

describe("AskBox -- the server cannot be reached", () => {
  it("says so and lets the person ask again", async () => {
    mockSubmitLookup.mockRejectedValue(new Error("offline"));
    const user = userEvent.setup({ delay: null });
    render(<AskBox />);

    await user.type(
      screen.getByPlaceholderText("Colorado city or ZIP"),
      "Denver",
    );
    await user.type(screen.getByPlaceholderText("e.g. aluminum can"), "can");
    await user.click(screen.getByRole("button", { name: /ask/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /ask/i })).toBeEnabled();
  });
});
