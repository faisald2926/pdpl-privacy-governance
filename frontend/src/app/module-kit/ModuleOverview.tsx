import { Link } from 'react-router-dom';
import { CircleCheck, CircleDashed } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Card, CardBody, CardHeader, KeyValueList, ModuleStatusBadge, PageHeader, Skeleton, buttonClasses } from '@/components/ui';
import { useModuleName, useModuleReason } from '../useModules';
import { useModule } from './ModuleGate';

function asList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
}

/**
 * Standard landing page for a module: what it is for (from the module's own i18n namespace)
 * and its live status. Module translations must provide:
 *   overview.purpose (string), overview.does (string[]), overview.needs (string[]), overview.outputs (string[]).
 */
export function ModuleOverview({ moduleKey }: { moduleKey: string }) {
  const { t } = useTranslation([moduleKey, 'common']);
  const { module, isLoading } = useModule(moduleKey);
  const name = useModuleName();
  const reason = useModuleReason();

  if (isLoading || !module) return <Skeleton className="h-48 w-full" />;
  const Icon = module.manifest.icon;
  const does = asList(t('overview.does', { ns: moduleKey, returnObjects: true }));
  const needs = asList(t('overview.needs', { ns: moduleKey, returnObjects: true }));
  const outputs = asList(t('overview.outputs', { ns: moduleKey, returnObjects: true }));
  const consumes = module.info?.consumes ?? [];

  return (
    <div>
      <PageHeader
        icon={<Icon />}
        title={name(module)}
        description={t('overview.purpose', { ns: moduleKey })}
        meta={<ModuleStatusBadge value={module.status} />}
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title={t('common:modules.overview.what_it_does')} />
          <CardBody>
            <ul className="flex flex-col gap-3">
              {does.map((item) => (
                <li key={item} className="flex gap-3 text-base text-fg">
                  <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
            <div className="mt-6 grid gap-6 border-t border-line pt-5 sm:grid-cols-2">
              <div>
                <h3 className="text-sm font-semibold text-fg">{t('common:modules.overview.what_it_needs')}</h3>
                <ul className="mt-2 flex flex-col gap-1.5 text-sm text-fg-muted">
                  {needs.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="text-sm font-semibold text-fg">{t('common:modules.overview.what_it_produces')}</h3>
                <ul className="mt-2 flex flex-col gap-1.5 text-sm text-fg-muted">
                  {outputs.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title={t('common:modules.overview.live_status')} />
          <CardBody className="flex flex-col gap-4">
            <KeyValueList
              items={[
                { key: 'status', label: t('common:modules.overview.status'), value: <ModuleStatusBadge value={module.status} /> },
                {
                  key: 'reason',
                  label: t('common:modules.overview.detail'),
                  value: module.status === 'ready' ? t('common:modules.status_hint.ready') : reason(module),
                },
              ]}
            />
            {consumes.length > 0 && (
              <div>
                <h3 className="text-sm font-semibold text-fg">{t('common:modules.overview.connections')}</h3>
                <ul className="mt-2 flex flex-col gap-2">
                  {consumes.map((c) => (
                    <li key={c.capability} className="flex items-center gap-2 text-sm">
                      {c.available ? (
                        <CircleCheck aria-hidden className="size-4 text-success" />
                      ) : (
                        <CircleDashed aria-hidden className="size-4 text-fg-subtle" />
                      )}
                      <span className="text-fg">{t(`common:capabilities.${c.capability}`, { defaultValue: c.capability })}</span>
                      <span className="ms-auto text-xs text-fg-muted">
                        {c.available ? t('common:modules.overview.connected') : t('common:modules.overview.not_connected')}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {module.status === 'needs_setup' && module.info?.setup_route && (
              <Link to={module.info.setup_route} className={buttonClasses({ variant: 'primary', className: 'self-start' })}>
                {t('common:modules.set_up')}
              </Link>
            )}
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
