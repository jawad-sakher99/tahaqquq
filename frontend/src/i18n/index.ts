import i18n from "i18next";
import { initReactI18next } from "react-i18next";

export type Language = "ar" | "en";

type Messages = Record<string, unknown>;

// Every feature keeps its own locales/ar.json and locales/en.json. The folder name is the namespace.
const files = {
  ...import.meta.glob<Messages>("./locales/*.json", { eager: true, import: "default" }),
  ...import.meta.glob<Messages>("../features/*/locales/*.json", { eager: true, import: "default" }),
};

export const resources: Record<Language, Record<string, Messages>> = { ar: {}, en: {} };
for (const [path, messages] of Object.entries(files)) {
  const [, feature, language] = /(?:features\/([^/]+)\/)?locales\/(ar|en)\.json$/.exec(path) ?? [];
  if (language) resources[language as Language][feature ?? "common"] = messages;
}

const STORAGE_KEY = "language";

/** The saved choice wins. A payer opens one private link and has no saved choice, so that page follows the browser. */
export function initialLanguage(saved: string | null, path: string, browserLanguage: string): Language {
  if (saved === "ar" || saved === "en") return saved;
  return path.startsWith("/p/") && browserLanguage.toLowerCase().startsWith("ar") ? "ar" : "en";
}

i18n.on("languageChanged", (language) => {
  document.documentElement.lang = language;
  document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
  document.title = i18n.t("appName");
});

/** Changes the language and remembers it. Only a real choice is saved, never the detected language. */
export function chooseLanguage(language: Language) {
  localStorage.setItem(STORAGE_KEY, language);
  void i18n.changeLanguage(language);
}

void i18n.use(initReactI18next).init({
  resources,
  lng: initialLanguage(localStorage.getItem(STORAGE_KEY), location.pathname, navigator.language),
  fallbackLng: "en",
  defaultNS: "common",
  fallbackNS: "common",
  interpolation: { escapeValue: false }, // React already escapes.
});

export default i18n;
