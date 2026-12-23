import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { ReportsPage } from "./ReportsPage";

export const appRoutes: RouteObject[] = [{ path: "reports", element: <ReportsPage /> }];

export const navItems: NavItem[] = [{ to: "reports", label: "reports:nav", permission: "view", order: 40 }];
