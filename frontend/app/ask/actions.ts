"use server";

import { fetchLookup, type LookupInput, type LookupResult } from "@/lib/api";

export async function submitLookup(input: LookupInput): Promise<LookupResult> {
  return fetchLookup(input);
}
