import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Compass, Download, Filter, Fingerprint, FileImage, Route, Waypoints, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import type { EdgeMouseHandler } from '@xyflow/react';
import { GraphCanvas } from '@/components/graph/GraphCanvas';
import {
  Banner,
  Button,
  Card,
  DropdownItem,
  DropdownMenu,
  EmptyState,
  PageHeader,
  SegmentedControl,
  Select,
  Skeleton,
  Spinner,
  Switch,
  buttonClasses,
  cn,
  toast,
} from '@/components/ui';
import { useDataMap, useJoinPath, useLinkability, useSources } from '../api';
import { ColumnDrawer } from '../components/ColumnDrawer';
import { ModuleNav } from '../components/ModuleNav';
import { EdgeKindBadge, JoinText, PathPanel, TablePanel, TracePanel } from '../components/map/MapPanels';
import { GroupNode, TableNode } from '../components/map/MapNodes';
import { MapInsights, MapLegend } from '../components/map/MapInsights';
import { MapSearch } from '../components/map/MapSearch';
import { exportMap, mapScene } from '../components/map/exportMap';
import {
  NO_FILTERS,
  activeFilterCount,
  edgeLabel,
  emphasis,
  flowElements,
  searchMap,
  tableLabel,
  visibleGraph,
  type MapFilters,
  type MapFlowEdge,
  type MapFlowNode,
  type MapMode,
  type SearchHit,
} from '../components/map/mapModel';
import { useMapLayout } from '../components/map/useMapLayout';
import { useTaxonomyNames } from '../lib/text';
import type { MapEdge, MapNode, NdmoLevel, PdplCategory } from '../types';

const NODE_TYPES = { table: TableNode, group: GroupNode };
const PDPL: PdplCategory[] = ['sensitive', 'personal', 'non_personal'];
const NDMO: NdmoLevel[] = ['public', 'confidential', 'secret', 'top_secret'];

function toggle<T>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((x) => x !== value) : [...list, value];
}

function Chip({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        'inline-flex h-7 items-center gap-1 rounded-md border px-2 text-xs font-medium transition-colors',
        pressed ? 'border-primary bg-primary-soft text-primary-strong' : 'border-line bg-surface text-fg-muted hover:text-fg',
      )}
    >
      {children}
    </button>
  );
}

