import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  { path: "imports", lazy: { Component: async () => (await import("./ImportsPage")).ImportsPage } },
];

export const navItems: NavItem[] = [
  { to: "imports", label: "imports:nav", permission: "import_statements", order: 20 },
];
