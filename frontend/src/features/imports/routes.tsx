import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { ImportsPage } from "./ImportsPage";

export const appRoutes: RouteObject[] = [{ path: "imports", element: <ImportsPage /> }];

export const navItems: NavItem[] = [
  { to: "imports", label: "imports:nav", permission: "import_statements", order: 30 },
];
