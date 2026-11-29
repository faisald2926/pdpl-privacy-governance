import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Inbox, Link2, Lock, Plug, ShieldCheck, ShieldX, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAiStatus, useDashboard } from '@/app/api/hooks';
import type { AuditItem, DashboardModule, Kpi } from '@/app/api/types';
import { useAuth } from '@/app/auth/AuthProvider';
import { PERMISSIONS } from '@/app/auth/permissions';
import { intlLocale, useFormat } from '@/app/i18n/format';
import { homeEntries } from '@/app/homeEntries';
import { TraceAccent } from '@/app/layout/Logo';
import { moduleBasePath, moduleManifests, type ResolvedModule } from '@/app/modules';
import { useModuleName, useModuleReason, useResolvedModules } from '@/app/useModules';
import {
  Banner,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ModuleStatusBadge,
  PageHeader,
  Skeleton,
  Timeline,
  buttonClasses,
  cn,
  type StatTone,
} from '@/components/ui';
import { useAuditVerify, useSettings } from './admin/api';
import { AuditActionLabel } from './admin/auditFormat';

function greetingKey(date: Date): string {
  const h = date.getHours();
  if (h < 12) return 'greeting.morning';
  if (h < 18) return 'greeting.afternoon';
  return 'greeting.evening';
}

const kpiTone: Record<string, StatTone> = { neutral: 'neutral', good: 'good', warning: 'warning', danger: 'danger' };
const toneBar: Record<StatTone, string> = { neutral: 'bg-line-strong', good: 'bg-success', warning: 'bg-warning', danger: 'bg-danger' };
const statusSegment: Record<string, string> = {
  ready: 'bg-success',
  degraded: 'bg-warning',
  needs_setup: 'bg-info',
  disabled: 'bg-line-strong',
  unknown: 'bg-surface-3',
};

/** One fact in the posture strip. */
function PostureFact({ label, children, sub, className }: { label: string; children: ReactNode; sub?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5 bg-surface px-5 py-4', className)}>
      <p className="text-sm text-fg-muted">{label}</p>
      <div className="min-w-0 text-fg">{children}</div>
      {sub && <div className="text-xs text-fg-muted">{sub}</div>}
    </div>
  );
}

