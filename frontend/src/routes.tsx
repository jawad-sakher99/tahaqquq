import type { RouteObject } from "react-router";
import { NotFound } from "@/components/NotFound";
import { PublicLayout } from "@/components/PublicLayout";

/** Every feature with pages has a routes.tsx that exports `publicRoutes`, `appRoutes` (signed in) or both. */
interface FeatureRoutes {
  publicRoutes?: RouteObject[];
  appRoutes?: RouteObject[];
}

const features = Object.values(import.meta.glob<FeatureRoutes>("./features/*/routes.tsx", { eager: true }));

export const routes: RouteObject[] = [
  {
    element: <PublicLayout />,
    children: [
      ...features.flatMap((feature) => feature.publicRoutes ?? []),
      { path: "*", element: <NotFound /> },
    ],
  },
];
