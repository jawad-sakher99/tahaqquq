import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import i18n, { chooseLanguage, type Language } from "@/i18n";
import { api, ApiError, mayHaveSession, onSessionEnd } from "./api";

export interface User {
  id: string;
  email: string;
  language: Language;
}

const SESSION_KEY = ["session"];

// Emails are written in the account's language, so a change on the page is saved there too.
let accountLanguage: Language | null = null;

function saveLanguage(language: Language) {
  if (!accountLanguage || accountLanguage === language) return;
  api<User>("/auth/me", { method: "PATCH", body: { language } }).then(
    (user) => {
      accountLanguage = user.language;
    },
    () => undefined, // The page already changed. The account follows at the next change or sign-in.
  );
}

i18n.on("languageChanged", (language) => saveLanguage(language as Language));

async function loadUser(): Promise<User | null> {
  if (!mayHaveSession()) return null;
  try {
    const user = await api<User>("/auth/me");
    accountLanguage = user.language;
    return user;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

/** The next person on this computer must not see anything that is still cached. */
export function clearSession(client: QueryClient) {
  accountLanguage = null;
  client.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION_KEY[0] });
  client.setQueryData(SESSION_KEY, null);
}

/** `error` is set when the server could not be asked. That does not mean the user is signed out. */
export function useSession() {
  const client = useQueryClient();
  const { data, isPending, error, refetch } = useQuery({ queryKey: SESSION_KEY, queryFn: loadUser });
  useEffect(() => onSessionEnd(() => clearSession(client)), [client]);
  return { user: data ?? null, isLoading: isPending, error, refetch };
}

export function useSignIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api<User>("/auth/sign-in", { method: "POST", body }),
    onSuccess: (user) => {
      accountLanguage = user.language;
      // A language chosen in this browser wins. A new browser takes the one from the account.
      if (localStorage.getItem("language")) saveLanguage(i18n.language as Language);
      else chooseLanguage(user.language);
      client.setQueryData(SESSION_KEY, user);
    },
  });
}

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      // Another tab may have signed out already.
      if (mayHaveSession()) await api<undefined>("/auth/sign-out", { method: "POST" });
    },
    onSuccess: () => clearSession(client),
  });
}
