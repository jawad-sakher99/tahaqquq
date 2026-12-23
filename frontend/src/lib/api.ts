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

/** The server checks that this header matches the cookie. Another site cannot read the cookie. */
function csrfHeader(): Record<string, string> {
  const token = /(?:^|; )tq_csrf=([^;]+)/.exec(document.cookie)?.[1];
  return token ? { "X-CSRF-Token": decodeURIComponent(token) } : {};
}

/** Calls the API. `path` starts after /api, for example `/collections`. */
export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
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

  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, { code: "network", message: "Network error", details: null, request_id: null });
  }
  if (!response.ok) throw await readError(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}
