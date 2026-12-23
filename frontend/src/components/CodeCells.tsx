import { cx } from "@/lib/cx";

/**
 * A reference code in one box per character, like the account number on a paper bank slip. People copy it by
 * hand into a transfer note, and separate boxes make a wrong or missing character easy to see.
 */
export function CodeCells({ code, className }: { code: string; className?: string }) {
  return (
    <span role="img" aria-label={code} dir="ltr" className={cx("inline-flex items-center", className)}>
      {Array.from(code, (character, index) =>
        character === "-" ? (
          <span key={index} aria-hidden className="bg-carbon mx-1.5 h-0.5 w-2" />
        ) : (
          <span
            key={index}
            aria-hidden
            className="border-carbon bg-surface text-carbon -ms-px grid h-11 w-8 place-items-center border text-xl font-semibold sm:w-9"
          >
            {character}
          </span>
        ),
      )}
    </span>
  );
}
