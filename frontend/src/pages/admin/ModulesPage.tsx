import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Blocks, CircleCheck, CircleDashed, PackageX } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { usePlatformModules } from '@/app/api/hooks';
import type { ModuleInfo } from '@/app/api/types';
import { translateApiKey } from '@/app/i18n';
import { useFormat } from '@/app/i18n/format';
import { moduleBasePath, moduleManifests } from '@/app/modules';
import { Badge, Card, ConfirmDialog, EmptyState, ModuleStatusBadge, PageHeader, Skeleton, Switch, Tooltip, toast } from '@/components/ui';
import { useSetModuleEnabled } from './api';

function ModuleRow({ info, onRequestDisable }: { info: ModuleInfo; onRequestDisable: (m: ModuleInfo) => void }) {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const toggle = useSetModuleEnabled();
  const manifest = moduleManifests.get(info.key);
  const Icon = manifest?.icon ?? Blocks;
  const name = f.l10n(info.name) || info.key;
  const reason = info.reason?.key ? translateApiKey(info.reason.key, info.reason.params, `common:modules.status_hint.${info.status}`) : null;
  const switchId = `module-${info.key}`;

  return (
    <li className="flex flex-col gap-4 px-5 py-5 sm:flex-row sm:items-start">
      <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-line bg-surface-2 text-fg-muted [&_svg]:size-5">
        <Icon aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          {manifest && info.enabled ? (
            <Link to={moduleBasePath(info.key)} className="text-md font-semibold text-fg hover:underline">
              {name}
            </Link>
          ) : (
            <span className="text-md font-semibold text-fg">{name}</span>
          )}
          <ModuleStatusBadge value={info.status} />
          <span dir="ltr" className="text-xs text-fg-subtle">
            {info.key}
          </span>
          {!manifest && (
            <Tooltip content={t('modules.no_ui_help')}>
              <span tabIndex={0}>
                <Badge tone="neutral" variant="outline" icon={<PackageX aria-hidden />}>
                  {t('modules.no_ui')}
                </Badge>
              </span>
            </Tooltip>
          )}
        </div>
        <p className="mt-1 text-sm text-fg-muted">{f.l10n(info.description)}</p>
        {reason && info.status !== 'ready' && <p className="mt-2 text-sm text-fg">{reason}</p>}
        {info.consumes.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-xs text-fg-muted">{t('modules.consumes')}</span>
            {info.consumes.map((c) => (
              <Badge
                key={c.capability}
                tone={c.available ? 'success' : 'neutral'}
                variant={c.available ? 'soft' : 'provisional'}
                icon={c.available ? <CircleCheck aria-hidden /> : <CircleDashed aria-hidden />}
              >
                {t(`common:capabilities.${c.capability}`, { defaultValue: c.capability })}
              </Badge>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center gap-3 sm:pt-1">
        <label htmlFor={switchId} className="text-sm text-fg-muted">
          {info.enabled ? t('modules.enabled') : t('modules.disabled')}
        </label>
        <Switch
          id={switchId}
          checked={info.enabled}
          disabled={toggle.isPending}
          aria-label={t('modules.toggle_label', { name })}
          onCheckedChange={(on) => {
            if (!on) {
              onRequestDisable(info);
              return;
            }
            toggle.mutate({ key: info.key, enabled: true }, { onSuccess: () => toast.success(t('modules.enabled_toast', { name })) });
          }}
        />
      </div>
    </li>
  );
}

export default function ModulesPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const modules = usePlatformModules();
  const toggle = useSetModuleEnabled();
  const [pendingDisable, setPendingDisable] = useState<ModuleInfo | null>(null);
  const list = [...(modules.data ?? [])].sort((a, b) => a.order - b.order);

  return (
    <div>
      <PageHeader title={t('modules.title')} description={t('modules.description')} />
      {modules.isPending ? (
        <Skeleton className="w-full rounded-xl" style={{ height: `${Math.max(1, moduleManifests.size) * 6.5}rem` }} />
      ) : list.length === 0 ? (
        <Card>
          <EmptyState icon={<Blocks />} title={t('modules.empty')} description={t('modules.empty_hint')} />
        </Card>
      ) : (
        <Card>
          <ul className="divide-y divide-line">
            {list.map((m) => (
              <ModuleRow key={m.key} info={m} onRequestDisable={setPendingDisable} />
            ))}
          </ul>
        </Card>
      )}

      <ConfirmDialog
        open={!!pendingDisable}
        onOpenChange={(o) => !o && setPendingDisable(null)}
        tone="danger"
        title={t('modules.disable_title', { name: f.l10n(pendingDisable?.name) })}
        description={t('modules.disable_body')}
        confirmLabel={t('modules.disable')}
        onConfirm={async () => {
          if (!pendingDisable) return;
          await toggle.mutateAsync({ key: pendingDisable.key, enabled: false });
          toast.success(t('modules.disabled_toast', { name: f.l10n(pendingDisable.name) }));
        }}
      />
    </div>
  );
}
