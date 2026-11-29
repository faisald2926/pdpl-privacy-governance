import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { usePlatformModules } from './api/hooks';
import { translateApiKey } from './i18n';
import { pickL10n } from './i18n/format';
import { resolveModules, type ResolvedModule } from './modules';

/**
 * Modules the current user can see: present in this UI build AND reported by the API,
 * with can_access true. While the API is loading or unreachable, manifests are returned with status "unknown".
 */
export function useResolvedModules(): { modules: ResolvedModule[]; isLoading: boolean; isError: boolean } {
  const query = usePlatformModules();
  const modules = useMemo(
    () => resolveModules(query.data).filter((m) => m.info === null || m.info.can_access),
    [query.data],
  );
  return { modules, isLoading: query.isPending, isError: query.isError };
}

/** Translated module name (API name first, then the module's nav label). */
export function useModuleName(): (m: ResolvedModule) => string {
  const { t, i18n } = useTranslation();
  return (m) => {
    const fromApi = m.info ? pickL10n(m.info.name, i18n.language === 'en' ? 'en' : 'ar') : '';
    return fromApi || t(`${m.key}:${m.manifest.navLabelKey}`);
  };
}

/** Human explanation of why a module is not ready (translated reason key from the API, or a generic hint). */
export function useModuleReason(): (m: ResolvedModule) => string {
  const { t } = useTranslation();
  return (m) => {
    if (m.info?.reason?.key) {
      return translateApiKey(m.info.reason.key, m.info.reason.params, `common:modules.status_hint.${m.status}`);
    }
    return t(`common:modules.status_hint.${m.status}`);
  };
}
