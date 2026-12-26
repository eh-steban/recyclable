import { describe, it, expect, vi, afterEach } from "vitest";

async function loadPageExtensions(): Promise<string[] | undefined> {
  vi.resetModules();
  const { default: config } = await import("@/next.config");
  return config.pageExtensions;
}

// Guards INV-AUTH-003: admin pages are built only on the local stack.
describe("next.config pageExtensions", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("leaves admin pages out when ADMIN_ENABLED is unset", async () => {
    vi.stubEnv("ADMIN_ENABLED", undefined);

    const extensions = await loadPageExtensions();

    expect(extensions).not.toContain("admin.tsx");
    expect(extensions).not.toContain("admin.ts");
    expect(extensions).toContain("tsx");
  });

  it("leaves admin pages out when ADMIN_ENABLED is false", async () => {
    vi.stubEnv("ADMIN_ENABLED", "false");

    const extensions = await loadPageExtensions();

    expect(extensions).not.toContain("admin.tsx");
  });

  it("builds admin pages when ADMIN_ENABLED is true", async () => {
    vi.stubEnv("ADMIN_ENABLED", "true");

    const extensions = await loadPageExtensions();

    expect(extensions).toContain("admin.tsx");
    expect(extensions).toContain("admin.ts");
    expect(extensions).toContain("tsx");
  });

  it("lists the admin extensions before the plain ones", async () => {
    vi.stubEnv("ADMIN_ENABLED", "true");

    const extensions = (await loadPageExtensions()) ?? [];

    expect(extensions.indexOf("admin.tsx")).toBeLessThan(
      extensions.indexOf("tsx"),
    );
  });
});
