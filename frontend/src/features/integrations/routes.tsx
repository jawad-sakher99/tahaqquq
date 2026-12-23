import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { IntegrationsPage } from "./IntegrationsPage";

export const appRoutes: RouteObject[] = [{ path: "integrations", element: <IntegrationsPage /> }];

export const navItems: NavItem[] = [
  { to: "integrations", label: "integrations:nav", permission: "manage_integrations", order: 80 },
];
