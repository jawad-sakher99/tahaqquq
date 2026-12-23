import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { InvitationPage } from "./InvitationPage";
import { SettingsPage } from "./SettingsPage";

export const publicRoutes: RouteObject[] = [{ path: "invitation", element: <InvitationPage /> }];

export const appRoutes: RouteObject[] = [{ path: "settings", element: <SettingsPage /> }];

// Last. Features with their own settings page, such as the audit log, add their own entry before it.
export const navItems: NavItem[] = [
  { to: "settings", label: "organisations:nav", permission: "view", order: 900 },
];
