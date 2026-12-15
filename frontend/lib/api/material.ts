/**
 * Material page ACL -- types, translators, and fetch helper for the
 * material detail page.
 *
 * Components import from lib/api/index.ts; this module is internal
 * to the ACL layer.
 */

import "server-only";
import type { components } from "./types";
import { apiClient } from "./client";
import { type Citation, translateCitation } from "./citation";
import { type Jurisdiction, translateJurisdiction } from "./jurisdiction";
import { type LayerName, type LayerStatement, translateLayer } from "./lookup";

type WireMaterialDetail = components["schemas"]["MaterialDetailWire"];
type WireRule = components["schemas"]["RuleWire"];
type WireMaterialPage = components["schemas"]["MaterialPageWire"];

// -- Presentation-context types -----------------------------------------------

export interface MaterialDetail {
  id: string;
  slug: string;
  canonicalName: string;
}

export interface Rule {
  disposition: string;
  acceptedStatus: string;
  preparationSteps: string[];
  exceptions: string[];
  warnings: string[];
}

export interface MaterialPage {
  jurisdiction: Jurisdiction;
  material: MaterialDetail;
  rule: Rule;
  citations: Citation[];
  /** The layered answer's status, as on the material's row. */
  status: WireMaterialPage["status"];
  decidingLayer: LayerName | null;
  /** Empty when the layered answer is refused or split by qualifier. */
  layers: LayerStatement[];
}

// -- Translation functions ----------------------------------------------------

function translateMaterialDetail(w: WireMaterialDetail): MaterialDetail {
  return {
    id: w.id,
    slug: w.slug,
    canonicalName: w.canonical_name,
  };
}

function translateRule(w: WireRule): Rule {
  return {
    disposition: w.disposition,
    acceptedStatus: w.accepted_status,
    preparationSteps: w.preparation_steps,
    exceptions: w.exceptions,
    warnings: w.warnings,
  };
}

export function translateMaterialPage(w: WireMaterialPage): MaterialPage {
  return {
    jurisdiction: translateJurisdiction(w.jurisdiction),
    material: translateMaterialDetail(w.material),
    rule: translateRule(w.rule),
    citations: w.citations.map(translateCitation),
    status: w.status,
    decidingLayer: w.deciding_layer,
    layers: w.layers.map(translateLayer),
  };
}

// -- Fetch helper -------------------------------------------------------------

export async function fetchMaterialPage(
  jSlug: string,
  mSlug: string,
): Promise<MaterialPage | null> {
  const { data, error, response } = await apiClient.GET(
    "/pages/jurisdiction/{j_slug}/material/{m_slug}",
    { params: { path: { j_slug: jSlug, m_slug: mSlug } } },
  );

  if (response.status === 404) {
    return null;
  }

  if (!response.ok || error || !data) {
    throw new Error(
      `fetchMaterialPage(${jSlug}, ${mSlug}): HTTP ${response.status}`,
    );
  }

  return translateMaterialPage(data);
}
