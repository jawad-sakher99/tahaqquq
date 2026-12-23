import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { DashboardPage } from "./DashboardPage";

export const appRoutes: RouteObject[] = [{ path: "dashboard", element: <DashboardPage /> }];

export const navItems: NavItem[] = [
  { to: "dashboard", label: "dashboard:nav", permission: "view", order: 0 },
];
