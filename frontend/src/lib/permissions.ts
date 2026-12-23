/** The same names as Permission in the API. The API decides; the web app only hides what would be refused. */
export type Permission =
  | "view"
  | "view_contacts"
  | "manage_collections"
  | "import_statements"
  | "review"
  | "view_audit"
  | "manage_members"
  | "manage_integrations"
  | "manage_organisation";
