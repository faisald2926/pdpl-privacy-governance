import type { TFunction } from 'i18next';
import type { Formatters } from '@/app/i18n/format';
import type { FlowFactor, FlowNodeData } from '../../api';
import { retentionLabel } from '../../labels';

export const HOME_COUNTRY = 'SA';

/** A country's name in the active language (ISO 3166-1 alpha-2 code as the fallback). */
export function countryName(code: string, locale: string): string {
  try {
    return new Intl.DisplayNames([locale === 'ar' ? 'ar' : 'en'], { type: 'region' }).of(code) ?? code;
  } catch {
    return code;
  }
}

/** The node's main line. */
export function nodeTitle(n: FlowNodeData, t: TFunction<'risk'>, f: Formatters): string {
  const value = typeof n.value === 'string' ? n.value : '';
  switch (n.kind) {
    case 'subject':
      return t(`enum.subject.${value}`, { defaultValue: value });
    case 'volume':
      return typeof n.value === 'number' ? t('flow.volume.count', { formatted: f.number(n.value) }) : t('flow.volume.large');
    case 'source':
      return t(`enum.source.${value}`, { defaultValue: value });
    case 'purpose':
      return f.l10n(n.label) || t('flow.kind.purpose');
    case 'processing':
      return t('flow.processing.title');
    case 'country':
      return n.country ? countryName(n.country, f.locale) : t('flow.country.abroad');
    case 'retention':
      return value ? retentionLabel(value, t) : t('facts.unknown');
    case 'none':
      return n.stage === 'systems' ? t('flow.none.systems') : t('flow.none.recipients');
    default:
      return f.l10n(n.label) || value || n.id;
  }
}

/** The small heading above the title. */
export function nodeKicker(n: FlowNodeData, t: TFunction<'risk'>): string {
  if (n.state === 'unknown') return t('flow.kicker.unknown');
  if (n.state === 'suggested') return t('flow.kicker.suggested');
  if (n.kind === 'recipient') return t(`flow.kicker.recipient_${n.role ?? 'third_party'}`);
  return t(`flow.kicker.${n.kind}`, { defaultValue: n.kind });
}

/** How much a factor weighs: likelihood points, a severity floor or an aggravating step. */
export function factorWeight(factor: FlowFactor, t: TFunction<'risk'>): string {
  if (factor.kind === 'likelihood') return t('factor.points', { count: factor.points ?? 0 });
  if (factor.kind === 'severity_floor') return t('factor.floor', { level: factor.level ?? 0 });
  if (factor.kind === 'aggravating') return t('factor.add', { count: factor.add ?? 0 });
  return t('flow.weight.dpia');
}
