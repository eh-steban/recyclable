import type { NextConfig } from "next";

const PAGE_EXTENSIONS = ["tsx", "ts", "jsx", "js"];

// `page.admin.tsx` and its kin are routes only when this list holds
// `admin.tsx`, so no production build has an admin page (INV-AUTH-003,
// D16). The admin extensions come first: Next strips the first listed
// extension that matches, and `tsx` would leave the name `page.admin`.
const ADMIN_PAGE_EXTENSIONS = ["admin.tsx", "admin.ts"];

function adminEnabled(): boolean {
  const value = process.env.ADMIN_ENABLED?.trim().toLowerCase();
  return value === "true" || value === "1" || value === "yes";
}

const nextConfig: NextConfig = {
  output: "standalone",
  pageExtensions: adminEnabled()
    ? [...ADMIN_PAGE_EXTENSIONS, ...PAGE_EXTENSIONS]
    : PAGE_EXTENSIONS,
};

export default nextConfig;
