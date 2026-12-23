import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";

export const appRoutes: RouteObject[] = [
  {
    path: "collections",
    lazy: { Component: async () => (await import("./CollectionsPage")).CollectionsPage },
  },
  {
    path: "collections/new",
    lazy: { Component: async () => (await import("./CollectionForm")).NewCollectionPage },
  },
  {
    path: "collections/:collectionId",
    lazy: { Component: async () => (await import("./CollectionPage")).CollectionPage },
  },
  {
    path: "collections/:collectionId/edit",
    lazy: { Component: async () => (await import("./CollectionForm")).EditCollectionPage },
  },
];

export const navItems: NavItem[] = [
  { to: "collections", label: "collections:nav", permission: "view", order: 10 },
];
