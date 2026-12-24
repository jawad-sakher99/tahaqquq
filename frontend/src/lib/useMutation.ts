import {
  // eslint-disable-next-line no-restricted-imports -- this is the guard around it
  useMutation as useQueryMutation,
  type MutateOptions,
  type UseMutationOptions,
} from "@tanstack/react-query";
import { useCallback, useRef } from "react";

/** After a success the opposite button may stand in the same place, where the second click of a pair lands. */
const HOLD_MS = 350;

/**
 * Every change in the app goes through here. A second press while the first is under way does nothing, also before
 * the page has redrawn and shows the button as busy. `mutate` tells whether it accepted the press.
 * `thing` names what a change is about, for pages that change several things at the same time.
 */
export function useMutation<Data, Input = void>(
  options: UseMutationOptions<Data, Error, Input>,
  thing?: (input: Input) => unknown,
) {
  const { mutateAsync, ...mutation } = useQueryMutation(options);
  const blockedUntil = useRef(new Map<unknown, number>());
  const thingRef = useRef(thing);

  const mutate = useCallback(
    (input: Input, callbacks?: MutateOptions<Data, Error, Input>): boolean => {
      const key = thingRef.current?.(input);
      const blocked = blockedUntil.current;
      if (performance.now() < (blocked.get(key) ?? 0)) return false;
      blocked.set(key, Infinity);
      // Its own type depends on `Input` in a way that TypeScript cannot follow inside a generic function.
      const send = mutateAsync as (
        input: Input,
        callbacks?: MutateOptions<Data, Error, Input>,
      ) => Promise<Data>;
      send(input, callbacks).then(
        () => blocked.set(key, performance.now() + HOLD_MS),
        () => blocked.delete(key), // The mutation itself holds the error.
      );
      return true;
    },
    [mutateAsync],
  );
  return { ...mutation, mutate };
}
