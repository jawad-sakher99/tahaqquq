import type { RouteObject } from "react-router";
import { InvitationPage } from "./InvitationPage";

export const publicRoutes: RouteObject[] = [{ path: "invitation", element: <InvitationPage /> }];
