import { Suspense } from "react";
import { useTranslation } from "react-i18next";
import { useDemoMode } from "./config";

/** Banks print "specimen" across sample slips. This is the same mark, as a stamped strip. */
export function DemoBanner() {
  // The words are asked for only in the demo, because every page shows this component.
  return useDemoMode().isDemo ? (
    <Suspense>
      <Strip />
    </Suspense>
  ) : null;
}

function Strip() {
  const { t } = useTranslation("demo");
  return (
    <p
      role="note"
      className="border-review bg-review-wash text-review mb-4 border-y-2 border-dashed px-4 py-2 text-center text-sm"
    >
      <strong className="font-semibold">{t("banner.title")}</strong> {t("banner.body")}
    </p>
  );
}
