import { useTranslation } from "react-i18next";
import { useDemoMode } from "./config";

/** Banks print "specimen" across sample slips. This is the same mark, as a stamped strip. */
export function DemoBanner() {
  const { t } = useTranslation("demo");
  const { isDemo } = useDemoMode();
  if (!isDemo) return null;
  return (
    <p
      role="note"
      className="border-review bg-review-wash text-review border-y-2 border-dashed px-4 py-2 text-center text-sm"
    >
      <strong className="font-semibold">{t("banner.title")}</strong> {t("banner.body")}
    </p>
  );
}
