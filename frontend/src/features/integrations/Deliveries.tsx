import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { MoreButton } from "@/components/MoreButton";
import { Stamp } from "@/components/Stamp";
import { formatDateTime } from "@/lib/format";
import { useDeliveries, useResend, type Delivery } from "./api";

const INKS = { pending: "review", delivered: "matched", failed: "problem" } as const;

export function Deliveries() {
  const { t } = useTranslation("integrations");
  const log = useDeliveries();
  const items = log.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <section aria-labelledby="deliveries" className="grid gap-5">
      <div className="grid gap-1">
        <h2 id="deliveries" className="text-xl">
          {t("deliveries.title")}
        </h2>
        <p className="text-ink-soft max-w-prose">{t("deliveries.intro")}</p>
      </div>
      {log.isPending && <Loading />}
      {log.isError && <ErrorNotice error={log.error} onRetry={() => void log.refetch()} />}
      {log.isSuccess && items.length === 0 && <p className="text-ink-soft">{t("deliveries.empty")}</p>}
      {items.length > 0 && (
        <ul className="border-rule bg-surface divide-rule divide-y rounded-md border">
          {items.map((delivery) => (
            <DeliveryRow key={delivery.id} delivery={delivery} />
          ))}
        </ul>
      )}
      <MoreButton list={log} />
    </section>
  );
}

function DeliveryRow({ delivery }: { delivery: Delivery }) {
  const { t, i18n } = useTranslation("integrations");
  const resend = useResend();
  const name = t(delivery.event === "test" ? "deliveries.test" : "deliveries.paymentChanged");
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 px-4 py-4">
      <div className="grid min-w-0 flex-1 basis-64 gap-1">
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-semibold">{name}</span>
          {delivery.reference && <bdi dir="ltr">{delivery.reference}</bdi>}
          <Stamp ink={INKS[delivery.status]}>{t(`deliveries.status.${delivery.status}`)}</Stamp>
        </p>
        <bdi dir="ltr" className="text-ink-soft justify-self-start text-sm break-all">
          {delivery.url}
        </bdi>
        {delivery.last_error && (
          <p className="text-sm">
            {t(`deliveries.problem.${delivery.last_error}`, { code: delivery.response_code })}
          </p>
        )}
        <p className="text-ink-soft text-sm">
          {formatDateTime(delivery.created_at, i18n.language)}
          {t("listSeparator")}
          {t("deliveries.attempts", { count: delivery.attempts })}
          {delivery.status === "pending" && delivery.attempts > 0 && delivery.next_attempt_at && (
            <>
              {t("listSeparator")}
              {t("deliveries.next", { date: formatDateTime(delivery.next_attempt_at, i18n.language) })}
            </>
          )}
        </p>
      </div>
      <Button variant="secondary" busy={resend.isPending} onClick={() => resend.mutate(delivery.id)}>
        {t("deliveries.resend")}
        <span className="sr-only">
          {" "}
          {name} {delivery.reference}
        </span>
      </Button>
      {resend.isError && (
        <div className="basis-full">
          <ErrorNotice error={resend.error} namespace="integrations" />
        </div>
      )}
    </li>
  );
}
