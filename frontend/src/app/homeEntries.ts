import type { ComponentType } from 'react';

/**
 * Extension point of the home page: entry cards that are not module cards, such as an
 * assistant that answers questions across modules.
 *
 * To add one, create a file named `home-entry.ts` anywhere under `src/` (for example
 * `src/modules/assistant/home-entry.ts` or `src/features/assistant/home-entry.ts`) whose default
 * export is a `HomeEntry`. The home page renders every entry it finds in its own band, between
 * the privacy posture and the module cards; with no entry the band is not rendered at all.
 * Deleting the file removes the card. Keep the file light (it is loaded with the shell) and
 * lazy-load anything heavy behind the route the card links to.
 */
export interface HomeEntry {
  /** Unique key, e.g. 'assistant'. Also the React key. */
  key: string;
  /** Sort order within the band (lower first). Defaults to 100. */
  order?: number;
  /** How many of the band's columns the card spans at wide widths (1 or 2). Defaults to 2 (full width). */
  span?: 1 | 2;
  /**
   * The card itself. It decides whether to render (permissions, module status) and returns
   * null to hide; it should use `Card` from `@/components/ui` and i18n for every string.
   */
  component: ComponentType;
}

const loaded = import.meta.glob<{ default?: HomeEntry }>('../**/home-entry.ts', { eager: true });

function isEntry(value: unknown): value is HomeEntry {
  if (!value || typeof value !== 'object') return false;
  const e = value as Partial<HomeEntry>;
  return typeof e.key === 'string' && (typeof e.component === 'function' || typeof e.component === 'object');
}

/** Every home entry present in this build, in display order. Invalid exports are skipped. */
export const homeEntries: readonly HomeEntry[] = Object.entries(loaded)
  .flatMap(([path, mod]) => {
    if (isEntry(mod.default)) return [mod.default];
    if (import.meta.env.DEV) console.warn(`[home] ${path} does not export a valid HomeEntry; skipped.`);
    return [];
  })
  .sort((a, b) => (a.order ?? 100) - (b.order ?? 100) || a.key.localeCompare(b.key));
