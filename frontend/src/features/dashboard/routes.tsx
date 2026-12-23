import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  { path: "dashboard", lazy: { Component: async () => (await import("./DashboardPage")).DashboardPage } },
];

export const navItems: NavItem[] = [
  { to: "dashboard", label: "dashboard:nav", permission: "view", order: 0 },
];
