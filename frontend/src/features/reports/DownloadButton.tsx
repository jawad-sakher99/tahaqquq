import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { ApiError, api } from "@/lib/api";
import { useOrganisation } from "@/lib/organisation";

async function download(url: string, fileName: string) {
  // api() reads JSON only. This call renews an expired session, or explains why it cannot, before the file is asked for.
  await api("/auth/me");
  const response = await fetch(url, { credentials: "same-origin" }).catch(() => null);
  if (!response?.ok) {
    const code = response ? "internal_error" : "network";
    throw new ApiError(response?.status ?? 0, { code, message: code, details: null, request_id: null });
  }
  const file = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = file;
  link.download = fileName;
  link.click();
  // Some browsers start reading the file only after the click has returned.
  setTimeout(() => URL.revokeObjectURL(file), 60_000);
}

/** `report` is the address of the report below /reports/, and `query` its filters. */
export function DownloadButton({
  report,
  query = "",
  fileName,
}: {
  report: string;
  query?: string;
  fileName: string;
}) {
  const { t, i18n } = useTranslation("reports");
  const { id } = useOrganisation();
  const params = new URLSearchParams(query);
  params.set("language", i18n.language);
  const file = useMutation({
    mutationFn: () =>
      download(`/api/organisations/${id}/reports/${report}/export?${params.toString()}`, `${fileName}.xlsx`),
  });
  return (
    <div className="grid justify-items-start gap-3">
      <Button variant="secondary" busy={file.isPending} onClick={() => file.mutate()}>
        {t(file.isPending ? "downloading" : "download")}
      </Button>
      {file.isError && <ErrorNotice error={file.error} />}
    </div>
  );
}
