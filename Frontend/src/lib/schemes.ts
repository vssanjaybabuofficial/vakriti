// Scheme metadata (labels in three languages) from GET /api/schemes. Never hard-code scheme labels.
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useCallback } from "react";
import { api } from "../api/endpoints";
import type { I18nText, Scheme } from "../api/types";
import { humanize } from "./format";

export function pick(text: I18nText | string | undefined | null, lang: string): string | undefined {
  if (!text) return undefined;
  if (typeof text === "string") return text;
  return text[lang as keyof I18nText] ?? text.en ?? Object.values(text)[0];
}

export function useSchemes() {
  return useQuery({ queryKey: ["schemes"], queryFn: api.schemes, staleTime: 60 * 60 * 1000 });
}

/** Label helpers bound to the current language; fall back to a humanised key while schemes load. */
export function useSchemeLabels() {
  const { i18n } = useTranslation();
  const lang = i18n.resolvedLanguage ?? "en";
  const { data } = useSchemes();
  const find = useCallback((code: string | null | undefined): Scheme | undefined => data?.find((s) => s.code === code), [data]);
  const schemeName = useCallback(
    (code: string | null | undefined) => (code ? pick(find(code)?.display_name, lang) ?? code : "—"),
    [find, lang],
  );
  const fieldLabel = useCallback(
    (code: string | null | undefined, key: string) => {
      const f = find(code)?.fields.find((x) => x.key === key) ?? data?.flatMap((s) => s.fields).find((x) => x.key === key);
      return pick(f?.label, lang) ?? humanize(key);
    },
    [find, data, lang],
  );
  const docLabel = useCallback(
    (code: string | null | undefined, type: string) => {
      const d = find(code)?.documents.find((x) => x.type === type) ?? data?.flatMap((s) => s.documents).find((x) => x.type === type);
      return pick(d?.label, lang) ?? humanize(type);
    },
    [find, data, lang],
  );
  return { schemes: data ?? [], find, schemeName, fieldLabel, docLabel, lang };
}
