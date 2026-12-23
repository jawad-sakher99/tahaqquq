import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { Notice } from "@/components/Notice";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { useDeletePersonalData, useExportPersonalData, type Collection } from "./api";

/** For the owner only. The parent hides it once the data is deleted. */
export function PersonalData({ collection }: { collection: Collection }) {
  const { t } = useTranslation("collections");
  const message = useErrorMessage("collections");
  const [typed, setTyped] = useState("");
  const download = useExportPersonalData(collection.id);
  const remove = useDeletePersonalData(collection.id);

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    remove.mutate(typed);
  }

  return (
    <section aria-labelledby="personal-data" className="border-rule grid gap-4 border-t pt-6">
      <h2 id="personal-data" className="text-xl">
        {t("personalData.title")}
      </h2>
      <p className="text-ink-soft max-w-prose">{t("personalData.exportNote")}</p>
      <Button
        variant="secondary"
        className="justify-self-start"
        busy={download.isPending}
        onClick={() => download.mutate()}
      >
        {t("personalData.export")}
      </Button>
      {download.isError && <Notice tone="problem">{message(download.error)}</Notice>}

      {collection.status === "closed" ? (
        <details>
          <summary className="text-problem flex min-h-11 w-fit cursor-pointer items-center font-medium underline">
            {t("personalData.delete")}
          </summary>
          <form onSubmit={submit} className="grid max-w-prose gap-4 pt-2">
            <p>{t("personalData.removed")}</p>
            <p>{t("personalData.kept")}</p>
            <p className="font-medium">{t("personalData.permanent")}</p>
            <Field
              label={t("personalData.typeTitle", { title: collection.title })}
              value={typed}
              autoComplete="off"
              onChange={(event) => setTyped(event.target.value)}
            />
            {remove.isError && <Notice tone="problem">{message(remove.error)}</Notice>}
            <Button
              type="submit"
              variant="danger"
              className="justify-self-start"
              busy={remove.isPending}
              disabled={typed.trim() !== collection.title}
            >
              {t("personalData.delete")}
            </Button>
          </form>
        </details>
      ) : (
        <p className="text-ink-soft max-w-prose">{t("personalData.closeFirst")}</p>
      )}
    </section>
  );
}
