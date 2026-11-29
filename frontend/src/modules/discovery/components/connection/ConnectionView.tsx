import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, BookCheck, Brain, Check, Database, FileSpreadsheet, Gauge, Lock, Network, ScanSearch, ShieldCheck, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { PipelineDiagram, type PipelineStage, type StageState } from '@/components/graph/PipelineDiagram';
import { Badge, Banner, Card, CardBody, CardHeader, KeyValueList, Skeleton, buttonClasses, cn, type KeyValueItem } from '@/components/ui';
import { useConnectionFacts } from '../../api';
import type { ConnectionFacts } from '../../types';
import type { StageKey } from './stages';

/* "How Athar reads this database": the real path of one source, stage by stage, with live facts from the
 * stored connection check, the last scan and the platform settings (GET /sources/{id}/connection). */

const SECURE_SSL = new Set(['require', 'verify-ca', 'verify-full']);

function yesNo(value: boolean | null | undefined, t: (k: string) => string): ReactNode {
  if (value == null) return <span className="text-fg-muted">{t('conn.unknown')}</span>;
  return value ? (
    <span className="inline-flex items-center gap-1 text-success-strong">
      <Check aria-hidden className="size-4" />
      {t('conn.yes')}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-warning-strong">
      <X aria-hidden className="size-4" />
      {t('conn.no')}
    </span>
  );
}

function code(value: string | number | null | undefined) {
  return value === null || value === undefined || value === '' ? '—' : <code dir="ltr">{value}</code>;
}

function useStages(facts: ConnectionFacts | undefined): PipelineStage[] {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  if (!facts) return [];
  const isFile = facts.source.kind === 'file';
  const c = facts.connector;
  const connState: StageState = isFile
    ? 'ok'
    : !c.checked
      ? 'neutral'
      : !c.check_ok
        ? 'warning'
        : c.can_write || !c.read_only_verified
          ? 'warning'
          : 'ok';
  const ai = facts.classification.ai;
  const aiOn = ai.last_status === 'ok' || ai.last_status === 'partial';
  const risk = facts.consumers.find((x) => x.key === 'risk') ?? facts.consumers[0];
  return [
    {
      key: 'source',
      icon: isFile ? <FileSpreadsheet aria-hidden /> : <Database aria-hidden />,
      title: t('conn.stage_source'),
      caption: facts.source.name,
      state: 'neutral',
      status: t(`kinds.${facts.source.kind}`),
    },
    {
      key: 'connector',
      icon: <Lock aria-hidden />,
      title: isFile ? t('conn.stage_upload') : t('conn.stage_connector'),
      caption: isFile ? t('conn.stage_upload_caption') : c.role ? t('conn.stage_connector_caption', { role: c.role }) : undefined,
      state: connState,
      status: isFile
        ? t('conn.status_encrypted_file')
        : !c.checked
          ? t('conn.status_untested')
          : !c.check_ok
            ? t('conn.status_failed')
            : c.can_write
              ? t('conn.status_can_write')
              : t('conn.status_read_only'),
    },
    {
      key: 'read',
      icon: <ScanSearch aria-hidden />,
      title: t('conn.stage_read'),
      caption: t('conn.stage_read_caption', { sample: f.number(facts.read.sample_size) }),
      state: facts.read.scanned ? 'ok' : 'neutral',
      status: facts.read.scanned ? t('conn.status_scanned', { at: f.relative(facts.read.scanned_at) }) : t('conn.status_not_scanned'),
    },
    {
      key: 'classify',
      icon: <Brain aria-hidden />,
      title: t('conn.stage_classify'),
      caption: t('conn.stage_classify_caption'),
      state: 'ok',
      status: aiOn ? t('conn.status_ai_on', { model: ai.last_model ?? '' }) : t('conn.status_rules_only'),
    },
    {
      key: 'catalog',
      icon: <BookCheck aria-hidden />,
      title: t('conn.stage_catalog'),
      caption: t('conn.stage_catalog_caption'),
      state: facts.review.pending ? 'warning' : 'ok',
      status: t('conn.status_review', { pending: f.number(facts.review.pending) }),
    },
    {
      key: 'risk',
      icon: <Gauge aria-hidden />,
      title: t('conn.stage_risk'),
      caption: t('conn.stage_risk_caption'),
      state: !risk ? 'disabled' : risk.enabled ? 'ok' : 'disabled',
      status: !risk ? t('conn.status_no_consumer') : risk.enabled ? t('conn.status_consumer_on') : t('conn.status_consumer_off'),
    },
  ];
}

