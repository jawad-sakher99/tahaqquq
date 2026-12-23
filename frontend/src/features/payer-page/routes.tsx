import type { RouteObject } from "react-router";
import { PayerPage } from "./PayerPage";

export const publicRoutes: RouteObject[] = [{ path: "p/:token", element: <PayerPage /> }];
