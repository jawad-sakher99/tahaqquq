import type { RouteObject } from "react-router";

export const publicRoutes: RouteObject[] = [
  { index: true, lazy: { Component: async () => (await import("./HomePage")).HomePage } },
];