function Flow({ steps }: { steps: { key: string; label: ReactNode; off?: boolean }[] }) {
  return (
    <ol className="flex flex-wrap items-center gap-1.5">
      {steps.map((s, i) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <span className={cn('rounded-sm border px-2 py-0.5 text-xs font-medium', s.off ? 'border-dashed border-line text-fg-subtle' : 'border-primary-line bg-primary-soft text-primary-strong')}>
            {s.label}
          </span>
          {i < steps.length - 1 && <ArrowRight aria-hidden className="flip-rtl size-3.5 text-fg-subtle" />}
        </li>
      ))}
    </ol>
  );
}

function StageDetail({ stage, facts }: { stage: StageKey; facts: ConnectionFacts }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const c = facts.connector;
  const r = facts.read;
  const isFile = facts.source.kind === 'file';
  let items: KeyValueItem[] = [];
  let extra: ReactNode = null;
  switch (stage) {
    case 'source':
      items = [
        { key: 'kind', label: t('conn.f_kind'), value: t(`kinds.${facts.source.kind}`) },
        { key: 'version', label: t('conn.f_version'), value: code(c.server_version) },
        { key: 'db', label: t('conn.f_database'), value: code(isFile ? r.file?.filename : c.database) },
        { key: 'env', label: t('form.environment'), value: t(`environments.${facts.source.environment}`) },
        { key: 'owner', label: t('form.owner'), value: facts.source.owner || '—' },
        { key: 'access', label: t('form.access_limits'), value: facts.source.access_limits || '—' },
        {
          key: 'visible',
          label: t('form.visible_to'),
          value: facts.source.visible_to_roles.length
            ? f.list(facts.source.visible_to_roles.map((x) => t(`common:roles.${x}`, { defaultValue: x })))
            : t('detail.visible_all'),
        },
      ];
      break;
    case 'connector':
      if (isFile) {
        items = [
          { key: 'file', label: t('detail.file'), value: code(r.file?.filename) },
          { key: 'format', label: t('conn.f_format'), value: code(r.file?.format) },
          { key: 'size', label: t('conn.f_size'), value: f.bytes(r.file?.size_bytes) },
          { key: 'pending', label: t('conn.f_file_pending'), value: yesNo(r.file?.pending_scan, t) },
        ];
        break;
      }
      items = [
        { key: 'driver', label: t('conn.f_driver'), value: code(c.driver) },
        { key: 'endpoint', label: t('detail.connection'), value: code(`${c.host}${c.port ? `:${c.port}` : ''}/${c.database}`) },
        { key: 'role', label: t('conn.f_role'), value: code(c.role) },
        { key: 'session', label: t('conn.f_session_ro'), value: yesNo(c.read_only_session, t) },
        { key: 'verified', label: t('conn.f_verified'), value: c.checked ? yesNo(c.read_only_verified && !c.can_write, t) : t('conn.not_tested') },
        {
          key: 'ssl',
          label: t('conn.f_ssl'),
          value: (
            <span className="flex flex-col">
              {code(c.sslmode ?? 'prefer')}
              <span className="text-xs text-fg-muted">{t(SECURE_SSL.has(c.sslmode ?? '') ? 'conn.ssl_secure' : c.sslmode === 'disable' ? 'conn.ssl_off' : 'conn.ssl_opportunistic')}</span>
            </span>
          ),
        },
        {
          key: 'schemas',
          label: t('conn.f_schemas'),
          value: c.schemas_configured.length ? code(c.schemas_configured.join(', ')) : <span>{t('detail.all_schemas')}{c.schemas_seen.length ? <> · {code(c.schemas_seen.join(', '))}</> : null}</span>,
        },
        { key: 'timeouts', label: t('conn.f_timeouts'), value: t('conn.timeouts', { connect: f.number(c.connect_timeout_s), statement: f.number(c.statement_timeout_s) }) },
        { key: 'checked', label: t('conn.f_checked'), value: c.checked_at ? f.dateTime(c.checked_at) : t('conn.not_tested') },
      ];
      extra = c.can_write ? (
        <Banner tone="warning" title={t('connection.can_write_title')}>
          {t('conn.can_write_body')}
        </Banner>
      ) : c.checked && !c.check_ok ? (
        <Banner tone="danger" title={t('connection.failed_title')}>
          {t(`errors.discovery_${c.error ?? 'connection_failed'}`, { defaultValue: t('errors.discovery_connection_failed') })}
        </Banner>
      ) : null;
      break;
    case 'read':
      items = [
        { key: 'meta', label: t('conn.f_metadata'), value: t('conn.metadata_value') },
        { key: 'sample', label: t('conn.f_sample'), value: t('conn.sample_value', { rows: f.number(r.sample_size) }) },
        { key: 'kept', label: t('conn.f_masked'), value: t('conn.masked_value', { count: r.masked_samples_kept, formatted: f.number(r.masked_samples_kept) }) },
        { key: 'stats', label: t('conn.f_stats'), value: t('conn.stats_value', { rows: f.number(r.exact_stats_up_to_rows) }) },
        ...(r.scanned
          ? [
              { key: 'last', label: t('conn.f_last_scan'), value: f.dateTime(r.scanned_at) },
              {
                key: 'found',
                label: t('conn.f_found'),
                value: t('conn.found_value', {
                  tables: f.number(r.tables ?? 0),
                  columns: f.number(r.columns ?? 0),
                  declared: f.number(r.relationships_declared),
                  inferred: f.number(r.relationships_inferred),
                }),
              },
              { key: 'duration', label: t('detail.col.duration'), value: r.duration_ms ? t('detail.seconds', { value: f.number(r.duration_ms / 1000, { maximumFractionDigits: 1 }) }) : '—' },
            ]
          : []),
      ];
      break;
    case 'classify': {
      const ai = facts.classification.ai;
      const aiOn = ai.last_status === 'ok' || ai.last_status === 'partial';
      const bands = facts.classification.bands;
      items = [
        {
          key: 'ai',
          label: t('conn.f_ai'),
          value: aiOn
            ? t('conn.ai_on_value', { model: ai.last_model ?? '', answered: f.number(ai.columns_answered ?? 0), selected: f.number(ai.columns_selected ?? 0), raised: f.number(ai.columns_raised ?? 0) })
            : t('conn.ai_off_value', { reason: t(`ai_errors.${ai.last_reason ?? 'ai_disabled'}`, { defaultValue: ai.last_reason ?? '' }) }),
        },
        { key: 'configured', label: t('conn.f_ai_configured'), value: ai.enabled ? code(ai.configured_model) : t('conn.ai_provider_off') },
        { key: 'calibrated', label: t('conn.f_calibrated'), value: facts.classification.calibrated_for ? (facts.classification.calibrated_for === 'rules' ? t('ai.calibrated_rules') : t('ai.calibrated_for', { model: facts.classification.calibrated_for })) : t('ai.uncalibrated') },
        { key: 'bands', label: t('conn.f_bands'), value: t('conn.bands_value', { high: f.number(bands.high ?? 0), review: f.number(bands.review ?? 0), safe: f.number(bands.safe_default ?? 0) }) },
      ];
      extra = (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-semibold text-fg-muted">{t('conn.pipeline_title')}</p>
          <Flow
            steps={[
              { key: 'profile', label: t('conn.step_profile') },
              { key: 'rules', label: t('conn.step_rules') },
              { key: 'ai', label: aiOn ? t('conn.step_ai_on', { model: ai.last_model ?? '' }) : t('conn.step_ai_off'), off: !aiOn },
              { key: 'referee', label: t('conn.step_referee') },
              { key: 'band', label: t('conn.step_band') },
            ]}
          />
        </div>
      );
      break;
    }
    case 'catalog':
      items = [
        { key: 'pending', label: t('kpi.pending_review'), value: <span className="num">{f.number(facts.review.pending)}</span> },
        { key: 'confirmed', label: t('review_status.confirmed'), value: <span className="num">{f.number(facts.review.confirmed)}</span> },
        { key: 'corrected', label: t('review_status.corrected'), value: <span className="num">{f.number(facts.review.corrected)}</span> },
        { key: 'memory', label: t('conn.f_memory'), value: t('conn.memory_value', { stored: f.number(facts.review.corrections_in_memory), applied: f.number(facts.review.memory_applied_last_scan ?? 0) }) },
      ];
      extra = (
        <div className="flex flex-wrap gap-2">
          <Link to="/m/discovery/review" className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            {t('home.open_review')}
          </Link>
          <Link to={`/m/discovery/catalog?source_id=${facts.source.id}`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            {t('detail.open_catalog')}
          </Link>
          <Link to={`/m/discovery/map?source=${facts.source.id}`} className={buttonClasses({ variant: 'secondary', size: 'sm' })}>
            <Network aria-hidden className="size-4" />
            {t('conn.open_map')}
          </Link>
        </div>
      );
      break;
    case 'risk':
      items = facts.consumers.length
        ? facts.consumers.map((x) => ({
            key: x.key,
            label: f.l10n(x.name),
            value: x.enabled ? (
              <Badge tone="success" dot>
                {t('conn.consumer_enabled')}
              </Badge>
            ) : (
              <span className="flex flex-col gap-1">
                <Badge tone="neutral">{t('conn.consumer_disabled')}</Badge>
                <span className="text-xs text-fg-muted">{t('conn.consumer_disabled_body')}</span>
              </span>
            ),
          }))
        : [{ key: 'none', label: t('conn.stage_risk'), value: t('conn.status_no_consumer') }];
      break;
  }
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-fg">{t(`conn.explain_${stage}${isFile && (stage === 'connector' || stage === 'source') ? '_file' : ''}`)}</p>
      {extra}
      <KeyValueList items={items} />
    </div>
  );
}

