import '@xyflow/react/dist/style.css';
import './flow.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  MiniMap,
  getNodesBounds,
  useNodesInitialized,
  useStoreApi,
  useNodesState,
  useReactFlow,
  type Node,
} from '@xyflow/react';
import { Download, Info, Maximize2, ShieldCheck, ShieldEllipsis, Workflow } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import { useTheme } from '@/app/theme/ThemeProvider';
import { Badge, Button, Card, CardHeader, EmptyState, Skeleton, Spinner, toast } from '@/components/ui';
import { FLOW_STAGES, useActivityFlow, useRequestEvidence, type ActivityFlow, type FlowEdgeData } from '../../api';
import { useCatalogLinks } from '../../catalogLinks';
import { FlowContext, neighbourhood, type FlowContextValue, type Highlight } from './context';
import { exportFlowImage } from './exportImage';
import { DetailsOverlay, FlowPanel } from './FlowPanel';
import { layoutFlow } from './layout';
import { CardNode, FlowEdgeView, StageNode, type CardNodeType, type FlowEdgeType, type StageNodeType } from './nodes';
import { nodeTitle } from './nodeText';

/*
 * The data-flow map of one processing activity (activity page, `?tab=flow`, `&focus=<node>`).
 * Loaded lazily with its libraries (@xyflow/react, ELK, html-to-image). The canvas stays
 * left-to-right in both languages; the panels around it follow the page direction.
 */

type RFNode = CardNodeType | StageNodeType;
const nodeTypes = { card: CardNode, stage: StageNode };
const edgeTypes = { flow: FlowEdgeView };

interface Palette {
  line: string;
  crossBorder: string;
  unknown: string;
  grid: string;
}

function readPalette(): Palette {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  return {
    line: v('--c-line-strong', '#c9d2d9'),
    crossBorder: v('--c-sev2-dot', '#d9662a'),
    unknown: v('--c-warning', '#b06a00'),
    grid: v('--c-line', '#e2e7eb'),
  };
}

function edgeColor(e: FlowEdgeData, p: Palette): string {
  return e.cross_border ? p.crossBorder : e.unknown ? p.unknown : p.line;
}

const MIN_READABLE_ZOOM = 0.62;
const NO_EDGES: FlowEdgeType[] = [];
// Width of the floating details card (w-80) and its margin.
const DETAILS_WIDTH = 332;

/** Fit the whole map when it stays readable; otherwise keep a readable zoom and start at the first stage. */
function readableViewport(nodes: Node[], size: { width: number; height: number }) {
  const bounds = getNodesBounds(nodes);
  const pad = 24;
  const fit = Math.min((size.width - pad * 2) / Math.max(bounds.width, 1), (size.height - pad * 2) / Math.max(bounds.height, 1), 1);
  const zoom = Math.max(fit, MIN_READABLE_ZOOM);
  const x = bounds.width * zoom <= size.width - pad * 2 ? (size.width - bounds.width * zoom) / 2 - bounds.x * zoom : pad - bounds.x * zoom;
  const y = bounds.height * zoom <= size.height - pad * 2 ? (size.height - bounds.height * zoom) / 2 - bounds.y * zoom : pad - bounds.y * zoom;
  return { x, y, zoom };
}

/** A deep-linked node (`&focus=`) at full size, centred in the room left of the details card. */
function centredOn(node: Node, size: { width: number; height: number }) {
  const zoom = 1;
  const w = node.measured?.width ?? 232;
  const h = node.measured?.height ?? 80;
  const room = size.width >= 640 ? size.width - DETAILS_WIDTH : size.width;
  return { x: room / 2 - (node.position.x + w / 2) * zoom, y: size.height / 2 - (node.position.y + h / 2) * zoom, zoom };
}

