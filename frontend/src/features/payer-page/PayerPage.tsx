import { useTranslation } from "react-i18next";
import { useParams } from "react-router";
import { Button } from "@/components/Button";
import { Loading } from "@/components/Loading";
import { Notice } from "@/components/Notice";
import { PageTitle } from "@/components/PageTitle";
import { ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useErrorMessage } from "@/lib/useErrorMessage";
import { PaymentSlip } from "./PaymentSlip";
import { isInvalidLink, usePayment } from "./usePayment";

export function PayerPage() {
  const { token = "" } = useParams();
  return (
    <div className="mx-auto grid max-w-md gap-5 pt-2">
      {/* React moves these to the head and removes them with the page. The address is a secret. */}
      <meta name="robots" content="noindex" />
      <meta name="referrer" content="no-referrer" />
      <PageContent key={token} token={token} />
    </div>
  );
}

function PageContent({ token }: { token: string }) {
  const { t, i18n } = useTranslation("payer-page");
  const message = useErrorMessage("payer-page");
  const { data, error, fetchStatus, dataUpdatedAt, isFetching, refetch } = usePayment(token);

  if (isInvalidLink(error)) {
    return (
      <section className="grid gap-3 py-6">
        <PageTitle className="text-2xl">{t("invalid.title")}</PageTitle>
        <p className="text-ink-soft">{t("invalid.body")}</p>
      </section>
    );
  }

  // "paused" means the browser knows it is offline and has not tried.
  const offline = fetchStatus === "paused" || (error instanceof ApiError && error.status === 0);
  const problem = offline ? t("offline") : error && message(error);

  if (!data && !problem) return <Loading />;
  return (
    <>
      {problem && (
        <Notice tone="warning">
          <p>{problem}</p>
          {data && (
            <p>
              {t("lastUpdate", {
                time: formatDateTime(new Date(dataUpdatedAt).toISOString(), i18n.language),
              })}
            </p>
          )}
          <Button variant="secondary" className="mt-3" busy={isFetching} onClick={() => void refetch()}>
            {t("retry")}
          </Button>
        </Notice>
      )}
      {data && <PaymentSlip payment={data} token={token} />}
    </>
  );
}
