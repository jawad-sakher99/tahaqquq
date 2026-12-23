/** The trimmed text of a field, or null if it is empty. */
export function textOf(form: FormData, name: string): string | null {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() || null : null;
}
