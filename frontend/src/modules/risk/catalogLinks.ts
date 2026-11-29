import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useModule } from '@/app/module-kit/ModuleGate';

export interface CatalogLinks {
  /** Discovery is installed, switched on and the user may read its catalog. */
  enabled: boolean;
  /** Why the link is greyed out (empty when enabled). */
  reason: string;
  columnUrl: (catalogElementId: string) => string;
  /** The element's table on Discovery's data map, with the column highlighted. */
  mapUrl: (catalogElementId: string) => string;
}

/**
 * Deep links into Discovery's catalog (`/m/discovery/catalog?column_id=…`) and data map
 * (`/m/discovery/map?focus=<column id>`, which focuses the column's table). Modules never import
 * each other: the link is a URL, greyed out with a reason when Discovery is missing, disabled or
 * not open to this user.
 */
export function useCatalogLinks(): CatalogLinks {
  const { t } = useTranslation('risk');
  const { can } = useAuth();
  const { module } = useModule('discovery');
  let reason = '';
  if (!module) reason = t('catalog_link.not_installed');
  else if (module.status === 'disabled') reason = t('catalog_link.disabled');
  else if (!can('discovery.read')) reason = t('catalog_link.no_access');
  return {
    enabled: reason === '',
    reason,
    columnUrl: (id) => `/m/discovery/catalog?column_id=${encodeURIComponent(id)}`,
    mapUrl: (id) => `/m/discovery/map?focus=${encodeURIComponent(id)}`,
  };
}