function PostureSummary({ modules, pendingTotal, loading }: { modules: ResolvedModule[]; pendingTotal: number | undefined; loading: boolean }) {
  const { t } = useTranslation('dashboard');
  const f = useFormat();
  const { can, user } = useAuth();
  const ai = useAiStatus(!!user);
  const canAudit = can(PERMISSIONS.auditRead);
  const verify = useAuditVerify(canAudit);
  const settings = useSettings();
  const ready = modules.filter((m) => m.status === 'ready').length;
  const aiConnected = !!ai.data?.connected;
  const modelsInUse = new Set(Object.values(ai.data?.active ?? {})).size;

  return (
    <Card as="section" aria-labelledby="posture-title" className="mb-8 overflow-hidden">
      <CardHeader level={2} title={<span id="posture-title">{t('posture.title')}</span>} description={t('posture.description')} />
      {/* gap-px over a line-coloured background draws hairlines between facts at every breakpoint */}
      <div className="grid gap-px border-t border-line bg-line sm:grid-cols-2 xl:grid-cols-4">
        <PostureFact label={t('posture.review_queue')} sub={t('posture.review_queue_sub')}>
          {loading || pendingTotal === undefined ? (
            <Skeleton className="h-8 w-16" />
          ) : (
            <span className="num text-3xl font-semibold">{f.number(pendingTotal)}</span>
          )}
        </PostureFact>

        <PostureFact
          label={t('posture.modules')}
          sub={
            <span className="flex flex-wrap gap-x-3 gap-y-1">
              {(['ready', 'degraded', 'needs_setup', 'disabled'] as const).map((s) => {
                const n = modules.filter((m) => m.status === s).length;
                if (!n) return null;
                return (
                  <span key={s} className="inline-flex items-center gap-1.5">
                    <span aria-hidden className={cn('size-2 rounded-full', statusSegment[s])} />
                    {t(`labels:module_status.${s}`)} <span className="num">{f.number(n)}</span>
                  </span>
                );
              })}
            </span>
          }
        >
          <span className="text-lg font-semibold">{t('posture.modules_ready', { ready: f.number(ready), total: f.number(modules.length) })}</span>
          <div className="mt-2 flex h-2 gap-[2px]" aria-hidden>
            {modules.map((m) => (
              <span key={m.key} className={cn('h-full flex-1 rounded-full', statusSegment[m.status])} />
            ))}
          </div>
        </PostureFact>

        <PostureFact
          label={t('posture.ai')}
          sub={aiConnected ? t('posture.ai_models_sub', { count: modelsInUse, formatted: f.number(modelsInUse) }) : t('posture.ai_rules_only_sub')}
        >
          {ai.isPending ? (
            <Skeleton className="h-6 w-32" />
          ) : (
            <span className="inline-flex max-w-full items-center gap-2 text-lg font-semibold">
              <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', aiConnected ? 'bg-success' : 'bg-fg-subtle')} />
              <span className="truncate">{aiConnected ? t('posture.ai_connected') : t('posture.ai_rules_only')}</span>
            </span>
          )}
        </PostureFact>

        {canAudit ? (
          <PostureFact
            label={t('posture.audit')}
            sub={verify.data ? t('posture.audit_checked', { count: verify.data.checked, formatted: f.number(verify.data.checked) }) : undefined}
          >
            {verify.isPending ? (
              <Skeleton className="h-6 w-32" />
            ) : verify.data?.valid ? (
              <span className="inline-flex items-center gap-2 text-lg font-semibold">
                <ShieldCheck aria-hidden className="size-5 text-success" />
                {t('posture.audit_valid')}
              </span>
            ) : verify.data ? (
              <span className="inline-flex items-center gap-2 text-lg font-semibold text-danger-strong">
                <ShieldX aria-hidden className="size-5" />
                {t('posture.audit_broken')}
              </span>
            ) : (
              <span className="text-base text-fg-muted">{t('posture.unavailable')}</span>
            )}
          </PostureFact>
        ) : (
          <PostureFact label={t('posture.retention')} sub={t('posture.retention_sub')}>
            {settings.data ? (
              <span className="num text-lg font-semibold">{t('posture.days', { count: settings.data.retention.samples_days, formatted: f.number(settings.data.retention.samples_days) })}</span>
            ) : (
              <span className="text-base text-fg-muted">{t('posture.unavailable')}</span>
            )}
          </PostureFact>
        )}
      </div>
    </Card>
  );
}

function KpiItem({ kpi }: { kpi: Kpi }) {
  const f = useFormat();
  const tone = kpiTone[kpi.tone ?? 'neutral'] ?? 'neutral';
  const value = typeof kpi.value === 'number' ? f.number(kpi.value) : kpi.value;
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="flex items-center gap-1.5 text-xs text-fg-muted">
        <span aria-hidden className={cn('h-2.5 w-[3px] shrink-0 rounded-full', toneBar[tone])} />
        <span className="truncate">{f.l10n(kpi.label)}</span>
      </span>
      <span className="num text-xl font-semibold text-fg">
        {value}
        {kpi.unit && <span className="ms-1 text-sm font-normal text-fg-muted">{kpi.unit}</span>}
      </span>
    </div>
  );
}

