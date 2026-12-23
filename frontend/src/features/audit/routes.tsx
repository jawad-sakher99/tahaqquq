import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { AuditPage } from "./AuditPage";

export const appRoutes: RouteObject[] = [{ path: "audit", element: <AuditPage /> }];

export const navItems: NavItem[] = [{ to: "audit", label: "audit:nav", permission: "view_audit", order: 80 }];
