import { useTranslation } from "react-i18next";
import { Stamp } from "@/components/Stamp";
import type { CollectionStatus } from "./api";

const INKS = { draft: "review", open: "matched", closed: "neutral" } as const;

export function StatusStamp({ status }: { status: CollectionStatus }) {
  const { t } = useTranslation("collections");
  return <Stamp ink={INKS[status]}>{t(`status.${status}`)}</Stamp>;
}
