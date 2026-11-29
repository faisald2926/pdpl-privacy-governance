import type { ComponentType, LazyExoticComponent } from 'react';
import type { LucideIcon } from 'lucide-react';
import type { DashboardModule, ModuleInfo } from './api/types';

/** A JSON-like translation tree for one language. */
export type TranslationTree = { [key: string]: string | string[] | TranslationTree };

export interface ModuleRoute {
  /** Relative to /m/<key>. Use '' (or omit) for the module's index page. */
  path?: string;
  /** Prefer React.lazy() so each module is code-split. */
  element: ComponentType | LazyExoticComponent<ComponentType>;
  /** i18n key (in the module namespace) for the breadcrumb of this route. */
  crumbKey?: string;
  /** Permission the user needs to open this route. */
  permission?: string;
}

export interface DashboardCardProps {
  module: ModuleInfo;
  summary: DashboardModule | undefined;
}

/**
 * Frontend contract (docs/architecture.md §5): each module exports this from
 * src/modules/<key>/index.ts. Deleting the folder removes the module from the UI.
 */
export interface ModuleManifest {
  key: string;
  icon: LucideIcon;
  /** Key in the module's own namespace, e.g. 'nav.label' (namespace = module key). */
  navLabelKey: string;
  routes: ModuleRoute[];
  /** Optional custom dashboard card; the shell renders a default card otherwise. */
  dashboardCard?: ComponentType<DashboardCardProps>;
  /**
   * The module is shown on the home page by its own entry in the entries band (a `home-entry.ts`,
   * see homeEntries.ts) instead of a module card, e.g. an assistant that works across modules.
   */
  homeEntry?: boolean;
  i18n: { en: TranslationTree; ar: TranslationTree };
  /** Fallback nav order when the API has no status for the module yet. */
  order?: number;
  /**
   * Optional control the shell renders in the top bar on every page (e.g. the assistant's
   * launcher), shown while the module is usable and the user holds `topbarPermission`.
   */
  topbarAction?: ComponentType | LazyExoticComponent<ComponentType>;
  topbarPermission?: string;
}

const loaded = import.meta.glob<{ default?: ModuleManifest; manifest?: ModuleManifest }>('../modules/*/index.ts', {
  eager: true,
});

function isManifest(value: unknown): value is ModuleManifest {
  if (!value || typeof value !== 'object') return false;
  const m = value as Partial<ModuleManifest>;
  return typeof m.key === 'string' && Array.isArray(m.routes) && typeof m.navLabelKey === 'string' && !!m.i18n;
}

/** All module manifests present in this build, keyed by module key. Invalid exports are skipped. */
export const moduleManifests: ReadonlyMap<string, ModuleManifest> = (() => {
  const map = new Map<string, ModuleManifest>();
  for (const [path, mod] of Object.entries(loaded)) {
    const manifest = mod.default ?? mod.manifest;
    if (!isManifest(manifest)) {
      if (import.meta.env.DEV) console.warn(`[modules] ${path} does not export a valid ModuleManifest; skipped.`);
      continue;
    }
    map.set(manifest.key, manifest);
  }
  return map;
})();

export type ModuleAvailability = 'ready' | 'needs_setup' | 'degraded' | 'disabled' | 'unknown';

/** A module the UI can show: it must exist in both the build (manifest) and the API (info). */
export interface ResolvedModule {
  key: string;
  manifest: ModuleManifest;
  info: ModuleInfo | null;
  status: ModuleAvailability;
  order: number;
}

/**
 * Joins manifests with API status. Modules missing on either side are ignored.
 * While status is loading (or failed), manifests are returned with status 'unknown'.
 */
export function resolveModules(infos: ModuleInfo[] | undefined): ResolvedModule[] {
  if (!infos) {
    return [...moduleManifests.values()]
      .map((manifest) => ({ key: manifest.key, manifest, info: null, status: 'unknown' as const, order: manifest.order ?? 100 }))
      .sort((a, b) => a.order - b.order);
  }
  const result: ResolvedModule[] = [];
  for (const info of infos) {
    const manifest = moduleManifests.get(info.key);
    if (!manifest) continue; // in the API but not in this UI build
    result.push({ key: info.key, manifest, info, status: info.status, order: info.order });
  }
  return result.sort((a, b) => a.order - b.order);
}

export function moduleBasePath(key: string): string {
  return `/m/${key}`;
}
