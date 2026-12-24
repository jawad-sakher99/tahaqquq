import { useEffect, useRef, useState, type RefObject } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/Button";
import { Notice } from "@/components/Notice";
import { cx } from "@/lib/cx";
import { formatAmount, isolate } from "@/lib/format";
import type { RequestSummary } from "@/lib/payments";
import type { ReviewItem, ReviewState, Suggestion } from "./api";
import { fromFils, toFils } from "./fils";
import { findCode } from "./noteParts";
import { PayerSearch } from "./PayerSearch";
import { Slip, StatementRow } from "./Slip";
import type { Decision } from "./useReviewActions";
import { useShortcuts } from "./useShortcuts";

interface Candidate {
  request: RequestSummary;
  suggestion: Suggestion | null;
}

/** The amount text of every chosen payer, by request id. */
type Amounts = Record<string, string>;

interface Choice {
  split: boolean;
  amounts: Amounts;
}

function isDuplicate({ request, suggestion }: Candidate) {
  return suggestion?.rule === "M7" || ["paid", "overpaid", "cancelled"].includes(request.status);
}

/**
 * Only an exact code with an exact amount, or a complete split, is ready to confirm. Everything else waits for the
 * user to choose, so that one key press can never confirm a guess.
 */
function firstChoice({ transaction, suggestions }: ReviewItem): Choice {
  const split = suggestions.length > 1 && suggestions.every(({ rule }) => rule === "M3");
  const total = suggestions.reduce((sum, { amount }) => sum + (toFils(amount) ?? 0), 0);
  const clear =
    (split || suggestions.length === 1) &&
    total === toFils(transaction.remaining) &&
    suggestions.every(
      (suggestion) =>
        ["M1", "M3"].includes(suggestion.rule) &&
        suggestion.amount === suggestion.request.remaining &&
        !suggestion.reasons.some(({ code }) => code === "code_shared") &&
        !isDuplicate({ request: suggestion.request, suggestion }),
    );
  return {
    split,
    amounts: clear ? Object.fromEntries(suggestions.map(({ request, amount }) => [request.id, amount])) : {},
  };
}

const smaller = (a: string, b: string) => fromFils(Math.min(toFils(a) ?? 0, toFils(b) ?? 0));

interface WorkbenchProps {
  item: ReviewItem;
  state: ReviewState;
  position: string;
  busy: boolean;
  shortcutsOn: boolean;
  headingRef: RefObject<HTMLHeadingElement | null>;
  onDecide: (decision: Decision, leavesList: boolean) => void;
}