function Canvas({
  flow,
  palette,
  dark,
  onHover,
  onSelect,
  focus,
}: {
  flow: ActivityFlow;
  palette: Palette;
  dark: boolean;
  onHover: (id: string | null) => void;
  onSelect: (id: string | null) => void;
  focus: string | null;
}) {
  const { t } = useTranslation('risk');
  const f = useFormat();
  const rf = useReactFlow<RFNode, FlowEdgeType>();
  const initial = useMemo<RFNode[]>(
    () =>
      flow.nodes.map((n) => ({
        id: n.id,
        type: 'card' as const,
        position: { x: 0, y: 0 },
        data: { node: n },
        draggable: false,
        connectable: false,
        style: { visibility: 'hidden' as const },
        ariaLabel: nodeTitle(n, t, f),
      })),
    [flow.nodes, t, f],
  );
  const [nodes, setNodes, onNodesChange] = useNodesState<RFNode>(initial);
  const edges = useMemo<FlowEdgeType[]>(
    () =>
      flow.edges.map((e) => {
        const color = edgeColor(e, palette);
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: 'flow' as const,
          data: { edge: e, color },
          focusable: false,
          selectable: false,
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        };
      }),
    [flow.edges, palette],
  );
  const initialized = useNodesInitialized();
  const store = useStoreApi<RFNode, FlowEdgeType>();
  const laidOut = useRef(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!initialized || laidOut.current) return;
    laidOut.current = true;
    const measured = rf.getNodes();
    const stageOf = new Map(flow.nodes.map((n) => [n.id, n.stage]));
    layoutFlow(
      measured.map((n) => ({ id: n.id, stage: stageOf.get(n.id) ?? 'purpose', width: n.measured?.width ?? 232, height: n.measured?.height ?? 80 })),
      flow.edges,
    )
      .then((result) => {
        const stageNodes: StageNodeType[] = [...result.columns].map(([stage, col]) => ({
          id: `stage:${stage}`,
          type: 'stage' as const,
          position: { x: col.x, y: result.top - 46 },
          data: { stage, index: FLOW_STAGES.indexOf(stage), width: col.width },
          draggable: false,
          selectable: false,
          connectable: false,
          focusable: false,
        }));
        const placed = measured.map((n) => ({ ...n, position: result.positions.get(n.id) ?? n.position, style: undefined }));
        setNodes([...placed, ...stageNodes]);
        setReady(true);
        // Computed from the laid-out positions (the store may not hold them yet on the next frame).
        const size = { width: store.getState().width, height: store.getState().height };
        const target = focus ? placed.find((n) => n.id === focus) : undefined;
        const viewport = target ? centredOn(target, size) : readableViewport(placed, size);
        window.requestAnimationFrame(() => void rf.setViewport(viewport, { duration: target ? 250 : 0 }));
      })
      .catch(() => setFailed(true));
  }, [initialized, rf, store, flow.nodes, flow.edges, setNodes, focus]);

  if (failed) return <EmptyState compact title={t('flow.layout_failed')} description={t('flow.layout_failed_body')} />;
  return (
    <>
      <ReactFlow<RFNode, FlowEdgeType>
        nodes={nodes}
        edges={ready ? edges : NO_EDGES}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onNodeMouseEnter={(_, n) => n.type === 'card' && onHover(n.id)}
        onNodeMouseLeave={() => onHover(null)}
        onNodeClick={(_, n) => n.type === 'card' && onSelect(n.id)}
        onPaneClick={() => onSelect(null)}
        onSelectionChange={({ nodes: chosen }) => {
          const card = chosen.find((n: Node) => n.type === 'card');
          if (card) onSelect(card.id);
        }}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesFocusable={false}
        elementsSelectable
        minZoom={0.2}
        maxZoom={1.6}
        // The page keeps scrolling over the map: zoom with Ctrl + wheel, a pinch or the controls.
        zoomOnScroll={false}
        preventScrolling={false}
        zoomActivationKeyCode="Control"
        colorMode={dark ? 'dark' : 'light'}
        proOptions={{ hideAttribution: false }}
        aria-label={t('flow.canvas_label', { name: f.l10n(flow.name) })}
      >
        <Background gap={24} size={1} color={palette.grid} />
        <Controls showInteractive={false} position="bottom-left" />
        <MiniMap pannable zoomable position="bottom-right" style={{ width: 168, height: 104 }} ariaLabel={t('flow.minimap')} nodeStrokeWidth={3} maskColor={dark ? 'rgb(0 0 0 / 0.45)' : 'rgb(240 244 246 / 0.6)'} />
      </ReactFlow>
      {!ready && (
        <div className="absolute inset-0 grid place-items-center bg-surface-2/60">
          <Spinner />
        </div>
      )}
    </>
  );
}

