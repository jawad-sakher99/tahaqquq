import { useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { useMutation } from "@/lib/useMutation";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError } from "@/lib/api";
import { formatAmount, isolate } from "@/lib/format";
import { useErrorMessage } from "@/lib/useErrorMessage";
import {
  organisationPath,
  reviewKey,
  useRefreshOrganisation,
  type ReviewList,
  type ReviewState,
  type Transaction,
} from "./api";
import { fromFils, toFils } from "./fils";

export type Decision =
  | { kind: "confirm"; allocations: { request_id: string; amount: string }[] }
  | { kind: "reject"; requestIds: string[] }
  | { kind: "dismiss" }
  | { kind: "restore" };

interface Action {
  decision: Decision;
  transaction: Transaction;
  from: ReviewState;
}

interface Undo {
  amount: string;
  kind: "confirm" | "dismiss" | "restore";
  allocationIds: string[];
  transaction: Transaction;
  from: ReviewState;
}

interface Outcome {
  text: string;
  failed: boolean;
  undo: Undo | null;
}

/**
 * Sends decisions while the treasurer already looks at the next transfer. A decided transfer is hidden until the
 * server answers; if the server refuses, it is back in the list and the message names it.
 */
export function useReviewActions(
  organisationId: string,
  onUndone: (state: ReviewState, transactionId: string | null) => void,
) {
  const { t } = useTranslation("review");
  const errorMessage = useErrorMessage("review");
  const queryClient = useQueryClient();
  const refresh = useRefreshOrganisation(organisationId);
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const root = organisationPath(organisationId);

  const names = (transaction: Transaction, amount = transaction.remaining) => ({
    amount: formatAmount(amount),
    sender: transaction.sender_name ? isolate(transaction.sender_name) : t("unknownSender"),
  });

  const explain = (error: unknown) =>
    error instanceof ApiError && error.status === 409
      ? t([`errors.${error.code}`, "errors.changed"])
      : errorMessage(error);

  const show = (transactionId: string) =>
    setHidden((current) => new Set([...current].filter((id) => id !== transactionId)));

  /** Takes the decided suggestions out of the cached lists, so nothing flashes back before the refresh arrives. */
  const forget = ({ decision, transaction }: Action) =>
    queryClient.setQueriesData<InfiniteData<ReviewList>>(
      { queryKey: [...reviewKey(organisationId), "list"] },
      (data) =>
        data && {
          ...data,
          pages: data.pages.map((page) => ({
            ...page,
            items: page.items.flatMap((item) => {
              if (item.transaction.id !== transaction.id) return [item];
              if (decision.kind !== "reject") return [];
              const suggestions = item.suggestions.filter(
                ({ request }) => !decision.requestIds.includes(request.id),
              );
              return suggestions.length > 0 ? [{ ...item, suggestions }] : [];
            }),
          })),
        },
    );

  const decide = useMutation(
    {
      // Without a connection, fail at once. A decision must not be sent later behind the user's back.
      networkMode: "always",
      mutationFn: async ({ decision, transaction }: Action): Promise<string[]> => {
        const path = `${root}/review/${transaction.id}/${decision.kind}`;
        if (decision.kind === "confirm") {
          const { allocations } = decision;
          const result = await api<{ allocation_ids: string[] }>(path, {
            method: "POST",
            body: { allocations },
          });
          return result.allocation_ids;
        }
        const body = decision.kind === "reject" ? { request_ids: decision.requestIds } : undefined;
        await api<undefined>(path, { method: "POST", body });
        return [];
      },
      onSuccess: (allocationIds, action) => {
        const { decision, transaction, from } = action;
        forget(action);
        const amount =
          decision.kind === "confirm"
            ? fromFils(decision.allocations.reduce((sum, share) => sum + (toFils(share.amount) ?? 0), 0))
            : transaction.remaining;
        setOutcome({
          text: t(`outcome.${decision.kind}`, names(transaction, amount)),
          failed: false,
          undo:
            decision.kind === "reject"
              ? null
              : { kind: decision.kind, allocationIds, transaction, from, amount },
        });
      },
      onError: (error, { transaction }) =>
        setOutcome({
          text: t("outcome.failed", { ...names(transaction), reason: explain(error) }),
          failed: true,
          undo: null,
        }),
      onSettled: (_ids, _error, { transaction }) => {
        show(transaction.id);
        void refresh();
      },
      // The next transfer can be decided while this one is saved, but nobody decides twice about the same one.
    },
    ({ transaction }) => transaction.id,
  );

  const undo = useMutation({
    networkMode: "always",
    mutationFn: async (action: Undo) => {
      if (action.kind === "confirm") {
        for (const [index, id] of action.allocationIds.entries()) {
          await api<undefined>(`${root}/allocations/${id}/reverse`, { method: "POST" }).catch(
            (error: unknown) => {
              // Someone else undid this part. The other parts of the split still have to follow.
              if (!(error instanceof ApiError && error.code === "already_reversed")) throw error;
            },
          );
          // If a later one fails, the next try continues with what is left.
          const allocationIds = action.allocationIds.slice(index + 1);
          setOutcome((current) => current && { ...current, undo: { ...action, allocationIds } });
        }
      } else {
        const opposite = action.kind === "dismiss" ? "restore" : "dismiss";
        await api<undefined>(`${root}/review/${action.transaction.id}/${opposite}`, { method: "POST" });
      }
    },
    onSuccess: async (_result, { kind, transaction, from, amount }) => {
      await refresh();
      // Dismissing closed the suggestions. The next matching run brings them back, so there is nothing to open yet.
      const later = kind === "dismiss" && from === "suggested";
      const text = t(later ? "outcome.undoneDismiss" : "outcome.undone", names(transaction, amount));
      setOutcome({ text, failed: false, undo: null });
      onUndone(from, later ? null : transaction.id);
    },
    onError: (error) => {
      setOutcome((current) => ({ text: explain(error), failed: true, undo: current?.undo ?? null }));
      void refresh();
    },
  });

  const busy = decide.isPending || hidden.size > 0 || undo.isPending;

  return {
    hidden,
    outcome,
    busy,
    /** False when this transfer is already being decided. */
    decide: (action: Action, leavesList: boolean) => {
      if (!decide.mutate(action)) return false;
      if (leavesList) setHidden((current) => new Set(current).add(action.transaction.id));
      return true;
    },
    undoLast: () => {
      if (outcome?.undo && !busy) undo.mutate(outcome.undo);
    },
  };
}
