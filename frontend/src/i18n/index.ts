import i18n, { type BackendModule } from "i18next";
import { initReactI18next } from "react-i18next";
import commonAr from "./locales/ar.json";
import commonEn from "./locales/en.json";
import { recall, remember } from "@/lib/storage";

export type Language = "ar" | "en";

// Every feature keeps its own locales/ar.json and locales/en.json. The folder name is the namespace. A page downloads
// only its own words in its own language, and React shows the loading state until they are there.
const files = import.meta.glob<Record<string, unknown>>("../features/*/locales/*.json", {
  import: "default",
});

const featureFiles: BackendModule = {
  type: "backend",
  init: () => undefined,
  read: (language, namespace, callback) => {
    const load = files[`../features/${namespace}/locales/${language}.json`];
    if (!load) {
      callback(new Error(`No ${language} words for ${namespace}`), false);
      return;
    }
    // `true` asks for another try, because a lost connection may come back.
    load().then(
      (messages) => callback(null, messages),
      (error: unknown) => callback(error as Error, true),
    );
  },
};

const STORAGE_KEY = "language";

/** The saved choice wins. A payer opens one private link and has no saved choice, so that page follows the browser. */
export function initialLanguage(saved: string | null, path: string, browserLanguage: string): Language {
  if (saved === "ar" || saved === "en") return saved;
  return path.startsWith("/p/") && browserLanguage.toLowerCase().startsWith("ar") ? "ar" : "en";
}

i18n.on("languageChanged", (language) => {
  document.documentElement.lang = language;
  document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
});

/** Changes the language and remembers it. Only a real choice is saved, never the detected language. */
export function chooseLanguage(language: Language) {
  remember(STORAGE_KEY, language);
  void i18n.changeLanguage(language);
}

void i18n
  .use(featureFiles)
  .use(initReactI18next)
  .init({
    resources: { ar: { common: commonAr }, en: { common: commonEn } },
    partialBundledLanguages: true,
    lng: initialLanguage(recall(STORAGE_KEY), location.pathname, navigator.language),
    // Both languages have every key, so an Arabic page never downloads the English words too.
    fallbackLng: false,
    ns: "common",
    defaultNS: "common",
    fallbackNS: "common",
    interpolation: { escapeValue: false }, // React already escapes.
  });

export default i18n;
