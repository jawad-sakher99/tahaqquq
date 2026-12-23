import { useEffect, useRef, type ReactNode } from "react";

/** Takes the focus when a step opens, so keyboard and screen reader users land on the new content. */
export function StepHeading({ children }: { children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <h2 ref={heading} tabIndex={-1} className="text-2xl outline-none">
      {children}
    </h2>
  );
}
