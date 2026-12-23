import { useQuery } from "@tanstack/react-query";
import { createContext, use, useMemo, type ReactNode } from "react";
import { api } from "./api";
import type { Permission } from "./permissions";

export type Role = "owner" | "treasurer" | "viewer";

export interface OrganisationSummary {
  id: string;
  name: string;
  auto_confirm: boolean;
  role: Role;
  permissions: Permission[];
}

export interface CurrentOrganisation {
  id: string;
  name: string;
  role: Role;
  autoConfirm: boolean;
  can: (permission: Permission) => boolean;
}

/** Not below ["organisations", id], so refreshing one feature never reloads the whole shell. */
export const MY_ORGANISATIONS_KEY = ["my-organisations"];

export function useMyOrganisations() {
  return useQuery({
    queryKey: MY_ORGANISATIONS_KEY,
    queryFn: ({ signal }) => api<{ items: OrganisationSummary[] }>("/organisations", { signal }),
    select: (page) => page.items,
  });
}

const OrganisationContext = createContext<CurrentOrganisation | null>(null);

export function OrganisationProvider({
  organisation,
  children,
}: {
  organisation: OrganisationSummary;
  children: ReactNode;
}) {
  const value = useMemo<CurrentOrganisation>(
    () => ({
      id: organisation.id,
      name: organisation.name,
      role: organisation.role,
      autoConfirm: organisation.auto_confirm,
      can: (permission) => organisation.permissions.includes(permission),
    }),
    [organisation],
  );
  return <OrganisationContext value={value}>{children}</OrganisationContext>;
}

/** The organisation in the address. Only below /app/:organisationId. */
export function useOrganisation(): CurrentOrganisation {
  const organisation = use(OrganisationContext);
  if (!organisation) throw new Error("useOrganisation is used outside /app/:organisationId");
  return organisation;
}
