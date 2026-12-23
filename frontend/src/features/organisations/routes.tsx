import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const publicRoutes: RouteObject[] = [
  { path: "invitation", lazy: { Component: async () => (await import("./InvitationPage")).InvitationPage } },
];

export const appRoutes: RouteObject[] = [
  { path: "settings", lazy: { Component: async () => (await import("./SettingsPage")).SettingsPage } },
];

// Last. Features with their own settings page, such as the audit log, add their own entry before it.
export const navItems: NavItem[] = [
  { to: "settings", label: "organisations:nav", permission: "view", order: 900 },
];