function Toolbar({ flow, containerRef }: { flow: ActivityFlow; containerRef: React.RefObject<HTMLDivElement | null> }) {
  const { t } = useTranslation('risk');
  const rf = useReactFlow();
  const [busy, setBusy] = useState(false);
  const run = (kind: 'png' | 'svg') => {
    if (!containerRef.current) return;
    setBusy(true);
    exportFlowImage(kind, containerRef.current, rf.getNodes(), `data-flow-${flow.activity_id.slice(0, 8)}`)
      .catch(() => toast.error(t('flow.export_failed')))
      .finally(() => setBusy(false));
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="ghost" icon={<Maximize2 aria-hidden />} onClick={() => void rf.fitView({ padding: 0.06, duration: 250 })}>
        {t('flow.fit')}
      </Button>
      <Button size="sm" variant="secondary" icon={<Download aria-hidden />} loading={busy} onClick={() => run('png')}>
        PNG
      </Button>
      <Button size="sm" variant="secondary" icon={<Download aria-hidden />} loading={busy} onClick={() => run('svg')}>
        SVG
      </Button>
    </div>
  );
}

function Legend() {
  const { t } = useTranslation('risk');
  const swatch = 'inline-block h-4 w-6 shrink-0 rounded-sm';
  return (
    <div className="flex flex-col gap-3 px-5 py-4">
      <p className="text-xs font-semibold text-fg-muted">{t('flow.legend.title')}</p>
      <ul className="grid gap-x-6 gap-y-2 text-xs text-fg-muted sm:grid-cols-2 xl:grid-cols-3">
        <li className="flex items-center gap-2">
          <span aria-hidden className={`${swatch} border border-line-strong bg-surface`} />
          {t('flow.legend.known')}
        </li>
        <li className="flex items-center gap-2">
          <span aria-hidden className={`${swatch} border-2 border-dashed border-warning bg-warning-soft`} />
          {t('flow.legend.unknown')}
        </li>
        <li className="flex items-center gap-2">
          <span aria-hidden className={`${swatch} border-2 border-dashed border-ai bg-ai-soft`} />
          {t('flow.legend.suggested')}
        </li>
        <li className="flex items-center gap-2">
          <span aria-hidden className={`${swatch} border border-sev3-line bg-surface shadow-[inset_0_3px_0_var(--c-sev3-dot)]`} />
          {t('flow.legend.sensitive')}
        </li>
        <li className="flex items-center gap-2">
          <svg aria-hidden width="24" height="8" className="shrink-0">
            <line x1="0" y1="4" x2="24" y2="4" stroke="var(--c-sev2-dot)" strokeWidth="2.5" />
          </svg>
          {t('flow.legend.cross_border')}
        </li>
        <li className="flex items-center gap-2">
          <svg aria-hidden width="24" height="8" className="shrink-0">
            <line x1="0" y1="4" x2="24" y2="4" stroke="var(--c-warning)" strokeWidth="1.5" strokeDasharray="5 3" />
          </svg>
          {t('flow.legend.unknown_flow')}
        </li>
        <li className="flex items-center gap-2">
          <Badge size="sm" tone="info">
            <span dir="ltr">LIK</span>
          </Badge>
          <Badge size="sm" tone="sev2">
            <span dir="ltr">SEV</span>
          </Badge>
          {t('flow.legend.factor')}
        </li>
        <li className="flex items-center gap-2">
          <Badge size="sm" tone="warning" variant="provisional">
            <span dir="ltr">LIK</span>
          </Badge>
          {t('flow.legend.assumed')}
        </li>
        <li className="flex items-center gap-2">
          <ShieldCheck aria-hidden className="size-4 text-success" />
          <ShieldEllipsis aria-hidden className="size-4 text-fg-subtle" />
          {t('flow.legend.safeguards')}
        </li>
      </ul>
      <details className="rounded-md border border-line bg-surface-2 px-3 py-2 text-sm">
        <summary className="flex cursor-pointer items-center gap-2 font-medium text-fg">
          <Info aria-hidden className="size-4 text-primary" />
          {t('flow.how.title')}
        </summary>
        <ol className="mt-2 flex list-inside list-decimal flex-col gap-1 text-fg-muted">
          <li>{t('flow.how.columns')}</li>
          <li>{t('flow.how.factors')}</li>
          <li>{t('flow.how.unknown')}</li>
          <li>{t('flow.how.safeguards')}</li>
          <li>{t('flow.how.interact')}</li>
        </ol>
      </details>
    </div>
  );
}

