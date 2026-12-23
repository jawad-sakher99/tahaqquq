import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  {
    path: "integrations",
    lazy: { Component: async () => (await import("./IntegrationsPage")).IntegrationsPage },
  },
];

export const navItems: NavItem[] = [
  { to: "integrations", label: "integrations:nav", permission: "manage_integrations", order: 85 },
];
