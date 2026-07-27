import { API_BASE_URL } from "./config.js";

const AUTH_TOKEN_KEY = "procureops-auth-token";

function buildErrorMessage(status, text) {
  return text || `Request failed with status ${status}`;
}

function buildHeaders(initHeaders = {}) {
  const headers = new Headers(initHeaders);
  const token = getAuthToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  return headers;
}

async function request(path, init = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: buildHeaders(init.headers || {}),
  });
  if (!response.ok) {
    if (response.status === 401) {
      clearAuthToken();
    }
    throw new Error(buildErrorMessage(response.status, await response.text()));
  }
  return response.json();
}

export function getAuthToken() {
  return sessionStorage.getItem(AUTH_TOKEN_KEY) || "";
}

export function storeAuthToken(token) {
  sessionStorage.setItem(AUTH_TOKEN_KEY, token);
}

export function clearAuthToken() {
  sessionStorage.removeItem(AUTH_TOKEN_KEY);
}

export function clearStoredTaskIds() {
  localStorage.removeItem("procureops-task-ids");
}

export function apiGet(path) {
  return request(path);
}

export function apiPost(path, init) {
  return request(path, init);
}

export function apiPatch(path, body) {
  return request(path, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

class AuthorizedEventStream {
  constructor(path) {
    this.listeners = new Map();
    this.onerror = null;
    this.controller = new AbortController();
    this.closed = false;
    this.connect(path);
  }

  addEventListener(eventName, handler) {
    const handlers = this.listeners.get(eventName) || [];
    handlers.push(handler);
    this.listeners.set(eventName, handlers);
  }

  dispatch(eventName, data) {
    const event = { data };
    for (const handler of this.listeners.get(eventName) || []) {
      handler(event);
    }
  }

  async connect(path) {
    try {
      const response = await fetch(`${API_BASE_URL}${path}`, {
        headers: buildHeaders({ Accept: "text/event-stream" }),
        signal: this.controller.signal,
      });
      if (!response.ok || !response.body) {
        throw new Error(buildErrorMessage(response.status, await response.text()));
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!this.closed) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          this.parseBlock(block);
          boundary = buffer.indexOf("\n\n");
        }
      }
    } catch (error) {
      if (!this.closed && error?.name !== "AbortError" && typeof this.onerror === "function") {
        this.onerror(error);
      }
    }
  }

  parseBlock(block) {
    if (!block || block.startsWith(":")) return;
    let eventName = "message";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length) {
      this.dispatch(eventName, dataLines.join("\n"));
    }
  }

  close() {
    this.closed = true;
    this.controller.abort();
  }
}

export function openEventStream(path) {
  return new AuthorizedEventStream(path);
}

export function loadStoredTaskIds() {
  return JSON.parse(localStorage.getItem("procureops-task-ids") || "[]");
}

export function rememberTaskId(taskId) {
  const merged = Array.from(new Set([...loadStoredTaskIds(), taskId])).slice(-20);
  localStorage.setItem("procureops-task-ids", JSON.stringify(merged));
  return merged;
}
