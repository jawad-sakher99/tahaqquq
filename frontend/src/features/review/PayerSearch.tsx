import { useEffect, useState, type RefObject } from "react";
import { useTranslation } from "react-i18next";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { StatusBadge } from "@/components/StatusBadge";
import { formatAmount } from "@/lib/format";
import { useOrganisation } from "@/lib/organisation";
import type { RequestSummary } from "@/lib/payments";
import { usePayerSearch } from "./api";

interface PayerSearchProps {
  inputRef: RefObject<HTMLInputElement | null>;
  onPick: (request: RequestSummary) => void;
}

export function PayerSearch({ inputRef, onPick }: PayerSearchProps) {
  const { t } = useTranslation("review");
  const organisation = useOrganisation();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const search = usePayerSearch(organisation.id, query);
  const results = search.data?.items ?? [];

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(text.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [text]);

  const open = text.trim().length >= 2 && query.length >= 2;

  return (
    <div className="grid gap-2">
      <Field
        ref={inputRef}
        type="search"
        autoComplete="off"
        label={t("search.label")}
        hint={t("search.hint")}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          setText("");
          event.currentTarget.blur();
        }}
      />
      <p role="status" className="text-ink-soft text-sm">
        {open &&
          (search.isPending
            ? t("common:loading")
            : search.isSuccess && t("search.results", { count: results.length }))}
      </p>
      {open && search.isError && <ErrorNotice error={search.error} onRetry={() => void search.refetch()} />}
      {open && results.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {results.map((request) => (
            <li key={request.id}>
              <button
                type="button"
                className="hover:bg-carbon-wash grid min-h-11 w-full grid-cols-[minmax(0,1fr)_auto] gap-x-4 px-3 py-2 text-start"
                onClick={() => {
                  setText("");
                  onPick(request);
                }}
              >
                <span className="font-medium break-words">
                  <bdi>{request.payer_name}</bdi>
                </span>
                <span dir="ltr" className="text-end tabular-nums">
                  {formatAmount(request.remaining)}
                </span>
                <span className="text-ink-soft text-sm break-words">
                  <bdi>{request.collection_title}</bdi> <bdi dir="ltr">{request.reference}</bdi>
                </span>
                <StatusBadge status={request.status} claimed={request.claimed_at !== null} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