/** One transfer: the statement row on top, the payment slips it may belong to below it. */
export function Workbench(props: WorkbenchProps) {
  const { item, state, position, busy, shortcutsOn, headingRef, onDecide } = props;
  const { t } = useTranslation("review");
  const { transaction, suggestions } = item;
  const [initial] = useState(() => firstChoice(item));
  const [edited, setEdited] = useState<Choice | null>(null);
  const fresh = firstChoice(item);
  // A refresh can change the suggestions while the user reads them. What was ready to confirm is then ready no more.
  const unchanged = JSON.stringify(fresh) === JSON.stringify(initial);
  const { split, amounts } = edited ?? (unchanged ? initial : { split: fresh.split, amounts: {} });
  const setAmounts = (next: Amounts) => setEdited({ split, amounts: next });
  const [added, setAdded] = useState<RequestSummary[]>([]);
  const [ready, setReady] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);

  // The next transfer appears under the same finger. A double click must not decide about it unseen.
  useEffect(() => {
    const timer = window.setTimeout(() => setReady(true), 350);
    return () => window.clearTimeout(timer);
  }, []);

  const deciding = state !== "dismissed";
  const candidates: Candidate[] = [
    ...suggestions.map((suggestion) => ({ request: suggestion.request, suggestion })),
    ...added
      .filter((request) => !suggestions.some((suggestion) => suggestion.request.id === request.id))
      .map((request) => ({ request, suggestion: null })),
  ];
  const chosen = candidates.flatMap((candidate) => {
    const amount = amounts[candidate.request.id];
    return amount === undefined ? [] : [{ ...candidate, fils: toFils(amount) }];
  });
  const total = chosen.reduce((sum, { fils }) => sum + (fils ?? 0), 0);
  const left = (toFils(transaction.remaining) ?? 0) - total;
  const dueOfChosen = chosen.reduce((sum, { request }) => sum + (toFils(request.remaining) ?? 0), 0);
  const amountFits =
    candidates.some(({ request }) => toFils(request.remaining) === toFils(transaction.remaining)) ||
    (chosen.length > 1 && dueOfChosen === toFils(transaction.remaining));

  const blocker =
    chosen.length === 0 ? "choose" : chosen.some(({ fils }) => !fils) ? "amount" : left < 0 ? "over" : null;

  const suggestedAmount = ({ request, suggestion }: Candidate, limit: string) => {
    if (!split) return suggestion?.amount ?? transaction.remaining;
    const amount = smaller(limit, request.remaining);
    return amount === "0.000" ? "" : amount;
  };

  const choose = (candidate: Candidate) => {
    const { id } = candidate.request;
    if (!split) {
      setAmounts({ [id]: suggestedAmount(candidate, transaction.remaining) });
    } else if (id in amounts) {
      setAmounts(Object.fromEntries(Object.entries(amounts).filter(([key]) => key !== id)));
    } else {
      setAmounts({ ...amounts, [id]: suggestedAmount(candidate, fromFils(Math.max(left, 0))) });
    }
  };

  const toggleSplit = () => {
    const [first] = chosen;
    let next = amounts;
    if (split) {
      next =
        first && chosen.length === 1
          ? { [first.request.id]: first.suggestion?.amount ?? transaction.remaining }
          : {};
    } else if (first && toFils(first.request.remaining)) {
      next = { [first.request.id]: smaller(transaction.remaining, first.request.remaining) };
    }
    setEdited({ split: !split, amounts: next });
  };

  const pick = (request: RequestSummary) => {
    const known = candidates.find((candidate) => candidate.request.id === request.id);
    if (!known) setAdded([...added, request]);
    if (!(request.id in amounts)) choose(known ?? { request, suggestion: null });
    document.getElementById(`slip-${request.id}`)?.focus();
  };

  const decide = (decision: Decision, leavesList = true) => {
    if (ready) onDecide(decision, leavesList);
  };

  const confirm = () => {
    if (blocker) return;
    decide({
      kind: "confirm",
      allocations: chosen.map(({ request, fils }) => ({
        request_id: request.id,
        amount: fromFils(fils ?? 0),
      })),
    });
  };

  const reject = (requestIds: string[]) => {
    if (requestIds.length === 0 || busy) return;
    const leaves = suggestions.every(({ request }) => requestIds.includes(request.id));
    decide({ kind: "reject", requestIds }, leaves);
    // The button that was pressed disappears with its slip.
    if (!leaves) headingRef.current?.focus();
  };
  const rejectAll = () => reject(suggestions.map(({ request }) => request.id));

  useShortcuts(
    shortcutsOn,
    state === "dismissed"
      ? { confirm: () => decide({ kind: "restore" }) }
      : {
          choose: (digit) => {
            const candidate = candidates[digit - 1];
            if (!candidate) return;
            choose(candidate);
            document.getElementById(`slip-${candidate.request.id}`)?.focus();
          },
          confirm,
          reject: () =>
            reject(chosen.filter(({ suggestion }) => suggestion).map(({ request }) => request.id)),
          rejectAll,
          dismiss: () => decide({ kind: "dismiss" }),
          split: toggleSplit,
          search: () => searchRef.current?.focus(),
        },
  );

  const duplicate = chosen.find(isDuplicate);
  const [single] = chosen;

  return (
    <section aria-labelledby="review-transfer" className="@container grid min-w-0 content-start gap-4">
      <h2 id="review-transfer" ref={headingRef} tabIndex={-1} className="scroll-mt-24 text-lg">
        {t("transfer", {
          position,
          amount: formatAmount(transaction.remaining),
          sender: transaction.sender_name ? isolate(transaction.sender_name) : t("unknownSender"),
        })}
      </h2>

      {transaction.may_repeat && (
        <Notice tone="warning">
          <p className="font-semibold">{t("mayRepeat.title")}</p>
          <p>{t("mayRepeat.body")}</p>
        </Notice>
      )}
      <div className="border-rule bg-surface rounded-md border">
        <StatementRow
          transaction={transaction}
          references={candidates.map(({ request }) => request.reference)}
          amountFits={amountFits}
        />
        {candidates.length > 0 ? (
          <fieldset className="border-field min-w-0 border-t-2 border-dashed">
            <legend className="sr-only">{t(split ? "choosePayers" : "choosePayer")}</legend>
            <ul className="divide-rule divide-y">
              {candidates.map((candidate, index) => {
                const { request, suggestion } = candidate;
                return (
                  <Slip
                    key={request.id}
                    transaction={transaction}
                    request={request}
                    suggestion={suggestion}
                    position={index + 1}
                    codeInNote={findCode(transaction.note, request.reference) !== null}
                    choice={
                      deciding
                        ? {
                            split,
                            chosen: request.id in amounts,
                            amount: amounts[request.id] ?? "",
                            busy,
                            onChoose: () => choose(candidate),
                            onAmount: (amount) => setAmounts({ ...amounts, [request.id]: amount }),
                            onReject: () => reject([request.id]),
                          }
                        : null
                    }
                  />
                );
              })}
            </ul>
          </fieldset>
        ) : (
          <p className="border-field text-ink-soft border-t-2 border-dashed px-4 py-4">
            {t(deciding ? "nothingFits" : "wasDismissed")}
          </p>
        )}
      </div>

      {deciding && (
        <>
          <PayerSearch inputRef={searchRef} onPick={pick} />
          {duplicate && (
            <Notice tone="warning">
              <p className="font-semibold">{t("duplicate.title")}</p>
              <p>{t("duplicate.body", { name: isolate(duplicate.request.payer_name) })}</p>
            </Notice>
          )}
          <div className="border-rule bg-paper sticky bottom-0 grid gap-3 border-t py-3">
            <p role="status" className={cx("text-sm", blocker === "over" ? "text-problem" : "text-ink-soft")}>
              {blocker === "over"
                ? t("blocker.over", { amount: formatAmount(fromFils(-left)) })
                : blocker
                  ? t(`blocker.${blocker}`)
                  : t(left === 0 ? "allAllocated" : "leftToAllocate", {
                      amount: formatAmount(fromFils(left)),
                    })}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                className="min-w-0 break-words max-sm:w-full"
                disabled={blocker !== null}
                aria-disabled={!ready || undefined}
                aria-keyshortcuts={shortcutsOn ? "C" : undefined}
                onClick={confirm}
              >
                {single && !blocker
                  ? chosen.length === 1
                    ? t("confirmOne", {
                        amount: formatAmount(fromFils(total)),
                        name: isolate(single.request.payer_name),
                      })
                    : t("confirmSplit", { amount: formatAmount(fromFils(total)), count: chosen.length })
                  : t("confirm")}
              </Button>
              <Button variant="secondary" aria-pressed={split} onClick={toggleSplit}>
                {t("split")}
              </Button>
              {suggestions.length > 1 && (
                <Button
                  variant="secondary"
                  aria-disabled={!ready || undefined}
                  busy={busy}
                  onClick={rejectAll}
                >
                  {t("rejectAll")}
                </Button>
              )}
              <Button
                variant="danger"
                aria-disabled={!ready || undefined}
                title={t("dismissHint")}
                onClick={() => decide({ kind: "dismiss" })}
              >
                {t("dismiss")}
              </Button>
            </div>
          </div>
        </>
      )}
      {state === "dismissed" && (
        <Button
          className="justify-self-start"
          aria-disabled={!ready || undefined}
          onClick={() => decide({ kind: "restore" })}
        >
          {t("restore")}
        </Button>
      )}
    </section>
  );
}
