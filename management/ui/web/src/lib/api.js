const TOKEN_KEY = "nixberry_ui_token";

function captureTokenFromUrl() {
  if (typeof window === "undefined") return "";
  const params = new URLSearchParams(window.location.search);
  const fromUrl = params.get("token");
  if (fromUrl) {
    sessionStorage.setItem(TOKEN_KEY, fromUrl);
    params.delete("token");
    const qs = params.toString();
    const clean = window.location.pathname + (qs ? `?${qs}` : "") + window.location.hash;
    window.history.replaceState(null, "", clean);
    return fromUrl;
  }
  return sessionStorage.getItem(TOKEN_KEY) || "";
}

export function getToken() {
  return captureTokenFromUrl();
}

export async function apiJson(path, { method = "GET", lang = "cs" } = {}) {
  const token = getToken();
  const sep = path.includes("?") ? "&" : "?";
  const headers = { "X-NixBerry-Lang": lang };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(`${path}${sep}lang=${encodeURIComponent(lang)}`, {
    method,
    headers
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

export function streamJob(jobId, { onStderr, onDone, onError }) {
  const token = getToken();
  const url = `/api/jobs/${encodeURIComponent(jobId)}/events?token=${encodeURIComponent(token)}`;
  const source = new EventSource(url);
  source.addEventListener("stderr", (event) => {
    try {
      const payload = JSON.parse(event.data);
      onStderr?.(payload.line ?? "");
    } catch {
      onStderr?.(event.data);
    }
  });
  source.addEventListener("done", (event) => {
    source.close();
    try {
      onDone?.(JSON.parse(event.data));
    } catch (err) {
      onError?.(err);
    }
  });
  source.onerror = () => {
    if (source.readyState === EventSource.CLOSED) return;
    source.close();
    onError?.(new Error("SSE stream interrupted"));
  };
  return () => source.close();
}