function Workspace({ flow, focus, onFocus }: { flow: ActivityFlow; focus: string | null; onFocus: (id: string | null) => void }) {
  const { t, i18n } = useTranslation('risk');
  const { can } = useAuth();
  const { resolved } = useTheme();
  const catalog = useCatalogLinks();
  const request = useRequestEvidence(flow.activity_id);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [panelHighlight, setPanelHighlight] = useState<Highlight | null>(null);
  // Re-read the colours when the theme flips (SVG markers need plain colour values). The shell
  // switches the html class in its own effect, which runs after this one: read on the next frame.
  const [palette, setPalette] = useState<Palette>(readPalette);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setPalette(readPalette()));
    return () => window.cancelAnimationFrame(frame);
  }, [resolved]);
  const selected = focus && flow.nodes.some((n) => n.id === focus) ? focus : null;

  const requestEvidence = useCallback(
    (paths: string[]) => request.mutate({ paths }, { onSuccess: () => toast.success(t('evidence.sent')) }),
    [request, t],
  );
  const highlight = panelHighlight ?? (hover ? neighbourhood(flow, hover) : null);
  const ctx: FlowContextValue = useMemo(
    () => ({
      flow,
      factors: new Map(flow.factors.map((x) => [x.id, x])),
      mitigations: new Map(flow.mitigations.map((m) => [m.id, m])),
      highlight,
      selected,
      canRequest: can('risk.edit') || can('risk.approve'),
      requesting: request.isPending,
      requestEvidence,
      catalog,
    }),
    [flow, highlight, selected, can, request.isPending, requestEvidence, catalog],
  );
  // A structural change (other nodes or edges) or another language re-measures and re-lays out.
  const signature = `${i18n.language}|${flow.nodes.map((n) => n.id).join(',')}|${flow.edges.length}`;

  return (
    <FlowContext.Provider value={ctx}>
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-4">
          <Card className="min-w-0 overflow-hidden">
            <CardHeader icon={<Workflow />} title={t('flow.title')} description={t('flow.description')} actions={<Toolbar flow={flow} containerRef={containerRef} />} />
            <div ref={containerRef} dir="ltr" className="risk-flow relative h-[40rem] border-y border-line bg-surface-2">
              <Canvas
                key={signature}
                flow={flow}
                palette={palette}
                dark={resolved === 'dark'}
                onHover={setHover}
                onSelect={onFocus}
                focus={selected}
              />
              <DetailsOverlay flow={flow} detailId={hover ?? selected} pinned={!hover && !!selected} onSelect={onFocus} />
            </div>
            <Legend />
          </Card>
          <FlowPanel flow={flow} onHighlight={setPanelHighlight} onSelect={onFocus} />
        </div>
      </div>
    </FlowContext.Provider>
  );
}

export default function FlowMap({ activityId, focus, onFocus }: { activityId: string; focus: string | null; onFocus: (id: string | null) => void }) {
  const { t } = useTranslation('risk');
  const flow = useActivityFlow(activityId);
  if (flow.isLoading) return <Skeleton className="h-[38rem] w-full" />;
  if (!flow.data) return <EmptyState title={t('flow.unavailable')} description={t('flow.unavailable_body')} />;
  return (
    <ReactFlowProvider>
      <Workspace flow={flow.data} focus={focus} onFocus={onFocus} />
    </ReactFlowProvider>
  );
}
