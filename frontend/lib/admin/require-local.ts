import "server-only";
import { headers } from "next/headers";
import { isLocalHost } from "./local-host";

/** Every admin Server Action starts here: it can be called without its page. */
export async function requireLocal(): Promise<void> {
  if (!isLocalHost((await headers()).get("host"))) {
    throw new Error("admin actions are served to this machine only");
  }
}
