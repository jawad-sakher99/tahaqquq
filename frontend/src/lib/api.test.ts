import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, onSessionEnd } from "./api";

type Call = [path: string, init: RequestInit & { headers: Record<string, string> }];

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const refused = (status: number, code: string) =>
  json(status, { error: { code, message: code, details: null, request_id: "req-1" } });
const expired = () => refused(401, "unauthenticated");

const setCsrf = (value: string) => {
  document.cookie = `tq_csrf=${value}`;
};

/** Answers by path, and changes the CSRF cookie on a refresh like the server does. */
function server(answer: (path: string, init: Call[1]) => Response | Promise<Response>) {
  const fetch = vi.fn((path: string, init: Call[1]) => Promise.resolve(answer(path, init)));
  vi.stubGlobal("fetch", fetch);
  return { calls: () => fetch.mock.calls, paths: () => fetch.mock.calls.map(([path]) => path) };
}

const ended = vi.fn();
let stop: () => void;

beforeEach(() => {
  setCsrf("old%3Dtoken");
  ended.mockReset();
  stop = onSessionEnd(ended);
});

afterEach(() => {
  stop();
  document.cookie = "tq_csrf=; max-age=0";
});

describe("CSRF", () => {
  it("sends the decoded cookie with every change and never with a read", async () => {
    const { calls } = server(() => json(200, {}));
    await api("/x");
    for (const method of ["POST", "PUT", "PATCH", "DELETE"] as const) await api("/x", { method });
    const tokens = calls().map(([, init]) => init.headers["X-CSRF-Token"]);
    expect(tokens).toEqual([undefined, "old=token", "old=token", "old=token", "old=token"]);
    expect(calls().every(([, init]) => init.credentials === "same-origin")).toBe(true);
  });

  it("does not take a cookie whose name only ends the same way", async () => {
    document.cookie = "tq_csrf=; max-age=0";
    document.cookie = "other_tq_csrf=wrong";
    const { calls } = server(() => json(200, {}));
    await api("/x", { method: "POST" });
    expect(calls()[0]?.[1].headers).not.toHaveProperty("X-CSRF-Token");
  });
});

describe("bodies and answers", () => {
  it("sends JSON, but leaves the type of a file upload to the browser", async () => {
    const { calls } = server(() => json(200, { ok: true }));
    await api("/x", { method: "POST", body: { amount: "15.000" } });
    await api("/x", { method: "POST", body: new FormData() });
    expect(calls()[0]?.[1].body).toBe('{"amount":"15.000"}');
    expect(calls()[0]?.[1].headers["Content-Type"]).toBe("application/json");
    expect(calls()[1]?.[1].headers).not.toHaveProperty("Content-Type");
  });

  it("returns nothing for 204", async () => {
    server(() => new Response(null, { status: 204 }));
    await expect(api("/x", { method: "POST" })).resolves.toBeUndefined();
  });

  it("explains an answer that is not JSON, such as a proxy's error page", async () => {
    server(() => new Response("<html>Bad gateway</html>", { status: 502 }));
    await expect(api("/x")).rejects.toMatchObject({ status: 502, code: "unknown" });
  });

  it("calls a lost connection a network error, but lets a cancelled request stay cancelled", async () => {
    server(() => Promise.reject(new TypeError("Failed to fetch")));
    await expect(api("/x")).rejects.toMatchObject({ status: 0, code: "network" });
    server(() => Promise.reject(new DOMException("stopped", "AbortError")));
    await expect(api("/x")).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("an expired session", () => {
  /** Signed out until /auth/refresh is asked, then signed in with a new CSRF token. */
  function expiring() {
    let fresh = false;
    return server((path, init) => {
      if (path === "/api/auth/refresh") {
        fresh = true;
        setCsrf("new");
        return new Response(null, { status: 204 });
      }
      if (!fresh) return expired();
      if (init.method !== "GET" && init.headers["X-CSRF-Token"] !== "new") return refused(403, "csrf_failed");
      return json(200, { path });
    });
  }

  it("is renewed once, and the change is sent again with the new token", async () => {
    const { paths, calls } = expiring();
    await expect(api("/x", { method: "POST", body: { a: 1 } })).resolves.toEqual({ path: "/api/x" });
    expect(paths()).toEqual(["/api/x", "/api/auth/refresh", "/api/x"]);
    expect(calls()[1]?.[1].headers["X-CSRF-Token"]).toBe("old=token");
    expect(calls()[2]?.[1].body).toBe('{"a":1}');
    expect(ended).not.toHaveBeenCalled();
  });

  it("is renewed once for many requests at the same time", async () => {
    const { paths } = expiring();
    await Promise.all(Array.from({ length: 8 }, (_, index) => api(`/${index}`)));
    expect(paths().filter((path) => path === "/api/auth/refresh")).toHaveLength(1);
  });

  it("waits for the lock that other tabs share", async () => {
    const request = vi.fn((_name: string, run: () => Promise<void>) => run());
    vi.stubGlobal("navigator", { locks: { request } });
    expiring();
    await api("/x");
    expect(request).toHaveBeenCalledExactlyOnceWith("tq-refresh", expect.any(Function));
  });

  it("does not ask to renew when another tab signed out meanwhile", async () => {
    vi.stubGlobal("navigator", {
      locks: {
        request: (_name: string, run: () => Promise<void>) => {
          document.cookie = "tq_csrf=; max-age=0";
          return run();
        },
      },
    });
    const { paths } = server(expired);
    await expect(api("/x")).rejects.toMatchObject({ code: "unauthenticated" });
    expect(paths()).toEqual(["/api/x"]);
    expect(ended).toHaveBeenCalledOnce();
  });

  it("ends when it cannot be renewed, without asking again and again", async () => {
    const { paths } = server(expired);
    await expect(api("/x")).rejects.toMatchObject({ status: 401 });
    expect(paths()).toEqual(["/api/x", "/api/auth/refresh"]);
    expect(ended).toHaveBeenCalledOnce();
  });

  it("ends when even the renewed session is refused", async () => {
    const { paths } = server((path) =>
      path === "/api/auth/refresh" ? new Response(null, { status: 204 }) : expired(),
    );
    await expect(api("/x")).rejects.toMatchObject({ status: 401 });
    expect(paths()).toHaveLength(3);
    expect(ended).toHaveBeenCalledOnce();
  });

  it("does not sign anyone out because the server had a fault, and can renew later", async () => {
    server((path) => (path === "/api/auth/refresh" ? refused(503, "unavailable") : expired()));
    await expect(api("/x")).rejects.toMatchObject({ status: 503 });
    expect(ended).not.toHaveBeenCalled();
    expiring();
    await expect(api("/x")).resolves.toEqual({ path: "/api/x" });
  });

  it("is not confused with a wrong password", async () => {
    const { paths } = server(() => refused(401, "invalid_credentials"));
    await expect(api("/auth/sign-in", { method: "POST" })).rejects.toBeInstanceOf(ApiError);
    expect(paths()).toEqual(["/api/auth/sign-in"]);
    expect(ended).not.toHaveBeenCalled();
  });
});
