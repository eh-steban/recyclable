import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// The admin pages have no login (INV-AUTH-003, D16): binding to loopback
// is not enough on its own, since a rebound DNS name can reach it from a
// browser. Only a request addressed to this machine by name gets through.
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function isLocalHost(host: string | null): boolean {
  if (host === null) return false;
  const name = host.startsWith("[")
    ? host.slice(0, host.indexOf("]") + 1)
    : host.split(":")[0];
  return LOCAL_HOSTS.has(name.toLowerCase());
}

export function proxy(request: NextRequest): NextResponse {
  if (!isLocalHost(request.headers.get("host"))) {
    return new NextResponse("Forbidden", { status: 403 });
  }
  return NextResponse.next();
}

export const config = {
  matcher: "/admin/:path*",
};
