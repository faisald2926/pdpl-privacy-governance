import { Fragment, useMemo, useState } from 'react';
import { Lock, RotateCcw, Save } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { Permission, Role } from '@/app/api/types';
import { useFormat } from '@/app/i18n/format';
import { useModuleName, useResolvedModules } from '@/app/useModules';
import { Banner, Button, Card, Checkbox, EmptyState, PageHeader, Skeleton, Tooltip, toast } from '@/components/ui';
import { usePermissions, useRoles, useSetRolePermissions } from './api';

/** The admin role keeps every permission so the platform can never lock itself out. */
const LOCKED_ROLE = 'admin';

export default function RolesPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const roles = useRoles();
  const permissions = usePermissions();
  const save = useSetRolePermissions();
  const { modules } = useResolvedModules();
  const moduleName = useModuleName();
  // Local edits: role key -> full permission list.
  const [draft, setDraft] = useState<Record<string, string[]>>({});

  const groups = useMemo(() => {
    const map = new Map<string, Permission[]>();
    for (const p of permissions.data ?? []) {
      const list = map.get(p.module) ?? [];
      list.push(p);
      map.set(p.module, list);
    }
    // Core first, then modules in nav order, then anything unknown.
    const order = ['core', ...modules.map((m) => m.key)];
    return [...map.entries()].sort(([a], [b]) => {
      const ia = order.indexOf(a);
      const ib = order.indexOf(b);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
  }, [permissions.data, modules]);

  const groupLabel = (key: string) => {
    if (key === 'core') return t('roles.core_group');
    const m = modules.find((x) => x.key === key);
    return m ? moduleName(m) : key;
  };

  const effective = (role: Role) => draft[role.key] ?? role.permissions;
  const changedRoles = (roles.data ?? []).filter((r) => {
    const d = draft[r.key];
    if (!d) return false;
    const a = [...d].sort().join('|');
    const b = [...r.permissions].sort().join('|');
    return a !== b;
  });

  const toggle = (role: Role, perm: string, on: boolean) => {
    const current = effective(role);
    setDraft((prev) => ({ ...prev, [role.key]: on ? [...new Set([...current, perm])] : current.filter((p) => p !== perm) }));
  };

  const onSave = async () => {
    for (const role of changedRoles) {
      await save.mutateAsync({ key: role.key, permissions: draft[role.key] ?? role.permissions });
    }
    setDraft({});
    toast.success(t('roles.saved', { count: changedRoles.length }));
  };

  const loading = roles.isPending || permissions.isPending;
  const roleList = roles.data ?? [];

  return (
    <div>
      <PageHeader
        title={t('roles.title')}
        description={t('roles.description')}
        actions={
          <>
            <Button variant="secondary" icon={<RotateCcw aria-hidden className="size-4" />} disabled={changedRoles.length === 0 || save.isPending} onClick={() => setDraft({})}>
              {t('roles.discard')}
            </Button>
            <Button icon={<Save aria-hidden className="size-4" />} disabled={changedRoles.length === 0} loading={save.isPending} onClick={() => void onSave()}>
              {changedRoles.length > 0 ? t('roles.save_n', { count: changedRoles.length }) : t('roles.save')}
            </Button>
          </>
        }
      />

      <Banner tone="info" className="mb-5">
        {t('roles.least_privilege')}
      </Banner>

      {loading ? (
        <Skeleton className="h-96 w-full rounded-xl" />
      ) : groups.length === 0 ? (
        <Card>
          <EmptyState title={t('roles.empty')} />
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="max-h-[min(72vh,820px)] overflow-auto">
            <table className="w-full border-separate border-spacing-0 text-base">
              <caption className="sr-only">{t('roles.title')}</caption>
              <thead>
                <tr>
                  <th scope="col" className="sticky start-0 top-0 z-20 min-w-64 border-b border-line bg-surface-2 px-4 py-3 text-start text-xs font-medium text-fg-muted">
                    {t('roles.permission')}
                  </th>
                  {roleList.map((role) => (
                    <th key={role.key} scope="col" className="sticky top-0 z-10 min-w-32 border-b border-s border-line bg-surface-2 px-3 py-3 text-center align-bottom">
                      <span className="flex flex-col items-center gap-0.5">
                        <span className="text-sm font-semibold text-fg">{f.l10n(role.name) || role.key}</span>
                        <span className="num text-2xs font-normal text-fg-subtle">
                          {t('roles.granted_count', { count: effective(role).length, formatted: f.number(effective(role).length) })}
                        </span>
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {groups.map(([group, perms]) => (
                  <Fragment key={group}>
                    <tr>
                      <th
                        scope="colgroup"
                        colSpan={roleList.length + 1}
                        className="sticky start-0 border-b border-line bg-surface px-4 pt-5 pb-2 text-start text-sm font-semibold text-primary-strong"
                      >
                        {groupLabel(group)}
                      </th>
                    </tr>
                    {perms.map((perm) => (
                      <tr key={perm.key} className="group">
                        <th scope="row" className="sticky start-0 z-[1] border-b border-line bg-surface px-4 py-2.5 text-start font-normal group-hover:bg-surface-2">
                          <span className="flex flex-col">
                            <span className="text-fg">{f.l10n(perm.name) || perm.key}</span>
                            <span dir="ltr" className="text-start text-xs text-fg-subtle">
                              {perm.key}
                            </span>
                          </span>
                        </th>
                        {roleList.map((role) => {
                          const locked = role.key === LOCKED_ROLE;
                          const checked = locked || effective(role).includes(perm.key);
                          const changed = !locked && draft[role.key] !== undefined && checked !== role.permissions.includes(perm.key);
                          const label = t('roles.toggle_label', { permission: f.l10n(perm.name) || perm.key, role: f.l10n(role.name) || role.key });
                          return (
                            <td key={role.key} className={`border-b border-s border-line px-3 py-2.5 text-center ${changed ? 'bg-primary-soft' : 'group-hover:bg-surface-2'}`}>
                              <span className="inline-flex items-center justify-center">
                                {locked ? (
                                  <Tooltip content={t('roles.admin_locked')}>
                                    <span tabIndex={0} aria-label={`${label}: ${t('roles.admin_locked')}`} className="inline-flex items-center gap-1 text-fg-subtle">
                                      <Checkbox checked disabled aria-hidden tabIndex={-1} />
                                      <Lock aria-hidden className="size-3" />
                                    </span>
                                  </Tooltip>
                                ) : (
                                  <Checkbox aria-label={label} checked={checked} onCheckedChange={(v) => toggle(role, perm.key, v === true)} />
                                )}
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
