interface ErrorBody {
  code: string;
  message: string;
  details: unknown;
  request_id: string | null;
}

/** `code` is stable and is translated through the `errors.*` messages. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;

  constructor(status: number, body: ErrorBody) {
    super(body.message);
    this.status = status;
    this.code = body.code;
    this.details = body.details;
    this.requestId = body.request_id;
  }
}

async function readError(response: Response): Promise<ApiError> {
  const body = (await response.json().catch(() => null)) as { error?: ErrorBody } | null;
  return new ApiError(
    response.status,
    body?.error ?? { code: "unknown", message: response.statusText, details: null, request_id: null },
  );
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON, unless it is FormData. */
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

function csrfToken(): string | undefined {
  return /(?:^|; )tq_csrf=([^;]+)/.exec(document.cookie)?.[1];
}

/** The CSRF cookie lives as long as the session and is the only one that scripts can see. */
export function mayHaveSession(): boolean {
  return csrfToken() !== undefined;
}

/** The server checks that this header matches the cookie. Another site cannot read the cookie. */
function csrfHeader(): Record<string, string> {
  const token = csrfToken();
  return token ? { "X-CSRF-Token": decodeURIComponent(token) } : {};
}

async function send(path: string, options: RequestOptions): Promise<Response> {
  const { method = "GET", body, headers, signal } = options;
  const isForm = body instanceof FormData;
  const init: RequestInit = {
    method,
    credentials: "same-origin",
    headers: {
      ...(body !== undefined && !isForm ? { "Content-Type": "application/json" } : {}),
      ...(method !== "GET" ? csrfHeader() : {}),
      ...headers,
    },
  };
  if (body !== undefined) init.body = isForm ? body : JSON.stringify(body);
  if (signal) init.signal = signal;

  try {
    return await fetch(`/api${path}`, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, { code: "network", message: "Network error", details: null, request_id: null });
  }
}

function isSignedOut(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401 && error.code === "unauthenticated";
}

const sessionEndListeners = new Set<() => void>();

/** Calls back when the server no longer accepts the session. Returns the function that stops it. */
export function onSessionEnd(listener: () => void): () => void {
  sessionEndListeners.add(listener);
  return () => sessionEndListeners.delete(listener);
}

let refreshing: Promise<void> | null = null;

/** One refresh at a time: in this tab through the shared promise, across tabs through the lock. */
function refreshSession(): Promise<void> {
  const refresh = async () => {
    // Another tab may have signed out while this one waited.
    if (!mayHaveSession()) {
      throw new ApiError(401, {
        code: "unauthenticated",
        message: "Signed out",
        details: null,
        request_id: null,
      });
    }
    const response = await send("/auth/refresh", { method: "POST" });
    if (!response.ok) throw await readError(response);
  };
  // Browsers only offer locks on HTTPS and localhost. Without them the server tolerates a double refresh.
  refreshing ??= ("locks" in navigator ? navigator.locks.request("tq-refresh", refresh) : refresh()).finally(
    () => {
      refreshing = null;
    },
  );
  return refreshing;
}

/** Calls the API. `path` starts after /api, for example `/collections`. Renews an expired session once. */
export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  try {
    return await request<T>(path, options);
  } catch (error) {
    if (!isSignedOut(error)) throw error;
  }
  try {
    await refreshSession();
    return await request<T>(path, options);
  } catch (error) {
    if (isSignedOut(error)) sessionEndListeners.forEach((listener) => listener());
    throw error;
  }
}

async function request<T>(path: string, options: RequestOptions): Promise<T> {
  const response = await send(path, options);
  if (!response.ok) throw await readError(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}
