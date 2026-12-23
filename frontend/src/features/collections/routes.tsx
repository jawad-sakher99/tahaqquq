import type { RouteObject } from "react-router";
import type { NavItem } from "@/lib/navigation";
import { CollectionPage } from "./CollectionPage";
import { CollectionsPage } from "./CollectionsPage";
import { EditCollectionPage, NewCollectionPage } from "./CollectionForm";

export const appRoutes: RouteObject[] = [
  { path: "collections", element: <CollectionsPage /> },
  { path: "collections/new", element: <NewCollectionPage /> },
  { path: "collections/:collectionId", element: <CollectionPage /> },
  { path: "collections/:collectionId/edit", element: <EditCollectionPage /> },
];

export const navItems: NavItem[] = [
  { to: "collections", label: "collections:nav", permission: "view", order: 10 },
];
