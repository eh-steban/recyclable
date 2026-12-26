import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { isLocalHost } from "@/lib/admin/local-host";
import { proxy } from "../proxy";

function requestFor(host: string): NextRequest {
  return new NextRequest("http://localhost:3000/admin/ingestion", {
    headers: { host },
  });
}

describe("admin host check", () => {
  it.each(["localhost:3000", "127.0.0.1:3010", "[::1]:3000", "LOCALHOST"])(
    "lets %s through",
    (host) => {
      expect(isLocalHost(host)).toBe(true);
      expect(proxy(requestFor(host)).status).toBe(200);
    },
  );

  it.each([
    "attacker.example:3000",
    "localhost.attacker.example",
    "10.0.0.5:3000",
  ])("finds no page for %s", (host) => {
    expect(isLocalHost(host)).toBe(false);
    expect(proxy(requestFor(host)).status).toBe(404);
  });

  it("refuses a request with no host", () => {
    expect(isLocalHost(null)).toBe(false);
  });
});
