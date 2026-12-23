import { useTranslation } from "react-i18next";
import { chooseLanguage } from "@/i18n";
import { Button } from "./Button";

export function LanguageSwitch() {
  const { t, i18n } = useTranslation();
  const other = i18n.language === "ar" ? "en" : "ar";
  return (
    <Button variant="quiet" lang={other} onClick={() => chooseLanguage(other)}>
      {t("switchLanguage")}
    </Button>
  );
}
