"use server";

import { revalidatePath } from "next/cache";
import { requireLocal } from "@/lib/admin/require-local";
import { sendReviewPlace } from "@/lib/api/admin";
import type { DropOffPlace, PlaceVerdict, ReviewResult } from "@/lib/api";

export async function reviewPlace(
  place: Pick<DropOffPlace, "name" | "mark">,
  verdict: PlaceVerdict,
  note: string,
): Promise<ReviewResult> {
  await requireLocal();
  const result = await sendReviewPlace(place, verdict, note);
  if (result.ok) {
    revalidatePath("/admin/drop-off");
  }
  return result;
}
