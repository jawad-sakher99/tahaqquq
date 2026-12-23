import type { RouteObject } from "react-router";
import { NotFound } from "@/components/NotFound";
import { PublicLayout } from "@/components/PublicLayout";
import { features } from "@/lib/navigation";

export const routes: RouteObject[] = [
  {
    element: <PublicLayout />,
    children: [
      ...features.flatMap((feature) => feature.publicRoutes ?? []),
      { path: "*", element: <NotFound /> },
    ],
  },
];
