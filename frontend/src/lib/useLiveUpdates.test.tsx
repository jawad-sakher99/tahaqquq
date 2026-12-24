import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useLiveUpdates } from "./useLiveUpdates";

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  close = vi.fn();
  readonly url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
}

const sockets = () => FakeSocket.all.length;
const latest = () => {
  const socket = FakeSocket.all.at(-1);
  if (!socket) throw new Error("no socket");
  return socket;
};
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const fetch = vi.fn();
const client = new QueryClient();
const invalidate = vi.fn();

function start(id = "org-1") {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(({ organisation }) => useLiveUpdates(organisation), {
    wrapper,
    initialProps: { organisation: id },
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  fetch.mockReset().mockImplementation(() => Promise.resolve(new Response("{}", { status: 200 })));
  vi.stubGlobal("fetch", fetch);
  vi.spyOn(Math, "random").mockReturnValue(1); // The longest wait.
  invalidate.mockReset().mockResolvedValue(undefined);
  vi.spyOn(client, "invalidateQueries").mockImplementation(invalidate);
});

afterEach(() => vi.useRealTimers());

it("refreshes only this organisation when something changed", () => {
  start();
  expect(latest().url).toBe("ws://localhost:3000/api/organisations/org-1/live");
  latest().onopen?.();
  expect(invalidate).not.toHaveBeenCalled();
  latest().onmessage?.();
  expect(invalidate).toHaveBeenCalledExactlyOnceWith({ queryKey: ["organisations", "org-1"] });
});

it("connects again after a loss, and then refreshes what was missed", async () => {
  start();
  latest().onopen?.();
  latest().onclose?.({ code: 1006 });
  await wait(999);
  expect(sockets()).toBe(1);
  await wait(1);
  expect(sockets()).toBe(2);
  latest().onopen?.();
  expect(invalidate).toHaveBeenCalledOnce();
});

it("waits longer after each failure, at most 30 seconds, and starts over after a success", async () => {
  start();
  for (const seconds of [1, 2, 4, 8, 16, 30, 30]) {
    const before = sockets();
    latest().onclose?.({ code: 1006 });
    await wait(seconds * 1000 - 1);
    expect(sockets()).toBe(before);
    await wait(1);
    expect(sockets()).toBe(before + 1);
  }
  latest().onopen?.();
  latest().onclose?.({ code: 1006 });
  const before = sockets();
  await wait(1000);
  expect(sockets()).toBe(before + 1);
});

it("renews the session before it connects again after 4401", async () => {
  start();
  latest().onclose?.({ code: 4401 });
  expect(fetch).not.toHaveBeenCalled();
  await wait(1000);
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/auth/me", expect.anything());
  expect(sockets()).toBe(2);
});

it("stops when the session cannot be renewed, but keeps trying through a server fault", async () => {
  const answer = (status: number, code: string) => () =>
    Promise.resolve(
      new Response(JSON.stringify({ error: { code, message: "", details: null } }), { status }),
    );
  start();
  fetch.mockImplementation(answer(503, "unavailable"));
  latest().onclose?.({ code: 4401 });
  await wait(1000);
  expect(sockets()).toBe(1);
  fetch.mockImplementation(answer(401, "unauthenticated"));
  await wait(2000);
  await wait(120_000);
  expect(sockets()).toBe(1);
});

it.each([4403, 4404])("does not come back after %i, when the member was removed", async (code) => {
  start();
  latest().onclose?.({ code });
  await wait(120_000);
  expect(sockets()).toBe(1);
});

it("closes the old connection when the organisation changes or the page is left", async () => {
  const { rerender, unmount } = start();
  const first = latest();
  rerender({ organisation: "org-2" });
  expect(first.close).toHaveBeenCalled();
  expect(latest().url).toContain("org-2");
  first.onclose?.({ code: 1006 });
  latest().onclose?.({ code: 1006 });
  unmount();
  await wait(120_000);
  expect(sockets()).toBe(2);
});
