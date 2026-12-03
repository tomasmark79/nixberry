// Client-side GitHub REST API pusher (runs directly in the browser against api.github.com).

export const GITHUB_TOKEN_URL =
  "https://github.com/settings/tokens/new?description=NixBerry%20Studio%20%28temporary%29&scopes=repo,workflow";

export function toBase64Utf8(text) {
  const bytes = new TextEncoder().encode(String(text));
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

/**
 * Order files so `.github/workflows/*` is always committed last,
 * ensuring the workflow triggers once with `flake.nix` already present.
 */
export function orderedFilePaths(files) {
  const paths = Object.keys(files);
  const workflows = paths.filter((p) => p.startsWith(".github/workflows/"));
  const others = paths.filter((p) => !p.startsWith(".github/workflows/"));
  return [...others, ...workflows];
}

async function ghRaw(fetchImpl, url, token, options = {}) {
  const res = await fetchImpl(url, {
    ...options,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  return { res, data };
}

async function ghJson(fetchImpl, url, token, options = {}) {
  const { res, data } = await ghRaw(fetchImpl, url, token, options);
  if (!res.ok) {
    const detail =
      (data && (data.errors?.[0]?.message || data.message)) ||
      `HTTP ${res.status}`;
    throw new Error(`GitHub API error (${res.status}): ${detail}`);
  }
  return data;
}

/**
 * Create a new repository (or update an existing one) on the authenticated user's
 * GitHub account and upload all generated recipe files to `main`.
 */
export async function pushRecipeToGitHub({
  token,
  repoName,
  description = "NixBerry declarative NixOS recipe",
  isPrivate = true,
  files,
  onProgress = () => {},
  fetchImpl = globalThis.fetch,
}) {
  const cleanToken = String(token || "").trim();
  const cleanName = String(repoName || "").trim();
  if (!cleanToken) throw new Error("Please paste a GitHub Personal Access Token.");
  if (!/^[A-Za-z0-9._-]+$/.test(cleanName)) {
    throw new Error("Repository name may contain only letters, digits, dots, hyphens, and underscores.");
  }

  onProgress("Verifying GitHub token…");
  const user = await ghJson(fetchImpl, "https://api.github.com/user", cleanToken);
  const owner = user.login;

  const repoUrl = `https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(cleanName)}`;
  const existing = await ghRaw(fetchImpl, repoUrl, cleanToken);
  let repo;
  let updated = false;

  if (existing.res.ok) {
    repo = existing.data;
    updated = true;
    onProgress(`Updating existing repository ${owner}/${cleanName}…`);
  } else if (existing.res.status === 404) {
    onProgress(`Creating ${isPrivate ? "private" : "public"} repository ${owner}/${cleanName}…`);
    repo = await ghJson(fetchImpl, "https://api.github.com/user/repos", cleanToken, {
      method: "POST",
      body: JSON.stringify({
        name: cleanName,
        description,
        private: Boolean(isPrivate),
        auto_init: false,
      }),
    });
  } else {
    const detail = existing.data?.message || `HTTP ${existing.res.status}`;
    throw new Error(`GitHub API error (${existing.res.status}): ${detail}`);
  }

  const branch = repo.default_branch || "main";
  const ordered = orderedFilePaths(files);
  for (const filePath of ordered) {
    onProgress(`${updated ? "Updating" : "Uploading"} ${filePath}…`);
    const encodedPath = filePath.split("/").map(encodeURIComponent).join("/");
    const contentUrl = `${repoUrl}/contents/${encodedPath}`;
    let sha;
    if (updated) {
      const current = await ghRaw(
        fetchImpl,
        `${contentUrl}?ref=${encodeURIComponent(branch)}`,
        cleanToken
      );
      if (current.res.ok && current.data?.sha) {
        sha = current.data.sha;
      }
    }
    await ghJson(fetchImpl, contentUrl, cleanToken, {
      method: "PUT",
      body: JSON.stringify({
        message: `${sha ? "Update" : "Add"} ${filePath}`,
        content: toBase64Utf8(files[filePath]),
        branch,
        ...(sha ? { sha } : {}),
      }),
    });
  }

  const htmlUrl = repo.html_url || `https://github.com/${owner}/${cleanName}`;
  return {
    owner,
    repoName: cleanName,
    fullName: `${owner}/${cleanName}`,
    htmlUrl,
    actionsUrl: `${htmlUrl}/actions`,
    updated,
  };
}
