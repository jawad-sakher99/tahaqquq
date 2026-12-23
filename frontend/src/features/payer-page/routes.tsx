import type { RouteObject } from "react-router";
import i18n from "@/i18n";

async function payerPage() {
  // Its words load beside it, not after it: this page opens on phones with slow connections.
  const [page] = await Promise.all([import("./PayerPage"), i18n.loadNamespaces("payer-page")]);
  return page.PayerPage;
}

export const publicRoutes: RouteObject[] = [{ path: "p/:token", lazy: { Component: payerPage } }];
