import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useMutation } from "./useMutation";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function setUp(send: (input: string) => Promise<unknown>, thing?: (input: string) => unknown) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(() => useMutation({ mutationFn: send }, thing), { wrapper }).result;
}

const slow = (ms: number) => vi.fn(() => new Promise((done) => setTimeout(done, ms)));

it("sends once for two presses before the page redraws", async () => {
  const send = slow(100);
  const save = setUp(send);
  act(() => {
    expect(save.current.mutate("a")).toBe(true);
    expect(save.current.mutate("a")).toBe(false);
  });
  await wait(1);
  expect(send).toHaveBeenCalledTimes(1);
});

it("ignores a press for 350 ms after a success, when the opposite button may be in the same place", async () => {
  const send = slow(20);
  const save = setUp(send);
  act(() => void save.current.mutate("open"));
  await wait(20 + 349);
  act(() => void save.current.mutate("close"));
  expect(send).toHaveBeenCalledTimes(1);
  await wait(1);
  act(() => void save.current.mutate("close"));
  await wait(1);
  expect(send).toHaveBeenCalledTimes(2);
});

it("lets the user try again at once after a failure", async () => {
  const send = vi.fn(() => Promise.reject(new Error("no connection")));
  const save = setUp(send);
  act(() => void save.current.mutate("a"));
  await wait(1);
  act(() => void save.current.mutate("a"));
  await wait(1);
  expect(send).toHaveBeenCalledTimes(2);
});

it("guards each thing by itself when told what the change is about", async () => {
  const send = slow(100);
  const save = setUp(send, (input) => input);
  act(() => {
    save.current.mutate("a");
    save.current.mutate("b");
    save.current.mutate("a");
  });
  await wait(1);
  expect(send.mock.calls.map(([input]: unknown[]) => input)).toEqual(["a", "b"]);
});
