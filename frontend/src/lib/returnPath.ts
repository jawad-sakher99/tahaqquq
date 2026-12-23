const KEY = "return-path";

/** Only a path of this app. "//host" and "/\host" are other sites to a browser. */
function isLocalPath(path: string): boolean {
  if (!path.startsWith("/")) return false;
  try {
    return new URL(path, location.origin).origin === location.origin;
  } catch {
    return false;
  }
}

/** Kept in this tab, not in the address: the path can hold an invitation token. */
export function saveReturnPath(path: string) {
  sessionStorage.setItem(KEY, path);
}

export function readReturnPath(): string | null {
  const path = sessionStorage.getItem(KEY);
  return path && isLocalPath(path) ? path : null;
}

export function clearReturnPath() {
  sessionStorage.removeItem(KEY);
}
