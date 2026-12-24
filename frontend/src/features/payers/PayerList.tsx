import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { Button } from "@/components/Button";
import { EmptyState } from "@/components/EmptyState";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field, INPUT_CLASS } from "@/components/Field";
import { Loading } from "@/components/Loading";
import { MoreButton } from "@/components/MoreButton";
import { useOrganisation } from "@/lib/organisation";
import { AddPayer } from "./AddPayer";
import { STATUS_FILTERS, useCollectionInfo, usePayers, type StatusFilter } from "./api";
import { ImportPayers } from "./ImportPayers";
import { PayerRow } from "./PayerRow";

export function PayerList({ collectionId }: { collectionId: string }) {
  const { t } = useTranslation("payers");
  const { can } = useOrganisation();
  const [panel, setPanel] = useState<"add" | "import" | null>(null);
  const [status, setStatus] = useState<StatusFilter | "">("");
  // A link from the overview opens the page at one payer.
  const linked = useSearchParams()[0].get("q") ?? "";
  const [typed, setTyped] = useState(linked);
  const [search, setSearch] = useState(linked);
  const heading = useRef<HTMLHeadingElement>(null);
  const collection = useCollectionInfo(collectionId);
  const payers = usePayers(collectionId, status, search);

  useEffect(() => {
    const timer = setTimeout(() => setSearch(typed.trim()), 300);
    return () => clearTimeout(timer);
  }, [typed]);

  const closePanel = () => {
    setPanel(null);
    heading.current?.focus(); // The button that had the focus is gone.
  };

  const canManage = can("manage_collections") && collection.data?.personal_data_deleted_at === null;
  const canAdd = canManage && collection.data?.status !== "closed";
  const rows = payers.data?.pages.flatMap((page) => page.items) ?? [];
  const filtered = status !== "" || search !== "";

  return (
    <section aria-labelledby="payers-title" className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="payers-title" ref={heading} tabIndex={-1} className="text-xl outline-none">
          {t("title")}
        </h2>
        {canAdd && panel === null && (
          <div className="flex flex-wrap gap-3">
            <Button onClick={() => setPanel("add")}>{t("add.title")}</Button>
            <Button variant="secondary" onClick={() => setPanel("import")}>
              {t("import.title")}
            </Button>
          </div>
        )}
      </div>
      {canManage && !canAdd && <p className="text-ink-soft">{t("closedNote")}</p>}
      {collection.isError && (
        <ErrorNotice error={collection.error} onRetry={() => void collection.refetch()} />
      )}

      {/* It stays open if the collection is closed meanwhile: it may show links that cannot be read again. */}
      {panel && collection.data && (
        <div className="border-carbon bg-surface rounded-md border p-4 sm:p-5">
          {panel === "add" ? (
            <AddPayer
              collectionId={collectionId}
              prices={collection.data.price_options}
              onClose={closePanel}
            />
          ) : (
            <ImportPayers collectionId={collectionId} onClose={closePanel} />
          )}
        </div>
      )}

      {(filtered || typed !== "" || rows.length > 0) && (
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_14rem]">
          <Field
            label={t(can("view_contacts") ? "searchContacts" : "search")}
            type="search"
            dir="auto"
            maxLength={100}
            autoComplete="off"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
          <label className="grid content-start gap-1.5 font-medium">
            {t("filter")}
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as StatusFilter | "")}
              className={INPUT_CLASS}
            >
              <option value="">{t("all")}</option>
              {STATUS_FILTERS.map((value) => (
                <option key={value} value={value}>
                  {t(`status.${value}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      {payers.isPending && <Loading />}
      {payers.isError && <ErrorNotice error={payers.error} onRetry={() => void payers.refetch()} />}
      {payers.isSuccess && rows.length === 0 && (
        <EmptyState
          title={t(filtered ? "empty.filteredTitle" : "empty.title")}
          body={t(filtered ? "empty.filteredBody" : "empty.body")}
        />
      )}
      {rows.length > 0 && (
        <ul
          aria-busy={payers.isPlaceholderData}
          className="border-rule bg-surface divide-rule divide-y rounded-md border"
        >
          {rows.map((payer) => (
            <PayerRow key={payer.id} payer={payer} canManage={canManage} />
          ))}
        </ul>
      )}
      <MoreButton list={payers} />
    </section>
  );
}