/** Stores / never stores, with the retention periods from the platform settings. */
export function StorageFacts({ facts }: { facts: ConnectionFacts }) {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const days = (n: number) => t('conn.days', { count: n, formatted: f.number(n) });
  const stores = [
    t('conn.store_metadata'),
    t('conn.store_labels'),
    t('conn.store_profile'),
    t('conn.store_masked', { count: facts.read.masked_samples_kept, formatted: f.number(facts.read.masked_samples_kept), days: days(facts.retention.samples_days) }),
    t('conn.store_reviews'),
    t('conn.store_secret'),
    t('conn.store_audit', { days: days(facts.retention.audit_days) }),
  ];
  const never = [t('conn.never_rows'), t('conn.never_raw'), t('conn.never_ai'), t('conn.never_logs'), t('conn.never_password'), t('conn.never_files')];
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="rounded-lg border border-line p-4">
        <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-fg">
          <ShieldCheck aria-hidden className="size-4 text-success" />
          {t('conn.stores_title')}
        </h3>
        <ul className="flex flex-col gap-1.5 text-sm text-fg">
          {stores.map((s) => (
            <li key={s} className="flex gap-2">
              <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-success" />
              {s}
            </li>
          ))}
        </ul>
      </div>
      <div className="rounded-lg border border-line p-4">
        <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-fg">
          <X aria-hidden className="size-4 text-danger" />
          {t('conn.never_title')}
        </h3>
        <ul className="flex flex-col gap-1.5 text-sm text-fg">
          {never.map((s) => (
            <li key={s} className="flex gap-2">
              <X aria-hidden className="mt-0.5 size-4 shrink-0 text-danger" />
              {s}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** The pipeline diagram with the selected stage's explanation and facts. */
export function ConnectionView({ sourceId, stage, onStage }: { sourceId: string; stage: StageKey; onStage: (stage: StageKey) => void }) {
  const { t } = useTranslation('discovery');
  const facts = useConnectionFacts(sourceId);
  const stages = useStages(facts.data);
  if (facts.isPending) return <Skeleton className="h-64 w-full" />;
  if (!facts.data) return <Banner tone="danger" title={t('conn.load_failed')} />;
  const data = facts.data;
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader title={t('conn.title')} description={t('conn.description')} />
        <CardBody className="flex flex-col gap-4">
          <PipelineDiagram stages={stages} selected={stage} onSelect={(k) => onStage(k as StageKey)} label={t('conn.pipeline_label')} idPrefix="conn" />
          <section id="conn-panel" role="tabpanel" aria-labelledby={`conn-tab-${stage}`} className="rounded-lg border border-line bg-surface-2 p-4">
            <h3 className="mb-3 text-base font-semibold text-fg">{stages.find((s) => s.key === stage)?.title}</h3>
            <StageDetail stage={stage} facts={data} />
          </section>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title={t('conn.storage_title')} description={t('conn.storage_description')} />
        <CardBody>
          <StorageFacts facts={data} />
        </CardBody>
      </Card>
    </div>
  );
}

/** Just the diagram (for the source page's overview); picking a stage opens the full view. */
export function ConnectionStrip({ sourceId, onOpen }: { sourceId: string; onOpen: (stage: StageKey) => void }) {
  const { t } = useTranslation('discovery');
  const facts = useConnectionFacts(sourceId);
  const stages = useStages(facts.data);
  if (facts.isPending) return <Skeleton className="h-36 w-full" />;
  if (!facts.data) return null;
  return <PipelineDiagram stages={stages} selected="" onSelect={(k) => onOpen(k as StageKey)} label={t('conn.pipeline_label')} idPrefix="conn-strip" variant="buttons" />;
}