export default function DataMapPage() {
  const { t } = useTranslation('discovery');
  const f = useFormat();
  const { can } = useAuth();
  const names = useTaxonomyNames();
  const [params, setParams] = useSearchParams();
  const sources = useSources();
  const sourceId = params.get('source') ?? undefined;
  const map = useDataMap(sourceId);
  const data = map.data;

  const focusId = params.get('focus');
  const pathParam = params.get('path');
  const traceId = params.get('trace') ?? '';
  const [pathFrom = '', pathTo = ''] = (pathParam ?? '').split(',');
  const mode: MapMode = params.get('mode') === 'path' || pathParam !== null ? 'path' : params.get('mode') === 'trace' || traceId ? 'trace' : 'explore';
  const hops = params.get('hops') === '2' ? 2 : 1;

  const update = useCallback(
    (changes: Record<string, string | null>) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(changes)) {
            if (v === null || v === '') next.delete(k);
            else next.set(k, v);
          }
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );

  const [filters, setFilters] = useState<MapFilters>(NO_FILTERS);
  const [showFilters, setShowFilters] = useState(false);
  const [spotlight, setSpotlight] = useState<'isolated' | 'no_pk' | null>(null);
  const [query, setQuery] = useState('');
  const [highlightColumn, setHighlightColumn] = useState<string | null>(null);
  const [openColumn, setOpenColumn] = useState<string | null>(null);
  const [hover, setHover] = useState<{ edge: MapEdge; x: number; y: number } | null>(null);
  const canvasRef = useRef<HTMLDivElement>(null);

  // `?focus=` also takes a column id (links from Risk and the assistant name columns): focus its
  // table and highlight the column in the side panel.
  useEffect(() => {
    if (!data || !focusId || data.nodes.some((n) => n.id === focusId)) return;
    const column = data.columns.find((c) => c.id === focusId);
    if (!column) return;
    setHighlightColumn(column.id);
    update({ focus: column.table_id });
  }, [data, focusId, update]);

  const path = useJoinPath(mode === 'path' ? pathFrom || undefined : undefined, mode === 'path' ? pathTo || undefined : undefined);
  const trace = useLinkability(mode === 'trace' ? traceId || undefined : undefined, sourceId);

  const visible = useMemo(() => (data ? visibleGraph(data, filters) : { nodes: [] as MapNode[], edges: [] as MapEdge[] }), [data, filters]);
  const { layout, stale, pending, failed } = useMapLayout(visible.nodes, visible.edges);
  const shown = layout ?? stale;

  const spotIds = useMemo(() => {
    if (!data || !spotlight) return null;
    return spotlight === 'isolated' ? data.insights.isolated : data.insights.personal_without_pk;
  }, [data, spotlight]);
  const matches = useMemo(() => (data && query.trim() ? new Set(searchMap(data, query, 50).map((h) => h.tableId)) : undefined), [data, query]);
  const emph = useMemo(
    () =>
      emphasis(visible.nodes, visible.edges, {
        mode,
        focusId,
        hops,
        path: mode === 'path' ? path.data : null,
        trace: mode === 'trace' ? trace.data : null,
        spotlight: spotIds,
        matches,
      }),
    [visible, mode, focusId, hops, path.data, trace.data, spotIds, matches],
  );

  const domainName = useCallback(
    (sid: string, key: string | null) => {
      const d = data?.domains.find((x) => x.source_id === sid && x.key === (key ?? ''));
      return d ? f.l10n(d.name) : key ? names.domainName(key) : t('map.no_domain');
    },
    [data, f, names, t],
  );
  const groupTitle = useCallback(
    (sid: string, key: string | null) => {
      const d = data?.domains.find((x) => x.source_id === sid && x.key === (key ?? ''));
      return {
        title: domainName(sid, key),
        subtitle: d
          ? t('map.group_subtitle', { tables: f.number(d.tables), personal: f.number(d.personal), sensitive: f.number(d.sensitive) })
          : '',
      };
    },
    [data, domainName, f, t],
  );
  const sourceTitle = useCallback(
    (sid: string) => {
      const s = data?.sources.find((x) => x.id === sid);
      const count = data?.nodes.filter((n) => n.source_id === sid).length ?? 0;
      return { title: s?.name ?? '', subtitle: t('map.source_subtitle', { tables: f.number(count) }) };
    },
    [data, f, t],
  );
  const rowsText = useCallback((n: MapNode) => (n.row_estimate == null ? t('map.node_rows_unknown') : t('map.node_rows', { value: f.compact(n.row_estimate) })), [f, t]);
  const nodeLabels = useCallback(
    (n: MapNode) => ({
      rows: rowsText(n),
      personal: t('map.node_personal', { value: f.number(n.personal_columns) }),
      sensitive: t('map.node_sensitive', { value: f.number(n.sensitive_columns) }),
      pending: t('map.node_pending', { value: f.number(n.pending_review) }),
      value: t('map.node_value', { value: n.value_score ?? '—' }),
      ndmo: t('map.node_ndmo', { level: t(`labels:ndmo.${n.ndmo_max}`) }),
      noKey: t('map.no_primary_key'),
      notes: (total: number, unconfirmed: number) =>
        unconfirmed
          ? t('map.node_notes_unconfirmed', { count: total, formatted: f.number(total), unconfirmed: f.number(unconfirmed) })
          : t('map.node_notes', { count: total, formatted: f.number(total) }),
      aria: t('map.node_aria', {
        table: tableLabel(n),
        category: t(`labels:pdpl.${n.pdpl_max}`),
        level: t(`labels:ndmo.${n.ndmo_max}`),
        personal: f.number(n.personal_columns),
        sensitive: f.number(n.sensitive_columns),
        joins: f.number(n.degree),
      }),
    }),
    [f, rowsText, t],
  );
  const edgeText = useCallback((e: MapEdge) => edgeLabel(e, (v) => f.percent(v)), [f]);

  const flow = useMemo(() => {
    if (!data || !shown) return { nodes: [] as MapFlowNode[], edges: [] as MapFlowEdge[] };
    return flowElements({
      map: data,
      nodes: visible.nodes,
      edges: visible.edges,
      boxes: shown.boxes,
      emph,
      selectedId: mode === 'path' ? null : focusId,
      groupTitle,
      sourceTitle,
      nodeLabels,
      edgeText,
    });
  }, [data, shown, visible, emph, mode, focusId, groupTitle, sourceTitle, nodeLabels, edgeText]);

  // ------------------------------------------------------------------ actions
  const focus = useCallback((tableId: string | null) => {
    setSpotlight(null);
    update({ focus: tableId });
  }, [update]);
  const activate = useCallback(
    (id: string) => {
      if (!data?.nodes.some((n) => n.id === id)) return;
      if (mode === 'path') {
        if (!pathFrom) update({ path: `${id},` });
        else if (!pathTo && id !== pathFrom) update({ path: `${pathFrom},${id}` });
        else update({ path: `${id},` });
        return;
      }
      setHighlightColumn(null);
      focus(id);
    },
    [data, mode, pathFrom, pathTo, update, focus],
  );
  const setMode = (next: MapMode) => {
    setSpotlight(null);
    if (next === 'explore') update({ mode: null, path: null, trace: null });
    else if (next === 'path') update({ mode: 'path', trace: null, path: `${focusId ?? ''},` });
    else update({ mode: 'trace', path: null });
  };
  const pick = (hit: SearchHit) => {
    if (mode === 'path') {
      activate(hit.tableId);
      return;
    }
    update({ focus: hit.tableId });
    setSpotlight(null);
    setHighlightColumn(hit.columnId ?? null);
  };
  const onEdgeEnter: EdgeMouseHandler<MapFlowEdge> = (event, edge) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    setHover({ edge: edge.data.edge, x: event.clientX - rect.left, y: event.clientY - rect.top });
  };
  const runExport = async (format: 'svg' | 'png') => {
    if (!data || !layout) return;
    const sourceName = sourceId ? data.sources.find((s) => s.id === sourceId)?.name : t('map.all_sources');
    const scene = mapScene(visible.nodes, visible.edges, layout, emph, {
      title: t('map.export_title', { source: sourceName ?? '' }),
      subtitle: t('map.export_subtitle', {
        tables: f.number(visible.nodes.length),
        declared: f.number(visible.edges.filter((e) => e.declared).length),
        inferred: f.number(visible.edges.filter((e) => !e.declared).length),
        at: f.dateTime(data.generated_at),
      }),
      group: groupTitle,
      source: sourceTitle,
      rows: rowsText,
      lines: (n) => [
        t('map.export_counts', { personal: f.number(n.personal_columns), sensitive: f.number(n.sensitive_columns), pending: f.number(n.pending_review) }),
        `${t('map.node_ndmo', { level: t(`labels:ndmo.${n.ndmo_max}`) })}${n.value_score != null ? ` · ${t('map.node_value', { value: n.value_score })}` : ''}`,
      ],
      edge: edgeText,
      legend: {
        sensitive: t('labels:pdpl.sensitive'),
        personal: t('labels:pdpl.personal'),
        nonPersonal: t('labels:pdpl.non_personal'),
        declared: t('map.legend_declared'),
        inferred: t('map.legend_inferred'),
      },
    });
    try {
      const slug = (sourceId ? (sourceName ?? '') : 'all-sources').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
      await exportMap(scene, format, `data-map-${slug || 'source'}`);
    } catch {
      toast.error(t('map.export_failed'));
    }
  };

  const nameOf = useCallback((id: string) => {
    const n = data?.nodes.find((x) => x.id === id);
    return n ? tableLabel(n) : '—';
  }, [data]);
  const sourceOptions = [{ value: '', label: t('map.all_sources') }, ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))];
  const filterCount = activeFilterCount(filters);
  const domains = useMemo(
    () =>
      [...new Set((data?.nodes ?? []).map((n) => n.domain_key ?? ''))]
        .filter(Boolean)
        .map((k) => ({ value: k, label: names.domainName(k) }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [data, names],
  );

  const panel = (() => {
    if (!data) return null;
    if (focusId && mode !== 'path' && data.nodes.some((n) => n.id === focusId)) {
      return (
        <TablePanel
          map={data}
          tableId={focusId}
          onClose={() => focus(null)}
          onFocus={(id) => focus(id)}
          onOpenColumn={setOpenColumn}
          onTrace={(col) => update({ mode: 'trace', trace: col, focus: null, path: null })}
          onPathFrom={(id) => update({ mode: 'path', path: `${id},`, trace: null })}
          highlightColumn={highlightColumn}
        />
      );
    }
    if (mode === 'path') {
      return <PathPanel map={data} from={pathFrom} to={pathTo} onChange={(a, b) => update({ path: `${a},${b}` })} path={path.data} loading={path.isFetching} />;
    }
    if (mode === 'trace') {
      return <TracePanel map={data} columnId={traceId} onChange={(c) => update({ trace: c || null })} trace={trace.data} loading={trace.isFetching} onFocus={(id) => update({ focus: id })} />;
    }
    return (
      <div className="flex flex-col gap-3 p-4">
        <h2 className="flex items-center gap-2 text-base font-semibold text-fg">
          <Compass aria-hidden className="size-4 text-fg-muted" />
          {t('map.start_title')}
        </h2>
        <p className="text-sm text-fg-muted">{t('map.start_body')}</p>
        <ul className="flex flex-col gap-1.5 text-sm text-fg">
          <li>{t('map.start_click')}</li>
          <li>{t('map.start_path')}</li>
          <li>{t('map.start_trace')}</li>
        </ul>
      </div>
    );
  })();

  const empty = data && data.nodes.length === 0;
  return (
    <div>
      <PageHeader
        icon={<Waypoints />}
        title={t('map.title')}
        description={t('map.description')}
        actions={
          <>
            <Select
              aria-label={t('map.source_label')}
              value={sourceId ?? ''}
              onChange={(e) => update({ source: e.target.value || null, focus: null, path: null, trace: null })}
              options={sourceOptions}
              className="w-56"
            />
            <DropdownMenu
              label={t('map.export')}
              trigger={
                <Button variant="secondary" icon={<Download aria-hidden />} disabled={!layout || empty}>
                  {t('map.export')}
                </Button>
              }
            >
              <DropdownItem icon={<FileImage aria-hidden />} onSelect={() => void runExport('png')}>
                {t('map.export_png')}
              </DropdownItem>
              <DropdownItem icon={<FileImage aria-hidden />} onSelect={() => void runExport('svg')}>
                {t('map.export_svg')}
              </DropdownItem>
            </DropdownMenu>
          </>
        }
      />
      <ModuleNav />

      {map.isPending ? (
        <div className="flex flex-col gap-4">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-[480px] w-full" />
        </div>
      ) : map.isError || !data ? (
        <Banner tone="danger" title={t('map.load_failed')}>
          {t('map.load_failed_body')}
        </Banner>
      ) : empty ? (
        <Card>
          <EmptyState
            icon={<Waypoints />}
            title={(sources.data ?? []).length ? t('map.empty_scan_title') : t('map.empty_source_title')}
            description={(sources.data ?? []).length ? t('map.empty_scan_body') : t('map.empty_source_body')}
            action={
              (sources.data ?? []).length ? (
                <Link to="/m/discovery/sources" className={buttonClasses({ variant: 'secondary' })}>
                  {t('subnav.sources')}
                </Link>
              ) : can('discovery.manage_sources') ? (
                <Link to="/m/discovery/sources/new" className={buttonClasses({ variant: 'primary' })}>
                  {t('home.connect_source')}
                </Link>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <div className="flex flex-col gap-4">
          <MapInsights
            map={data}
            spotlight={spotlight}
            onFocus={(id) => {
              update({ mode: null, path: null, trace: null, focus: id });
              setSpotlight(null);
            }}
            onSpotlight={(key) => {
              setSpotlight(key);
              update({ focus: null });
            }}
            onTrace={(col) => update({ mode: 'trace', trace: col, focus: null, path: null })}
          />

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
            <Card className="flex h-[min(78dvh,820px)] min-h-[560px] flex-col overflow-hidden">
              <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
                <MapSearch map={data} value={query} onChange={setQuery} onPick={pick} label={t('map.search_label')} placeholder={t('map.search_placeholder')} />
                <SegmentedControl<MapMode>
                  label={t('map.mode_label')}
                  value={mode}
                  onChange={setMode}
                  options={[
                    { value: 'explore', label: t('map.mode_explore'), icon: <Compass aria-hidden /> },
                    { value: 'path', label: t('map.mode_path'), icon: <Route aria-hidden /> },
                    { value: 'trace', label: t('map.mode_trace'), icon: <Fingerprint aria-hidden /> },
                  ]}
                />
                <Button variant={showFilters || filterCount ? 'subtle' : 'ghost'} size="sm" icon={<Filter aria-hidden />} aria-expanded={showFilters} onClick={() => setShowFilters((v) => !v)}>
                  {filterCount ? t('map.filters_n', { value: f.number(filterCount) }) : t('map.filters')}
                </Button>
                {mode === 'explore' && focusId && (
                  <div className="flex items-center gap-2 ms-auto">
                    <label htmlFor="map-hops" className="text-xs text-fg-muted">
                      {t('map.hops_label')}
                    </label>
                    <input
                      id="map-hops"
                      type="range"
                      min={1}
                      max={2}
                      step={1}
                      value={hops}
                      onChange={(e) => update({ hops: e.target.value === '2' ? '2' : null })}
                      aria-valuetext={t('map.hops', { count: hops, formatted: f.number(hops) })}
                      className="w-20 accent-[var(--c-primary)]"
                    />
                    <span className="num w-14 text-xs text-fg">{t('map.hops', { count: hops, formatted: f.number(hops) })}</span>
                    <Button variant="ghost" size="sm" icon={<X aria-hidden />} onClick={() => focus(null)}>
                      {t('map.clear_focus')}
                    </Button>
                  </div>
                )}
              </div>
              {showFilters && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-surface-2 px-3 py-2">
                  <fieldset className="flex flex-wrap items-center gap-1">
                    <legend className="sr-only">{t('map.filter_pdpl')}</legend>
                    <span aria-hidden className="me-1 text-xs text-fg-muted">{t('map.filter_pdpl')}</span>
                    {PDPL.map((c) => (
                      <Chip key={c} pressed={filters.pdpl.includes(c)} onClick={() => setFilters((x) => ({ ...x, pdpl: toggle(x.pdpl, c) }))}>
                        {t(`labels:pdpl.${c}`)}
                      </Chip>
                    ))}
                  </fieldset>
                  <fieldset className="flex flex-wrap items-center gap-1">
                    <legend className="sr-only">{t('map.filter_ndmo')}</legend>
                    <span aria-hidden className="me-1 text-xs text-fg-muted">{t('map.filter_ndmo')}</span>
                    {NDMO.map((c) => (
                      <Chip key={c} pressed={filters.ndmo.includes(c)} onClick={() => setFilters((x) => ({ ...x, ndmo: toggle(x.ndmo, c) }))}>
                        {t(`labels:ndmo.${c}`)}
                      </Chip>
                    ))}
                  </fieldset>
                  <fieldset className="flex flex-wrap items-center gap-1">
                    <legend className="sr-only">{t('map.filter_edges')}</legend>
                    <span aria-hidden className="me-1 text-xs text-fg-muted">{t('map.filter_edges')}</span>
                    <Chip pressed={filters.declared} onClick={() => setFilters((x) => ({ ...x, declared: !x.declared }))}>
                      {t('map.legend_declared')}
                    </Chip>
                    <Chip pressed={filters.inferred} onClick={() => setFilters((x) => ({ ...x, inferred: !x.inferred }))}>
                      {t('map.legend_inferred')}
                    </Chip>
                  </fieldset>
                  <Select
                    aria-label={t('map.filter_domain')}
                    size="sm"
                    value={filters.domain}
                    onChange={(e) => setFilters((x) => ({ ...x, domain: e.target.value }))}
                    options={domains}
                    placeholder={t('map.filter_domain_any')}
                    className="w-44"
                  />
                  <label className="flex items-center gap-2 text-xs text-fg">
                    <Switch checked={filters.personalOnly} onCheckedChange={(v) => setFilters((x) => ({ ...x, personalOnly: v }))} aria-label={t('map.filter_personal_only')} />
                    {t('map.filter_personal_only')}
                  </label>
                  {filterCount > 0 && (
                    <Button variant="ghost" size="sm" icon={<X aria-hidden />} onClick={() => setFilters(NO_FILTERS)}>
                      {t('filters.clear')}
                    </Button>
                  )}
                </div>
              )}
              <div ref={canvasRef} className="relative min-h-0 flex-1">
                {visible.nodes.length === 0 ? (
                  <EmptyState
                    compact
                    icon={<Filter />}
                    title={t('map.filtered_empty_title')}
                    description={t('map.filtered_empty_body')}
                    action={
                      <Button variant="secondary" size="sm" onClick={() => setFilters(NO_FILTERS)}>
                        {t('filters.clear')}
                      </Button>
                    }
                  />
                ) : failed ? (
                  <Banner tone="danger" title={t('map.layout_failed')}>
                    {t('map.layout_failed_body')}
                  </Banner>
                ) : (
                  <GraphCanvas<MapFlowNode, MapFlowEdge>
                    nodes={flow.nodes}
                    edges={flow.edges}
                    nodeTypes={NODE_TYPES}
                    labels={{
                      canvas: t('map.canvas_label'),
                      zoomIn: t('map.zoom_in'),
                      zoomOut: t('map.zoom_out'),
                      fit: t('map.fit'),
                      minimap: t('map.minimap'),
                      nodeHelp: t('map.node_help'),
                    }}
                    fitKey={layout?.key}
                    focus={emph.key !== 'none' ? { key: emph.key, ids: emph.fit } : null}
                    onActivate={activate}
                    onPaneClick={() => {
                      setHover(null);
                      if (mode === 'explore' && focusId) focus(null);
                    }}
                    onEdgeMouseEnter={onEdgeEnter}
                    onEdgeMouseLeave={() => setHover(null)}
                    minimapNodeClass={(n) =>
                      n.type === 'group'
                        ? 'graph-mm--group'
                        : cn(
                            n.data.table.pdpl_max === 'sensitive' ? 'graph-mm--danger' : n.data.table.pdpl_max === 'personal' ? 'graph-mm--info' : 'graph-mm--neutral',
                            n.data.emphasis === 'dim' && 'graph-mm--dim',
                          )
                    }
                  >
                    {pending && (
                      <div className="pointer-events-none absolute inset-0 grid place-items-center bg-surface-2/60">
                        <span className="flex items-center gap-2 rounded-md bg-surface px-3 py-2 text-sm text-fg-muted shadow-xs">
                          <Spinner />
                          {t('map.laying_out', { value: f.number(visible.nodes.length) })}
                        </span>
                      </div>
                    )}
                    {hover && (
                      <div
                        role="tooltip"
                        className="pointer-events-none absolute z-30 flex w-80 flex-col items-start gap-1.5 rounded-lg border border-line bg-surface p-3 text-start shadow-pop"
                        style={{ left: Math.min(hover.x + 14, (canvasRef.current?.clientWidth ?? 400) - 330), top: hover.y + 14 }}
                      >
                        <JoinText edge={hover.edge} names={{ table: nameOf }} />
                        <EdgeKindBadge declared={hover.edge.declared} confidence={hover.edge.confidence} />
                        {hover.edge.declared ? (
                          <p className="text-xs text-fg-muted">{t('map.edge_declared_help')}</p>
                        ) : (
                          <ul className="num flex flex-col gap-0.5 text-xs text-fg-muted">
                            <li>{t('map.evidence_name', { value: f.percent(hover.edge.evidence.name_score ?? 0) })}</li>
                            <li>
                              {t('map.evidence_overlap', {
                                value: f.percent(hover.edge.evidence.overlap ?? 0),
                                checked: f.number(hover.edge.evidence.checked ?? 0),
                              })}
                            </li>
                            <li>{t('map.evidence_orphans', { value: f.percent(hover.edge.evidence.orphan_rate ?? 0, 1) })}</li>
                          </ul>
                        )}
                        <p className="text-2xs text-fg-subtle">{hover.edge.ownership ? t('map.edge_ownership') : t('map.edge_role')}</p>
                      </div>
                    )}
                  </GraphCanvas>
                )}
              </div>
            </Card>
            <Card className="h-fit overflow-hidden xl:sticky xl:top-20 xl:max-h-[calc(100dvh-6rem)] xl:overflow-y-auto">{panel}</Card>
          </div>

          <Card className="p-4">
            <MapLegend />
          </Card>
        </div>
      )}
      <ColumnDrawer columnId={openColumn} onClose={() => setOpenColumn(null)} />
    </div>
  );
}
