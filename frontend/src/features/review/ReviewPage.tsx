import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { Button } from "@/components/Button";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Loading } from "@/components/Loading";
import { PageTitle } from "@/components/PageTitle";
import { Tabs } from "@/components/Tabs";
import { cx } from "@/lib/cx";
import { useOrganisation } from "@/lib/organisation";
import { REVIEW_STATES, useReviewCounts, useReviewQueue, type ReviewState } from "./api";
import { ShortcutsDialog } from "./ShortcutsDialog";
import { TransferList } from "./TransferList";
import { useReviewActions, type Decision } from "./useReviewActions";
import { useShortcuts, useShortcutSetting } from "./useShortcuts";
import { Workbench } from "./Workbench";

interface Selection {
  state: ReviewState;
  id: string;
  index: number;
}

export function ReviewPage() {
  const { t } = useTranslation("review");
  const organisation = useOrganisation();
  if (organisation.can("review")) return <ReviewQueue organisationId={organisation.id} />;
  return (
    <div className="grid gap-6">
      <PageTitle>{t("title")}</PageTitle>
      <p className="text-ink-soft max-w-prose">{t("notAllowed")}</p>
    </div>
  );
}

function ReviewQueue({ organisationId }: { organisationId: string }) {
  const { t } = useTranslation("review");
  const [params, setParams] = useSearchParams();
  const state = REVIEW_STATES.find((name) => name === params.get("state")) ?? "suggested";
  const [selection, setSelection] = useState<Selection | null>(null);
  const [focusRequest, setFocusRequest] = useState(0);
  const [helpOpen, setHelpOpen] = useState(false);
  const [shortcutsOn, setShortcutsOn] = useShortcutSetting();
  const headingRef = useRef<HTMLHeadingElement>(null);

  const queue = useReviewQueue(organisationId, state);
  const counts = useReviewCounts(organisationId);

  /** Shows a transfer and moves the focus to its heading, so a screen reader reads it. */
  const open = useCallback((next: Selection | null) => {
    setSelection(next);
    setFocusRequest((count) => count + 1);
  }, []);
  const select = useCallback((id: string, index: number) => open({ state, id, index }), [open, state]);

  const actions = useReviewActions(organisationId, (from, id) => {
    if (id === null) {
      setFocusRequest((count) => count + 1);
      return;
    }
    if (from !== state) setParams({ state: from });
    open({ state: from, id, index: 0 });
  });

  const items = (queue.data?.pages.flatMap((page) => page.items) ?? []).filter(
    ({ transaction }) => !actions.hidden.has(transaction.id),
  );
  const [first] = items;
  // Only an untouched list opens its first transfer by itself. If the open transfer vanishes because someone else
  // handled it, the page says so instead of putting another one under the user's finger.
  if (first && selection?.state !== state) setSelection({ state, id: first.transaction.id, index: 0 });

  const index = items.findIndex(({ transaction }) => transaction.id === selection?.id);
  const current = items[index];
  const { hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage } = queue;
  const nearEnd = queue.isSuccess && index >= items.length - 5;

  useEffect(() => {
    if (nearEnd && hasNextPage && !isFetchingNextPage && !isFetchNextPageError) void fetchNextPage();
  }, [nearEnd, hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage]);

  useEffect(() => {
    if (focusRequest > 0) headingRef.current?.focus();
  }, [focusRequest]);

  const go = (step: 1 | -1) => {
    const target = current ? index + step : Math.min(selection?.index ?? 0, items.length - 1);
    const item = items[target];
    if (item) select(item.transaction.id, target);
  };

  const decide = (decision: Decision, leavesList: boolean) => {
    if (!current) return;
    const accepted = actions.decide({ decision, transaction: current.transaction, from: state }, leavesList);
    if (!accepted || !leavesList) return;
    const following = items[index + 1];
    const neighbour = following ?? items[index - 1];
    open(neighbour ? { state, id: neighbour.transaction.id, index: following ? index : index - 1 } : null);
  };

  useShortcuts(shortcutsOn, {
    next: () => go(1),
    previous: () => go(-1),
    help: () => setHelpOpen(true),
    undo: actions.undoLast,
  });

  const total = hasNextPage ? Math.max(counts.data?.[state] ?? 0, items.length) : items.length;
  const { outcome } = actions;
  // Loading from the top also replaces a page marker that the server no longer accepts.
  const failure = queue.isError && (
    <ErrorNotice error={queue.error} namespace="review" onRetry={() => void queue.refetch()} />
  );

  return (
    <div className="grid gap-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <PageTitle>{t("title")}</PageTitle>
        <Button variant="quiet" onClick={() => setHelpOpen(true)}>
          {t("shortcuts.title")}
        </Button>
      </header>

      <Tabs
        label={t("tabs")}
        tabs={REVIEW_STATES.map((name) => ({
          to: `?state=${name}`,
          label: t(`states.${name}`),
          current: name === state,
          count: counts.data?.[name],
        }))}
      />

      <div aria-live="polite" className="empty:hidden">
        {outcome && (
          <div
            className={cx(
              "flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-md px-4 py-3",
              outcome.failed ? "bg-problem-wash text-problem" : "bg-matched-wash text-matched",
            )}
          >
            <p>{outcome.text}</p>
            {outcome.undo && (
              <Button
                variant="secondary"
                busy={actions.busy}
                aria-keyshortcuts={shortcutsOn ? "U" : undefined}
                onClick={actions.undoLast}
              >
                {t("undo")}
              </Button>
            )}
          </div>
        )}
      </div>

      {queue.isPending ? (
        <Loading />
      ) : failure && items.length === 0 ? (
        failure
      ) : items.length === 0 ? (
        hasNextPage ? (
          <Loading />
        ) : (
          <section className="grid gap-2 py-8">
            <h2 ref={headingRef} tabIndex={-1} className="text-xl">
              {t(`empty.${state}.title`)}
            </h2>
            <p className="text-ink-soft max-w-prose">{t(`empty.${state}.body`)}</p>
          </section>
        )
      ) : (
        <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <TransferList
            items={items}
            selectedId={selection?.id}
            onSelect={select}
            hasMore={hasNextPage}
            loadingMore={isFetchingNextPage}
            onMore={() => void fetchNextPage()}
          />
          <div className="grid min-w-0 content-start gap-4">
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" disabled={index === 0} onClick={() => go(-1)}>
                {t("previous")}
              </Button>
              <Button variant="secondary" disabled={index === items.length - 1} onClick={() => go(1)}>
                {t("next")}
              </Button>
            </div>
            {failure}
            {current ? (
              <Workbench
                key={current.transaction.id}
                item={current}
                state={state}
                position={t("position", { index: index + 1, total })}
                busy={actions.busy}
                shortcutsOn={shortcutsOn}
                headingRef={headingRef}
                onDecide={decide}
              />
            ) : queue.isFetching ? (
              <Loading />
            ) : (
              <section className="grid gap-2 py-4">
                <h2 ref={headingRef} tabIndex={-1} className="text-lg">
                  {t("gone.title")}
                </h2>
                <p className="text-ink-soft">{t("gone.body")}</p>
              </section>
            )}
          </div>
        </div>
      )}

      {helpOpen && (
        <ShortcutsDialog
          enabled={shortcutsOn}
          onEnabledChange={setShortcutsOn}
          onClose={() => setHelpOpen(false)}
        />
      )}
    </div>
  );
}
