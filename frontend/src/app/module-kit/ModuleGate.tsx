import { Link, Outlet } from 'react-router-dom';
import { Lock, PackageX } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Banner, EmptyState, Skeleton, buttonClasses } from '@/components/ui';
import { useAuth } from '../auth/AuthProvider';
import { Forbidden } from '../auth/guards';
import { PERMISSIONS } from '../auth/permissions';
import { useFormat } from '../i18n/format';
import { useModuleName, useModuleReason, useResolvedModules } from '../useModules';
import type { ResolvedModule } from '../modules';

/** Finds one module (manifest + live status) by key. */
export function useModule(key: string): { module: ResolvedModule | undefined; isLoading: boolean } {
  const { modules, isLoading } = useResolvedModules();
  return { module: modules.find((m) => m.key === key), isLoading };
}

/** Explains what is missing for a degraded / needs_setup module, with a set-up link when the user may use it. */
export function ModuleStatusBanner({ module }: { module: ResolvedModule }) {
  const { t } = useTranslation();
  const reason = useModuleReason()(module);
  const f = useFormat();
  if (module.status === 'degraded') {
    const missing = module.info?.consumes.filter((c) => !c.available) ?? [];
    return (
      <Banner tone="degraded" title={t('common:modules.degraded_title')} className="mb-6">
        <p>{reason}</p>
        {missing.length > 0 && (
          <p className="mt-1">
            {t('common:modules.missing_capabilities')}{' '}
            {f.list(missing.map((c) => t(`common:capabilities.${c.capability}`, { defaultValue: c.capability })))}
          </p>
        )}
      </Banner>
    );
  }
  if (module.status === 'needs_setup') {
    return (
      <Banner
        tone="info"
        title={t('common:modules.needs_setup_title')}
        className="mb-6"
        action={
          module.info?.setup_route ? (
            <Link to={module.info.setup_route} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
              {t('common:modules.set_up')}
            </Link>
          ) : undefined
        }
      >
        {reason}
      </Banner>
    );
  }
  return null;
}

/**
 * Wraps every route of a module. A module that is missing in the API, disabled or not accessible
 * is shown as a calm explanation, never as an error page.
 */
export function ModuleGate({ moduleKey, showBanner = true }: { moduleKey: string; showBanner?: boolean }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const { module, isLoading } = useModule(moduleKey);
  const name = useModuleName();
  const reason = useModuleReason();

  if (isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (!module) {
    return <EmptyState icon={<PackageX />} title={t('common:modules.not_installed_title')} description={t('common:modules.not_installed_body')} />;
  }
  if (module.info && !module.info.can_access) return <Forbidden />;
  if (module.status === 'disabled') {
    return (
      <EmptyState
        icon={<Lock />}
        title={t('common:modules.disabled_title', { name: name(module) })}
        description={reason(module)}
        action={
          can(PERMISSIONS.modulesManage) ? (
            <Link to="/admin/modules" className={buttonClasses({ variant: 'secondary' })}>
              {t('common:modules.manage_modules')}
            </Link>
          ) : undefined
        }
      />
    );
  }
  return (
    <>
      {showBanner && <ModuleStatusBanner module={module} />}
      <Outlet />
    </>
  );
}
