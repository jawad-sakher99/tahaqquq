import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  { path: "review", lazy: { Component: async () => (await import("./ReviewPage")).ReviewPage } },
];

export const navItems: NavItem[] = [{ to: "review", label: "review:nav", permission: "review", order: 30 }];
