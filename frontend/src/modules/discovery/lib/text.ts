import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { isApiError } from '@/app/apiClient';
import { translateApiKey } from '@/app/i18n';
import { useFormat } from '@/app/i18n/format';
import { useTaxonomy } from '../api';
import type { Params, ReasonRef } from '../types';

const NS = 'discovery';
const RATIO_PARAMS = new Set(['share', 'rate', 'null_rate', 'strength']);
const COUNT_PARAMS = new Set(['checked', 'passed', 'failed', 'matched', 'documents', 'count', 'sample', 'median_age', 'median_length']);

/** Bilingual names of taxonomy types, flags and domains, from /taxonomy. */
export function useTaxonomyNames() {
  const taxonomy = useTaxonomy();
  const f = useFormat();
  const { t } = useTranslation(NS);
  return useMemo(() => {
    const types = new Map((taxonomy.data?.types ?? []).map((x) => [x.key, x] as const));
    const flags = new Map((taxonomy.data?.flags ?? []).map((x) => [x.key, x] as const));
    const domains = new Map((taxonomy.data?.domains ?? []).map((x) => [x.key, x] as const));
    return {
      taxonomy: taxonomy.data,
      typeName: (key: string | null | undefined) => {
        if (!key) return '—';
        const spec = types.get(key);
        return spec ? f.l10n({ en: spec.en, ar: spec.ar }) : key;
      },
      flagName: (key: string) => {
        const spec = flags.get(key);
        return spec ? f.l10n({ en: spec.en, ar: spec.ar }) : t(`flags.${key}`, { defaultValue: key });
      },
      /** A flag or a type key, whichever it is. */
      keyName: (key: string) => {
        const flag = flags.get(key);
        if (flag) return f.l10n({ en: flag.en, ar: flag.ar });
        const spec = types.get(key);
        return spec ? f.l10n({ en: spec.en, ar: spec.ar }) : t(`flags.${key}`, { defaultValue: key });
      },
      domainName: (key: string | null | undefined) => {
        if (!key) return '—';
        const spec = domains.get(key);
        return spec ? f.l10n({ en: spec.en, ar: spec.ar }) : key;
      },
    };
  }, [taxonomy.data, f, t]);
}

/** Translates reason keys emitted by the classifier, the referee and the quality engine. */
export function useReasonText() {
  const { t } = useTranslation(NS);
  const f = useFormat();
  const names = useTaxonomyNames();

  const formatParams = useCallback(
    (params: Params | undefined, extra: Params = {}): Record<string, unknown> => {
      const out: Record<string, unknown> = { ...extra };
      for (const [key, raw] of Object.entries({ ...(params ?? {}), ...extra })) {
        if (raw === null || raw === undefined) continue;
        if (typeof raw === 'number' && RATIO_PARAMS.has(key)) out[key] = f.percent(raw, raw < 0.1 && raw > 0 ? 1 : 0);
        else if (typeof raw === 'number' && COUNT_PARAMS.has(key)) out[key] = f.number(raw);
        else if (key === 'type' || key === 'target_type') out[key] = names.typeName(String(raw));
        else if (key === 'origin') out[key] = t(`origins.${String(raw)}`, { defaultValue: String(raw) });
        else if (key === 'check') out[key] = t(`checks.${String(raw)}`, { defaultValue: String(raw) });
        else if (key === 'producer') out[key] = t(`producers.${String(raw)}`, { defaultValue: String(raw) });
        else if (key === 'error') out[key] = t(`ai_errors.${String(raw)}`, { defaultValue: String(raw) });
        else if (key === 'types' && typeof raw === 'string')
          out[key] = f.list(raw.split(',').map((s) => names.typeName(s.trim())));
        else out[key] = raw;
      }
      return out;
    },
    [f, names, t],
  );

  return useCallback(
    (reason: ReasonRef | null | undefined, rule?: string): string => {
      if (!reason) return '';
      const key = reason.key;
      const params = reason.params ?? {};
      if (key.startsWith('referee.')) {
        return t(`referee.${key.slice('referee.'.length)}`, { ...formatParams(params), defaultValue: key });
      }
      const extra: Params = {};
      if (rule && (key === 'checksum_pass' || key === 'checksum_partial') && params.check === undefined) extra.check = rule;
      const candidates: string[] = [];
      if (rule && key === 'pattern_match') candidates.push(`reasons.pattern_${rule}`);
      candidates.push(`reasons.${key}`);
      return t(candidates, { ...formatParams(params, extra), defaultValue: key.replace(/_/g, ' ') });
    },
    [t, formatParams],
  );
}

/** Text for a quality issue, restriction or value reason (`quality.*`, `restrictions.*`, `value_reasons.*`).
 * A `types` parameter lists taxonomy keys (special-category flags or column types): each is shown by
 * its name in the active language, never as a raw key. */
export function useFindingText() {
  const { t } = useTranslation(NS);
  const f = useFormat();
  const names = useTaxonomyNames();
  return useCallback(
    (group: 'quality' | 'restrictions' | 'value_reasons', key: string, params: Params = {}): string => {
      const values: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(params)) {
        if (v === null || v === undefined) continue;
        if (typeof v === 'number' && (k === 'rate' || k === 'share')) values[k] = f.percent(v, v < 0.1 && v > 0 ? 1 : 0);
        else if (typeof v === 'number') values[k] = f.number(v);
        else if (k === 'types' && typeof v === 'string') values[k] = f.list(v.split(',').map((s) => names.keyName(s.trim())));
        else values[k] = v;
      }
      return t(`${group}.${key}`, { ...values, defaultValue: key.replace(/_/g, ' ') });
    },
    [t, f, names],
  );
}

/** A module error (discovery_*) is translated here; anything else falls back to the core errors. */
export function useErrorText() {
  const { t } = useTranslation(NS);
  return useCallback(
    (error: unknown): string => {
      if (isApiError(error)) {
        const local = t(`errors.${error.code}`, { defaultValue: '' });
        if (local) return local;
        return translateApiKey(error.messageKey, error.params);
      }
      return t('errors.unknown');
    },
    [t],
  );
}

/** Translates a connector error code returned inside a connection check (e.g. "auth_failed"). */
export function useConnectorErrorText() {
  const { t } = useTranslation(NS);
  return useCallback(
    (code: string | null | undefined) =>
      code ? t(`errors.discovery_${code}`, { defaultValue: t('errors.discovery_connection_failed') }) : '',
    [t],
  );
}
