import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { ReviewPage } from "./ReviewPage";

export const appRoutes: RouteObject[] = [{ path: "review", element: <ReviewPage /> }];

export const navItems: NavItem[] = [{ to: "review", label: "review:nav", permission: "review", order: 30 }];
