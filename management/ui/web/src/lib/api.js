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

export async function apiJson(path, { method = "GET", lang = "cs", body } = {}) {
  const token = getToken();
  const sep = path.includes("?") ? "&" : "?";
  const headers = { "X-NixBerry-Lang": lang };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const init = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const resp = await fetch(`${path}${sep}lang=${encodeURIComponent(lang)}`, init);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

export function streamJob(jobId, { onStderr, onDone, onError }) {
  const controller = new AbortController();
  const token = getToken();
  const headers = { Accept: "text/event-stream" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  (async () => {
    try {
      const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/events`, {
        headers,
        signal: controller.signal
      });
      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let eventType = "message";
      let dataLines = [];

      const dispatch = () => {
        if (!dataLines.length) return;
        const raw = dataLines.join("\n");
        dataLines = [];
        const type = eventType;
        eventType = "message";
        if (type === "stderr") {
          try {
            const payload = JSON.parse(raw);
            onStderr?.(payload.line ?? "");
          } catch {
            onStderr?.(raw);
          }
        } else if (type === "done") {
          try {
            onDone?.(JSON.parse(raw));
          } catch (err) {
            onError?.(err);
          }
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (line === "") {
            dispatch();
          } else if (line.startsWith(":")) {
            continue;
          } else if (line.startsWith("event:")) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trimStart());
          }
        }
      }
      dispatch();
    } catch (err) {
      if (err?.name !== "AbortError") {
        onError?.(err);
      }
    }
  })();

  return () => controller.abort();
}

function decodeBase64ToBytes(b64) {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export function streamTerminal(sessionId, { onData, onExit, onError }) {
  const controller = new AbortController();
  const token = getToken();
  const headers = { Accept: "text/event-stream" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  (async () => {
    try {
      const resp = await fetch(`/api/terminals/${encodeURIComponent(sessionId)}/events`, {
        headers,
        signal: controller.signal
      });
      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let eventType = "message";
      let dataLines = [];

      const dispatch = () => {
        if (!dataLines.length) return;
        const raw = dataLines.join("\n");
        dataLines = [];
        const type = eventType;
        eventType = "message";
        if (type === "data") {
          try {
            const payload = JSON.parse(raw);
            if (payload.b64) {
              onData?.(decodeBase64ToBytes(payload.b64));
            }
          } catch (err) {
            onError?.(err);
          }
        } else if (type === "exit") {
          try {
            onExit?.(JSON.parse(raw));
          } catch (err) {
            onError?.(err);
          }
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (line === "") {
            dispatch();
          } else if (line.startsWith(":")) {
            continue;
          } else if (line.startsWith("event:")) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trimStart());
          }
        }
      }
      dispatch();
    } catch (err) {
      if (err?.name !== "AbortError") {
        onError?.(err);
      }
    }
  })();

  return () => controller.abort();
}

export function sendTerminalInput(sessionId, data) {
  return apiJson(`/api/terminals/${encodeURIComponent(sessionId)}/input`, {
    method: "POST",
    body: { data }
  });
}

export function resizeTerminal(sessionId, cols, rows) {
  return apiJson(`/api/terminals/${encodeURIComponent(sessionId)}/resize`, {
    method: "POST",
    body: { cols, rows }
  });
}

export function closeTerminal(sessionId) {
  return apiJson(`/api/terminals/${encodeURIComponent(sessionId)}`, {
    method: "DELETE"
  });
}
