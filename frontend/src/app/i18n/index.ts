import i18n, { type Resource } from 'i18next';
import { initReactI18next } from 'react-i18next';
import type { Locale } from '../api/types';
import { moduleManifests } from '../modules';

/** Core namespaces live in src/i18n/<lang>/<namespace>.json. */
const coreFiles = import.meta.glob<Record<string, unknown>>('../../i18n/*/*.json', { eager: true, import: 'default' });

export const LOCALES: readonly Locale[] = ['ar', 'en'];
export const DEFAULT_LOCALE: Locale = 'ar';
const STORAGE_KEY = 'mizan.locale';

function buildResources(): { resources: Resource; namespaces: string[] } {
  const resources: Resource = { ar: {}, en: {} };
  const namespaces = new Set<string>();
  for (const [path, data] of Object.entries(coreFiles)) {
    const match = /\/i18n\/(ar|en)\/([\w-]+)\.json$/.exec(path);
    if (!match) continue;
    const [, lang, ns] = match as unknown as [string, Locale, string];
    (resources[lang] as Record<string, unknown>)[ns] = data;
    namespaces.add(ns);
  }
  // Each module's translations become a namespace named after the module key.
  for (const manifest of moduleManifests.values()) {
    for (const lang of LOCALES) {
      (resources[lang] as Record<string, unknown>)[manifest.key] = manifest.i18n[lang];
    }
    namespaces.add(manifest.key);
  }
  return { resources, namespaces: [...namespaces] };
}

export function readStoredLocale(): Locale {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : DEFAULT_LOCALE;
  } catch {
    return DEFAULT_LOCALE;
  }
}

export function directionOf(locale: Locale): 'rtl' | 'ltr' {
  return locale === 'ar' ? 'rtl' : 'ltr';
}

function applyDocumentLocale(locale: Locale): void {
  const root = document.documentElement;
  root.lang = locale;
  root.dir = directionOf(locale);
}

const { resources, namespaces } = buildResources();
export const NAMESPACES = namespaces;

void i18n.use(initReactI18next).init({
  resources,
  lng: readStoredLocale(),
  fallbackLng: { ar: ['en'], en: ['ar'], default: [DEFAULT_LOCALE] },
  supportedLngs: [...LOCALES],
  ns: namespaces,
  defaultNS: 'common',
  interpolation: { escapeValue: false },
  returnNull: false,
  react: { useSuspense: false },
});

applyDocumentLocale(i18n.language as Locale);
i18n.on('languageChanged', (lng) => {
  const locale: Locale = lng === 'en' ? 'en' : 'ar';
  applyDocumentLocale(locale);
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {
    /* storage unavailable */
  }
});

export function currentLocale(): Locale {
  return i18n.language === 'en' ? 'en' : 'ar';
}

/**
 * Translates an API message key such as "errors.invalid_credentials" or
 * "discovery.status.no_source". The first segment is used as the namespace when it is one.
 */
export function translateApiKey(key: string, params?: Record<string, unknown> | null, fallbackKey = 'errors:unknown'): string {
  const dot = key.indexOf('.');
  const first = dot > 0 ? key.slice(0, dot) : '';
  const qualified = first && namespaces.includes(first) ? `${first}:${key.slice(dot + 1)}` : key;
  const fallback = i18n.t(fallbackKey);
  return i18n.t(qualified, { ...(params ?? {}), defaultValue: fallback });
}

export default i18n;
