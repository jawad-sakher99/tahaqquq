import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  { path: "audit", lazy: { Component: async () => (await import("./AuditPage")).AuditPage } },
];

export const navItems: NavItem[] = [{ to: "audit", label: "audit:nav", permission: "view_audit", order: 80 }];
