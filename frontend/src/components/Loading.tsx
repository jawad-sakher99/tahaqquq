import { useTranslation } from "react-i18next";

export function Loading({ label }: { label?: string }) {
  const { t } = useTranslation();
  return (
    <p role="status" className="text-ink-soft flex items-center gap-3 py-8">
      <span className="border-rule border-t-carbon size-5 animate-spin rounded-full border-2" aria-hidden />
      {label ?? t("loading")}
    </p>
  );
}

/** Before any layout is there. */
export function PageLoading() {
  return (
    <div className="mx-auto max-w-5xl px-4">
      <Loading />
    </div>
  );
}
