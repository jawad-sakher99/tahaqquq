import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api, ApiError } from "./api";

const MAX_DELAY = 30_000;

/** Refreshes the organisation's visible data when the server says that something changed. */
export function useLiveUpdates(organisationId: string) {
  const queryClient = useQueryClient();

  useEffect(() => {
    let socket: WebSocket | undefined;
    let timer: number | undefined;
    let failures = 0;
    let stopped = false;

    const refresh = () => queryClient.invalidateQueries({ queryKey: ["organisations", organisationId] });

    const retry = (closeCode: number) => {
      const delay = Math.min(MAX_DELAY, 1000 * 2 ** failures) * (0.5 + Math.random() / 2);
      failures += 1;
      timer = window.setTimeout(() => {
        // 4401: the short access token ran out. Any API call renews it first.
        const ready = closeCode === 4401 ? api("/auth/me") : Promise.resolve();
        ready.then(
          () => {
            if (!stopped) connect();
          },
          (error: unknown) => {
            const signedOut = error instanceof ApiError && error.status === 401;
            if (!stopped && !signedOut) retry(closeCode);
          },
        );
      }, delay);
    };

    const connect = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}/api/organisations/${organisationId}/live`);
      socket.onopen = () => {
        // Something may have changed while we were away.
        if (failures > 0) void refresh();
        failures = 0;
      };
      socket.onmessage = () => void refresh();
      socket.onclose = (event) => {
        if (!stopped && event.code !== 4403 && event.code !== 4404) retry(event.code);
      };
    };

    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [organisationId, queryClient]);
}
