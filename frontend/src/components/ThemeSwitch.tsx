import { useState } from "react";
import { useTranslation } from "react-i18next";
import { recall, remember } from "@/lib/storage";

const THEMES = ["system", "light", "dark"] as const;

/** Remembers the choice. public/theme.js applies it, here and before the first paint of the next visit. */
export function ThemeSwitch() {
  const { t } = useTranslation();
  const [theme, setTheme] = useState(() => recall("theme") ?? "system");
  return (
    <select
      aria-label={t("theme.label")}
      value={theme}
      onChange={(event) => {
        remember("theme", event.target.value);
        window.dispatchEvent(new Event("themechange"));
        setTheme(event.target.value);
      }}
      className="text-carbon hover:bg-carbon-wash min-h-11 cursor-pointer rounded-md bg-transparent px-3 py-2 font-medium"
    >
      {THEMES.map((name) => (
        <option key={name} value={name} className="bg-surface text-ink">
          {t(`theme.${name}`)}
        </option>
      ))}
    </select>
  );
}
