import type { TFunction } from 'i18next';

/** i18n group (`enum.<group>.<value>`) for each enum-valued fact. */
export const ENUM_GROUP: Record<string, string> = {
  purpose_category: 'purpose_category',
  legal_basis: 'legal_basis',
  controller_type: 'controller_type',
  data_subject_categories: 'subject',
  collection_sources: 'source',
  automated_decisions: 'automated',
  access_scope: 'access_scope',
};

/** An ISO-8601 retention duration (P2Y, P18M, P30D …) in words. */
export function retentionLabel(value: string, t: TFunction<'risk'>): string {
  if (value === 'indefinite' || value === 'until_purpose_ends') return t(`retention.${value}`);
  const m = /^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?$/.exec(value);
  if (!m) return value;
  const parts: string[] = [];
  if (m[1]) parts.push(t('retention.years', { count: Number(m[1]) }));
  if (m[2]) parts.push(t('retention.months', { count: Number(m[2]) }));
  if (m[3]) parts.push(t('retention.weeks', { count: Number(m[3]) }));
  if (m[4]) parts.push(t('retention.days', { count: Number(m[4]) }));
  return parts.join(' ') || value;
}

/** Wraps a left-to-right identifier (table.column) so it reads correctly inside Arabic text. */
export function isolate(text: string): string {
  return text ? `\u2066${text}\u2069` : text;
}
