import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/Dialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { isolate } from "@/lib/format";
import { useDeletePersonalData, useExportPersonalData, type Collection } from "./api";

/** For the owner only. The parent hides it once the data is deleted. */
export function PersonalData({ collection }: { collection: Collection }) {
  const { t } = useTranslation("collections");
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const download = useExportPersonalData(collection.id);
  const remove = useDeletePersonalData(collection.id);

  return (
    <section
      aria-labelledby="personal-data"
      className="border-rule grid justify-items-start gap-4 border-t pt-6"
    >
      <h2 id="personal-data" className="text-xl">
        {t("personalData.title")}
      </h2>
      <p className="text-ink-soft max-w-prose">{t("personalData.exportNote")}</p>
      <Button variant="secondary" busy={download.isPending} onClick={() => download.mutate()}>
        {t("personalData.export")}
      </Button>
      {download.isError && <ErrorNotice error={download.error} namespace="collections" />}

      {collection.status === "closed" ? (
        <Button
          variant="danger"
          onClick={() => {
            remove.reset();
            setTyped("");
            setOpen(true);
          }}
        >
          {t("personalData.delete")}
        </Button>
      ) : (
        <p className="text-ink-soft max-w-prose">{t("personalData.closeFirst")}</p>
      )}
      {open && (
        <ConfirmDialog
          namespace="collections"
          title={t("personalData.delete")}
          action={t("personalData.delete")}
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate(typed)}
          onClose={() => setOpen(false)}
        >
          <p>{t("personalData.removed")}</p>
          <p>{t("personalData.kept")}</p>
          <p className="font-medium">{t("personalData.permanent")}</p>
          <Field
            label={t("personalData.typeTitle", { title: isolate(collection.title) })}
            value={typed}
            autoComplete="off"
            required
            onChange={(event) => setTyped(event.target.value)}
          />
        </ConfirmDialog>
      )}
    </section>
  );
}
