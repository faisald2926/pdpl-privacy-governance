import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { L10n, Locale } from '../api/types';

/**
 * Intl locales. Data uses Latin digits in both languages for clarity (nu-latn),
 * and Arabic dates use the Gregorian calendar so records line up with audit timestamps.
 */
const INTL_LOCALE: Record<Locale, string> = {
  ar: 'ar-SA-u-nu-latn-ca-gregory',
  en: 'en-GB-u-nu-latn',
};

export function intlLocale(locale: Locale): string {
  return INTL_LOCALE[locale];
}

export function pickL10n(text: L10n | string | null | undefined, locale: Locale): string {
  if (text == null) return '';
  if (typeof text === 'string') return text;
  return text[locale] ?? text.en ?? text.ar ?? '';
}

export interface Formatters {
  locale: Locale;
  number: (value: number, options?: Intl.NumberFormatOptions) => string;
  compact: (value: number) => string;
  percent: (ratio: number, fractionDigits?: number) => string;
  bytes: (value: number | null | undefined) => string;
  date: (value: string | Date | null | undefined) => string;
  dateTime: (value: string | Date | null | undefined) => string;
  relative: (value: string | Date | null | undefined) => string;
  l10n: (text: L10n | string | null | undefined) => string;
  list: (items: string[]) => string;
}

function toDate(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function createFormatters(locale: Locale): Formatters {
  const tag = intlLocale(locale);
  const numberFmt = new Intl.NumberFormat(tag);
  const compactFmt = new Intl.NumberFormat(tag, { notation: 'compact', maximumFractionDigits: 1 });
  const dateFmt = new Intl.DateTimeFormat(tag, { year: 'numeric', month: 'short', day: 'numeric' });
  const dateTimeFmt = new Intl.DateTimeFormat(tag, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
  const relFmt = new Intl.RelativeTimeFormat(tag, { numeric: 'auto' });

  return {
    locale,
    number: (value, options) => (options ? new Intl.NumberFormat(tag, options).format(value) : numberFmt.format(value)),
    compact: (value) => compactFmt.format(value),
    percent: (ratio, fractionDigits = 0) =>
      new Intl.NumberFormat(tag, { style: 'percent', maximumFractionDigits: fractionDigits }).format(ratio),
    bytes: (value) => {
      if (value == null) return '—';
      const units = ['byte', 'kilobyte', 'megabyte', 'gigabyte', 'terabyte'] as const;
      let v = value;
      let i = 0;
      while (v >= 1024 && i < units.length - 1) {
        v /= 1024;
        i += 1;
      }
      return new Intl.NumberFormat(tag, { style: 'unit', unit: units[i], unitDisplay: 'short', maximumFractionDigits: 1 }).format(v);
    },
    date: (value) => {
      const d = toDate(value);
      return d ? dateFmt.format(d) : '—';
    },
    dateTime: (value) => {
      const d = toDate(value);
      return d ? dateTimeFmt.format(d) : '—';
    },
    relative: (value) => {
      const d = toDate(value);
      if (!d) return '—';
      const seconds = Math.round((d.getTime() - Date.now()) / 1000);
      const abs = Math.abs(seconds);
      if (abs < 60) return relFmt.format(seconds, 'second');
      if (abs < 3600) return relFmt.format(Math.round(seconds / 60), 'minute');
      if (abs < 86400) return relFmt.format(Math.round(seconds / 3600), 'hour');
      if (abs < 86400 * 30) return relFmt.format(Math.round(seconds / 86400), 'day');
      return dateFmt.format(d);
    },
    l10n: (text) => pickL10n(text, locale),
    list: (list) => new Intl.ListFormat(tag, { style: 'short', type: 'conjunction' }).format(list),
  };
}

/** Locale-aware formatters for the active language. */
export function useFormat(): Formatters {
  const { i18n } = useTranslation();
  const locale: Locale = i18n.language === 'en' ? 'en' : 'ar';
  return useMemo(() => createFormatters(locale), [locale]);
}
