import { beforeEach, describe, expect, it, vi } from "vitest";
import * as city from "@/app/recycling/colorado/denver/page";
import * as material from "@/app/recycling/colorado/denver/[material]/page";
import { fetchMaterialPage, type MaterialPage } from "@/lib/api";
import { makePage, makeRule } from "../fixtures/materials";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<object>()),
  fetchMaterialPage: vi.fn(),
}));

async function description(status: MaterialPage["status"]) {
  vi.mocked(fetchMaterialPage).mockResolvedValue(
    makePage({
      status,
      rule: makeRule({ acceptedStatus: "accepted" }),
    }),
  );
  const { description } = await material.generateMetadata({
    params: Promise.resolve({ material: "book" }),
  });
  return description;
}

describe("Denver pages", () => {
  beforeEach(() => vi.mocked(fetchMaterialPage).mockReset());

  it("describes the page's own answer, not one of its rules'", async () => {
    expect(await description("rejected")).toContain("status: rejected");
  });

  it("gives no status when the answer is unknown", async () => {
    expect(await description("unknown")).not.toContain("status");
  });

  it("refresh hourly, so a published rule change shows", () => {
    expect([city.revalidate, material.revalidate]).toEqual([3600, 3600]);
  });
});
