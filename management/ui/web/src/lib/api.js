export async function apiJson(path, { method = "GET", lang = "cs" } = {}) {
  const sep = path.includes("?") ? "&" : "?";
  const resp = await fetch(`${path}${sep}lang=${encodeURIComponent(lang)}`, {
    method,
    headers: { "X-NixBerry-Lang": lang },
    credentials: "same-origin"
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

export function streamJob(jobId, { onStderr, onDone, onError }) {
  const source = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`, {
    withCredentials: true
  });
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