/** A module's card. `wide`: it has the row to itself (an odd last card), so it shows more figures. */
function ModuleCard({ module, summary, loading, wide = false }: { module: ResolvedModule; summary: DashboardModule | undefined; loading: boolean; wide?: boolean }) {
  const { t } = useTranslation('dashboard');
  const f = useFormat();
  const { can } = useAuth();
  const name = useModuleName()(module);
  const reason = useModuleReason()(module);
  const Icon = module.manifest.icon;
  const Custom = module.manifest.dashboardCard;
  if (Custom && module.info) return <Custom module={module.info} summary={summary} />;

  const usable = module.status === 'ready' || module.status === 'degraded';
  const description = f.l10n(module.info?.description);

  return (
    <Card as="article" tone={usable ? 'default' : 'muted'} className="flex flex-col">
      <div className="flex items-start gap-3 px-5 pt-5">
        <span
          className={cn(
            'grid size-10 shrink-0 place-items-center rounded-lg border [&_svg]:size-5',
            usable ? 'border-primary-line bg-primary-soft text-primary' : 'border-line bg-surface-3 text-fg-subtle',
          )}
        >
          <Icon aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className={cn('text-md font-semibold', usable ? 'text-fg' : 'text-fg-muted')}>{name}</h3>
          {description && <p className="mt-0.5 line-clamp-2 text-sm text-fg-muted">{description}</p>}
        </div>
        <ModuleStatusBadge value={module.status} className="shrink-0" />
      </div>

      <div className="flex-1 px-5 pt-4 pb-5">
        {usable ? (
          loading ? (
            <div className="grid grid-cols-3 gap-4">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-10" />
              ))}
            </div>
          ) : summary && summary.kpis.length > 0 ? (
            <div className={cn('grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3', wide && 'lg:grid-cols-6')}>
              {summary.kpis.slice(0, wide ? 6 : 3).map((k) => (
                <KpiItem key={k.key} kpi={k} />
              ))}
            </div>
          ) : (
            <p className="text-sm text-fg-muted">{t('module.no_kpis')}</p>
          )
        ) : (
          <div className="flex gap-2.5 text-sm text-fg-muted">
            {module.status === 'disabled' ? (
              <Lock aria-hidden className="mt-0.5 size-4 shrink-0" />
            ) : (
              <Plug aria-hidden className="mt-0.5 size-4 shrink-0" />
            )}
            <div>
              <p className="text-fg">{reason}</p>
              <p className="mt-1">{module.status === 'disabled' ? t('module.enable_hint') : t('module.setup_hint')}</p>
            </div>
          </div>
        )}
        {module.status === 'degraded' && (
          <p className="mt-4 flex items-start gap-2 text-xs text-warning-strong">
            <TriangleAlert aria-hidden className="mt-px size-3.5 shrink-0" />
            {reason}
          </p>
        )}
        {usable && module.info && module.info.consumes.length > 0 && (
          <ul className="mt-4 flex flex-col gap-1.5 border-t border-line pt-3 text-xs text-fg-muted" aria-label={t('module.uses')}>
            {module.info.consumes.map((c) => (
              <li key={c.capability} className="flex items-center gap-2">
                <Link2 aria-hidden className="size-3.5 shrink-0 text-fg-subtle" />
                <span className="min-w-0 flex-1 truncate">{t(`common:capabilities.${c.capability}`, { defaultValue: c.capability })}</span>
                <span className="inline-flex shrink-0 items-center gap-1.5">
                  <span aria-hidden className={cn('size-1.5 rounded-full', c.available ? 'bg-success' : 'bg-fg-subtle')} />
                  {c.available ? t('common:modules.overview.connected') : t('common:modules.overview.not_connected')}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="flex items-center justify-between gap-3 border-t border-line px-5 py-3">
        {usable ? (
          <span className="text-sm text-fg-muted">
            {summary && summary.pending_reviews > 0 ? (
              <span className="num">{t('module.pending', { count: summary.pending_reviews, formatted: f.number(summary.pending_reviews) })}</span>
            ) : (
              t('module.no_pending')
            )}
          </span>
        ) : (
          <span />
        )}
        {usable ? (
          <Link to={moduleBasePath(module.key)} className={buttonClasses({ variant: 'ghost', size: 'sm', className: '-me-2' })}>
            {t('module.open')}
            <ArrowRight aria-hidden className="flip-rtl size-4" />
          </Link>
        ) : module.status === 'needs_setup' && module.info?.setup_route ? (
          <Link to={module.info.setup_route} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            {t('common:modules.set_up')}
          </Link>
        ) : module.status === 'disabled' && can(PERMISSIONS.modulesManage) ? (
          <Link to="/admin/modules" className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            {t('common:modules.manage_modules')}
          </Link>
        ) : module.status === 'needs_setup' ? (
          <Link to={moduleBasePath(module.key)} className={buttonClasses({ variant: 'ghost', size: 'sm', className: '-me-2' })}>
            {t('module.learn_more')}
          </Link>
        ) : null}
      </div>
    </Card>
  );
}

/**
 * Entry cards that are not modules (an assistant, for example), registered through
 * src/app/homeEntries.ts. Nothing is rendered when no entry is installed.
 */
function HomeEntries() {
  const { t } = useTranslation('dashboard');
  if (homeEntries.length === 0) return null;
  return (
    <section aria-label={t('entries.label')} data-slot="home-entries" className="mb-8 grid gap-4 lg:grid-cols-2">
      {homeEntries.map(({ key, span, component: Entry }) => (
        <div key={key} className={cn('min-w-0', span !== 1 && 'lg:col-span-2')}>
          <Entry />
        </div>
      ))}
    </section>
  );
}

function PendingByModule({ modules, summaries }: { modules: ResolvedModule[]; summaries: Map<string, DashboardModule> }) {
  const { t } = useTranslation('dashboard');
  const f = useFormat();
  const name = useModuleName();
  const rows = modules
    .map((m) => ({ m, count: summaries.get(m.key)?.pending_reviews ?? 0 }))
    .filter((r) => r.m.status === 'ready' || r.m.status === 'degraded');
  const max = Math.max(1, ...rows.map((r) => r.count));
  const total = rows.reduce((s, r) => s + r.count, 0);

  return (
    <Card>
      <CardHeader title={t('pending.title')} description={t('pending.description')} />
      <CardBody>
        {total === 0 ? (
          <EmptyState compact icon={<Inbox />} title={t('pending.empty')} className="py-6" />
        ) : (
          <ul className="flex flex-col gap-4">
            {rows.map(({ m, count }) => {
              const Icon = m.manifest.icon;
              return (
                <li key={m.key}>
                  <Link to={moduleBasePath(m.key)} className="group flex flex-col gap-1.5 rounded-md">
                    <span className="flex items-center gap-2 text-sm">
                      <Icon aria-hidden className="size-4 text-fg-subtle" />
                      <span className="flex-1 truncate text-fg group-hover:underline">{name(m)}</span>
                      <span className="num font-semibold text-fg">{f.number(count)}</span>
                    </span>
                    <span className="h-1.5 rounded-full bg-surface-3" aria-hidden>
                      <span className="block h-full rounded-full bg-primary" style={{ width: `${(count / max) * 100}%` }} />
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}

function RecentActivity({ items, loading }: { items: AuditItem[] | undefined; loading: boolean }) {
  const { t } = useTranslation('dashboard');
  const f = useFormat();
  const { can } = useAuth();
  return (
    <Card className="lg:col-span-2">
      <CardHeader
        title={t('activity.title')}
        description={t('activity.description')}
        actions={
          can(PERMISSIONS.auditRead) ? (
            <Link to="/admin/audit" className={buttonClasses({ variant: 'ghost', size: 'sm' })}>
              {t('activity.view_all')}
            </Link>
          ) : undefined
        }
      />
      <CardBody>
        {loading ? (
          <div className="flex flex-col gap-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : !items || items.length === 0 ? (
          <EmptyState compact icon={<Inbox />} title={t('activity.empty')} className="py-6" />
        ) : (
          <Timeline
            items={items.slice(0, 8).map((a) => ({
              id: a.id,
              title: <AuditActionLabel action={a.action} />,
              description: a.entity_type ? (
                <span className="inline-flex flex-wrap gap-x-2">
                  <span>{t(`common:entities.${a.entity_type}`, { defaultValue: a.entity_type })}</span>
                  {a.entity_id && (
                    <span dir="ltr" className="text-fg-subtle">
                      {a.entity_id}
                    </span>
                  )}
                </span>
              ) : undefined,
              meta: (
                <span className="inline-flex flex-wrap gap-x-3">
                  <span dir="ltr">{a.actor?.username ?? t('activity.system')}</span>
                  <span>{f.relative(a.at)}</span>
                </span>
              ),
              tone: a.action.includes('fail') || a.action.includes('revoke') ? 'warning' : a.action.includes('approve') || a.action.includes('confirm') ? 'accent' : 'primary',
            }))}
          />
        )}
      </CardBody>
    </Card>
  );
}

export default function DashboardPage() {
  const { t, i18n } = useTranslation('dashboard');
  const { user } = useAuth();
  const dashboard = useDashboard();
  const { modules, isLoading: modulesLoading } = useResolvedModules();
  const summaries = new Map((dashboard.data?.modules ?? []).map((m) => [m.key, m]));
  // Modules with their own home entry (e.g. the assistant) are not repeated as module cards.
  const cardModules = modules.filter((m) => !m.manifest.homeEntry);
  const cardSlots = Math.max(1, [...moduleManifests.values()].filter((m) => !m.homeEntry).length);
  const now = new Date();
  const today = new Intl.DateTimeFormat(intlLocale(i18n.language === 'en' ? 'en' : 'ar'), {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(now);

  return (
    <div>
      <PageHeader
        eyebrow={
          <p className="flex items-center gap-2.5 text-sm font-medium text-accent-strong">
            <TraceAccent />
            {t('common:brand.tagline')}
          </p>
        }
        title={t(greetingKey(now), { name: user?.display_name || user?.username })}
        description={today}
      />

      {dashboard.isError && (
        <Banner tone="warning" className="mb-6" title={t('load_error.title')}>
          {t('load_error.body')}
        </Banner>
      )}

      <PostureSummary modules={modules} pendingTotal={dashboard.data?.pending_total} loading={dashboard.isPending && !dashboard.isError} />

      <HomeEntries />

      <section aria-labelledby="modules-title" className="mb-8">
        <div className="mb-4 flex items-end justify-between gap-4">
          <div>
            <h2 id="modules-title" className="text-lg font-semibold text-fg">
              {t('modules.title')}
            </h2>
            <p className="text-sm text-fg-muted">{t('modules.description')}</p>
          </div>
        </div>
        {modulesLoading ? (
          <div className="grid gap-4 md:grid-cols-2">
            {Array.from({ length: cardSlots }, (_, i) => (
              <Skeleton key={i} className={cn('h-52 rounded-xl', cardSlots === 1 && 'md:col-span-2')} />
            ))}
          </div>
        ) : cardModules.length === 0 ? (
          <Card>
            <EmptyState icon={<Inbox />} title={t('modules.empty')} description={t('modules.empty_hint')} />
          </Card>
        ) : (
          // Two cards share a row; an odd last card (one module for this role) takes the full row.
          <div className="grid gap-4 md:grid-cols-2 md:[&>*:last-child:nth-child(odd)]:col-span-2">
            {cardModules.map((m, i) => (
              <ModuleCard
                key={m.key}
                module={m}
                summary={summaries.get(m.key)}
                loading={dashboard.isPending && !dashboard.isError}
                wide={cardModules.length % 2 === 1 && i === cardModules.length - 1}
              />
            ))}
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-3">
        <RecentActivity items={dashboard.data?.recent_activity} loading={dashboard.isPending && !dashboard.isError} />
        <PendingByModule modules={modules} summaries={summaries} />
      </div>
    </div>
  );
}
