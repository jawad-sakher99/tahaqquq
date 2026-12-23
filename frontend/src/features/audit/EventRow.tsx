import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { formatDateTime } from "@/lib/format";
import type { AuditEvent, Filter } from "./api";

interface EventRowProps {
  event: AuditEvent;
  onFilter: (filter: Filter, value: string) => void;
}

export function EventRow({ event, onFilter }: EventRowProps) {
  const { t, i18n } = useTranslation("audit");
  const { actor, target_id: targetId } = event;
  return (
    <li className="border-rule border-b">
      <details className="group">
        <summary className="hover:bg-carbon-wash flex cursor-pointer items-start gap-3 px-2 py-3">
          <span aria-hidden className="text-carbon transition-transform group-open:rotate-180">
            ▾
          </span>
          <span className="grid min-w-0 grow gap-x-6 sm:grid-cols-[1fr_auto]">
            <span className="font-medium">
              {t(`actions.${event.action}`, {
                defaultValue: t("unknownAction", { action: event.action }),
              })}
            </span>
            <time dateTime={event.created_at} className="text-ink-soft text-sm tabular-nums sm:text-end">
              {formatDateTime(event.created_at, i18n.language)}
            </time>
            <span className="text-ink-soft text-sm wrap-anywhere">
              {actor?.email ? <bdi dir="ltr">{actor.email}</bdi> : t(actor ? "formerMember" : "system")}
            </span>
          </span>
        </summary>
        <div className="grid gap-4 ps-7 pe-2 pb-5">
          <Changes before={event.before} after={event.after} />
          <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
            <Detail label={t("details.position")} value={String(event.position)} />
            {actor && <Detail label={t("details.actor")} value={actor.id} />}
            {targetId && <Detail label={t("details.target")} value={targetId} />}
            {event.request_id && <Detail label={t("details.request")} value={event.request_id} />}
          </dl>
          <div className="flex flex-wrap gap-2">
            {actor && (
              <Button variant="secondary" onClick={() => onFilter("actor", actor.id)}>
                {t("details.sameActor")}
              </Button>
            )}
            {targetId && (
              <Button variant="secondary" onClick={() => onFilter("target", targetId)}>
                {t("details.sameTarget")}
              </Button>
            )}
          </div>
        </div>
      </details>
    </li>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt className="text-ink-soft">{label}</dt>
      <dd className="wrap-anywhere">
        <bdi dir="ltr">{value}</bdi>
      </dd>
    </>
  );
}

function Changes({ before, after }: Pick<AuditEvent, "before" | "after">) {
  const { t } = useTranslation("audit");
  const fields = Object.keys({ ...before, ...after });
  if (fields.length === 0) return <p className="text-ink-soft text-sm">{t("details.noValues")}</p>;
  return (
    <table className="w-full table-fixed text-start text-sm">
      <thead className="text-ink-soft">
        <tr className="border-rule border-b">
          <th scope="col" className="py-2 pe-3 text-start font-normal">
            {t("details.field")}
          </th>
          {before && (
            <th scope="col" className="py-2 pe-3 text-start font-normal">
              {t("details.before")}
            </th>
          )}
          {after && (
            <th scope="col" className="py-2 text-start font-normal">
              {t("details.after")}
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {fields.map((field) => (
          <tr key={field} className="align-top">
            <th scope="row" className="py-1.5 pe-3 text-start font-normal wrap-anywhere">
              {t(`fields.${field}`, { defaultValue: field })}
            </th>
            {before && (
              <td className="py-1.5 pe-3 wrap-anywhere">
                <Value value={before[field]} />
              </td>
            )}
            {after && (
              <td className="py-1.5 wrap-anywhere">
                <Value value={after[field]} />
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Value({ value }: { value: unknown }) {
  const { t } = useTranslation("audit");
  if (value === undefined || value === null || value === "") return t("values.none");
  const text = typeof value === "string" ? value : JSON.stringify(value);
  // Only plain words are states with a translation. Ids, amounts and dates are shown as they were recorded.
  return /^[a-z_]+$/.test(text) ? t(`values.${text}`, { defaultValue: text }) : <bdi dir="auto">{text}</bdi>;
}
