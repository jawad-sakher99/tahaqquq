import type { RouteObject } from "react-router";

export const publicRoutes: RouteObject[] = [
  { path: "sign-in", lazy: { Component: async () => (await import("./SignInPage")).SignInPage } },
  { path: "sign-up", lazy: { Component: async () => (await import("./SignUpPage")).SignUpPage } },
  {
    path: "verify-email",
    lazy: { Component: async () => (await import("./VerifyEmailPage")).VerifyEmailPage },
  },
  {
    path: "forgot-password",
    lazy: { Component: async () => (await import("./ForgotPasswordPage")).ForgotPasswordPage },
  },
  {
    path: "reset-password",
    lazy: { Component: async () => (await import("./ResetPasswordPage")).ResetPasswordPage },
  },
];
