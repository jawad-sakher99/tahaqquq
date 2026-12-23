import type { RouteObject } from "react-router";
import type { Permission } from "./permissions";

/** An entry in the signed-in navigation. A feature exports `navItems` from its routes.tsx. */
export interface NavItem {
  /** Below /app/:organisationId/ */
  to: string;
  /** With its namespace, for example "collections:nav" */
  label: string;
  permission: Permission;
  order: number;
}

export interface FeatureRoutes {
  /** Open to everyone, below / */
  publicRoutes?: RouteObject[];
  /** For members, below /app/:organisationId */
  appRoutes?: RouteObject[];
  navItems?: NavItem[];
}

export const features = Object.values(
  import.meta.glob<FeatureRoutes>("../features/*/routes.tsx", { eager: true }),
);
