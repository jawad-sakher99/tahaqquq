import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  { path: "reports", lazy: { Component: async () => (await import("./ReportsPage")).ReportsPage } },
];

export const navItems: NavItem[] = [{ to: "reports", label: "reports:nav", permission: "view", order: 40 }];
