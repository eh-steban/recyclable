import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { isLocalHost } from "@/lib/admin/local-host";

// Server Actions can be posted to any route, so each admin action checks
// the host too (app/admin/ingestion/actions.ts).
export function proxy(request: NextRequest): NextResponse {
  if (!isLocalHost(request.headers.get("host"))) {
    return new NextResponse("Forbidden", { status: 403 });
  }
  return NextResponse.next();
}

export const config = {
  matcher: "/admin/:path*",
};
