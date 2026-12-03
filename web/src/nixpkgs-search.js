// Live NixOS package search against the official search.nixos.org Elasticsearch backend.

const SEARCH_ENDPOINT =
  "https://search.nixos.org/backend/latest-*-nixos-unstable/_search";
// Official public read-only search.nixos.org frontend credentials.
const SEARCH_AUTH = "Basic YVdWU0FMWHBadjpYOGdQSG56TDUyd0ZFZWt1eHNmUTljU2g=";

const ATTR_SEGMENT_RE = /^[A-Za-z_][A-Za-z0-9_'-]*$/;

export function isValidAttrPath(attr) {
  const parts = String(attr || "").split(".");
  return parts.length > 0 && parts.every((part) => ATTR_SEGMENT_RE.test(part));
}

/**
 * Search NixOS packages filtered for the target architecture (`x86_64-linux` or `aarch64-linux`).
 */
export async function searchNixpkgs(
  query,
  { arch = "x86_64-linux", size = 12, signal, fetchImpl = globalThis.fetch } = {}
) {
  const q = String(query || "").trim();
  if (!q) return [];

  const body = {
    size,
    _source: [
      "package_attr_name",
      "package_pversion",
      "package_description",
      "package_attr_set",
    ],
    query: {
      bool: {
        must: [
          { term: { type: "package" } },
          { term: { package_platforms: arch } },
          {
            bool: {
              should: [
                { term: { package_attr_name: { value: q, boost: 25 } } },
                { prefix: { package_attr_name: { value: q, boost: 12 } } },
                {
                  multi_match: {
                    query: q,
                    fields: [
                      "package_attr_name^9",
                      "package_pname^6",
                      "package_description^2",
                    ],
                  },
                },
              ],
              minimum_should_match: 1,
            },
          },
        ],
      },
    },
  };

  const res = await fetchImpl(SEARCH_ENDPOINT, {
    method: "POST",
    signal,
    headers: {
      Authorization: SEARCH_AUTH,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    throw new Error(`NixOS search returned HTTP ${res.status}`);
  }

  const data = await res.json();
  const hits = data?.hits?.hits || [];
  const seen = new Set();
  const results = [];

  for (const hit of hits) {
    const src = hit?._source;
    const attr = src?.package_attr_name;
    if (!attr || seen.has(attr) || !isValidAttrPath(attr)) continue;
    seen.add(attr);
    results.push({
      attr,
      version: src.package_pversion || "",
      description: src.package_description || "",
    });
  }

  return results;
}
