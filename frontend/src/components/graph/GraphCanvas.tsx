import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Background,
  BackgroundVariant,
  MiniMap,
  Panel,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStore,
  type AriaLabelConfig,
  type Edge,
  type EdgeMouseHandler,
  type EdgeTypes,
  type Node,
  type NodeChange,
  type NodeMouseHandler,
  type NodeTypes,
  type OnSelectionChangeFunc,
  type ReactFlowInstance,
  type Viewport,
} from '@xyflow/react';
import '@xyflow/react/dist/base.css';
import './graph.css';
import { Maximize, Minus, Plus } from 'lucide-react';
import { IconButton, cn } from '@/components/ui';
import { FloatingEdge, GraphMarkers } from './FloatingEdge';

/*
 * The shared graph canvas (React Flow, MIT): pan, zoom, minimap and fit, themed by the design tokens.
 * The canvas is always LTR inside (panels around it follow the page direction). Zoom sets a level of detail
 * on the wrapper (`data-zoom` far | mid | near) so cards can hide their details with CSS instead of
 * re-rendering on every zoom step. Every text comes in through props: the caller translates.
 */

export type ZoomBucket = 'far' | 'mid' | 'near';

export interface GraphCanvasLabels {
  canvas: string;
  zoomIn: string;
  zoomOut: string;
  fit: string;
  minimap: string;
  nodeHelp?: string;
}

export interface GraphCanvasProps<N extends Node, E extends Edge> {
  nodes: N[];
  edges: E[];
  nodeTypes: NodeTypes;
  edgeTypes?: EdgeTypes;
  labels: GraphCanvasLabels;
  /** Changing this key fits the whole graph (e.g. after a new layout). */
  fitKey?: string;
  /** Fits these nodes when `focus.key` changes. */
  focus?: { key: string; ids: string[] } | null;
  onNodeClick?: NodeMouseHandler<N>;
  /** A node was picked by mouse or keyboard (Enter / Space on a focused node). */
  onActivate?: (nodeId: string) => void;
  onPaneClick?: () => void;
  onEdgeMouseEnter?: EdgeMouseHandler<E>;
  onEdgeMouseLeave?: EdgeMouseHandler<E>;
  onSelectionChange?: OnSelectionChangeFunc<N, E>;
  minimapNodeClass?: (node: N) => string;
  /** Receives the React Flow instance (for export and programmatic moves). */
  onReady?: (instance: ReactFlowInstance<N, E>) => void;
  /** Overlays inside the canvas: top (toolbar), bottom (legend), and anything absolutely positioned. */
  top?: ReactNode;
  bottom?: ReactNode;
  children?: ReactNode;
  className?: string;
}

const DEFAULT_EDGE_TYPES: EdgeTypes = { floating: FloatingEdge };

function bucketFor(zoom: number): ZoomBucket {
  if (zoom < 0.45) return 'far';
  if (zoom < 0.8) return 'mid';
  return 'near';
}

/* Fits the view once the canvas has a size and holds the nodes: the whole graph after a new layout, or the
 * focused nodes when a focus is set (animated when it changes later). Nodes carry explicit sizes, so hidden
 * (not yet rendered) nodes count: only visible elements are drawn, so off-screen nodes are never measured. */
function Fitter({ fitKey, focus, count }: { fitKey?: string; focus?: { key: string; ids: string[] } | null; count: number }) {
  const flow = useReactFlow();
  const width = useStore((s) => s.width);
  const height = useStore((s) => s.height);
  const loaded = useStore((s) => s.nodeLookup.size);
  const ready = count > 0 && width > 0 && height > 0 && loaded >= count;
  const fitted = useRef<string | undefined>(undefined);
  const focused = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!ready || fitKey === undefined) return;
    const newLayout = fitted.current !== fitKey;
    const newFocus = !!focus?.ids.length && focused.current !== focus.key;
    if (!newLayout && !newFocus) return;
    fitted.current = fitKey;
    if (focus) focused.current = focus.key;
    const frame = requestAnimationFrame(() => {
      if (focus?.ids.length) {
        void flow.fitView({ nodes: focus.ids.map((id) => ({ id })), padding: 0.3, maxZoom: 1.1, duration: newLayout ? 0 : 450, includeHiddenNodes: true });
      } else {
        void flow.fitView({ padding: 0.06, maxZoom: 1, duration: 0, includeHiddenNodes: true });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, fitKey, focus, flow]);
  return null;
}

function Controls({ labels }: { labels: GraphCanvasLabels }) {
  const flow = useReactFlow();
  return (
    <Panel position="bottom-left" className="graph-controls">
      <IconButton label={labels.zoomIn} variant="secondary" size="sm" icon={<Plus aria-hidden />} onClick={() => void flow.zoomIn({ duration: 150 })} />
      <IconButton label={labels.zoomOut} variant="secondary" size="sm" icon={<Minus aria-hidden />} onClick={() => void flow.zoomOut({ duration: 150 })} />
      <IconButton label={labels.fit} variant="secondary" size="sm" icon={<Maximize aria-hidden />} onClick={() => void flow.fitView({ padding: 0.06, duration: 300, includeHiddenNodes: true })} />
    </Panel>
  );
}

function Canvas<N extends Node, E extends Edge>(props: GraphCanvasProps<N, E>) {
  const { labels } = props;
  const [zoom, setZoom] = useState<ZoomBucket>('mid');
  const onMove = useCallback((_: unknown, viewport: Viewport) => {
    const next = bucketFor(viewport.zoom);
    setZoom((prev) => (prev === next ? prev : next));
  }, []);
  const { onActivate } = props;
  // Nodes are controlled by the caller; a selection change is read as "picked" (mouse and keyboard alike).
  const onNodesChange = useCallback(
    (changes: NodeChange<N>[]) => {
      const picked = changes.find((c) => c.type === 'select' && c.selected);
      if (picked && picked.type === 'select') onActivate?.(picked.id);
    },
    [onActivate],
  );
  const aria: Partial<AriaLabelConfig> = {
    'controls.ariaLabel': labels.canvas,
    'controls.zoomIn.ariaLabel': labels.zoomIn,
    'controls.zoomOut.ariaLabel': labels.zoomOut,
    'controls.fitView.ariaLabel': labels.fit,
    'minimap.ariaLabel': labels.minimap,
    ...(labels.nodeHelp ? { 'node.a11yDescription.default': labels.nodeHelp } : {}),
  };
  return (
    <div dir="ltr" data-zoom={zoom} className={cn('graph-canvas relative h-full w-full', props.className)}>
      <GraphMarkers />
      <ReactFlow<N, E>
        nodes={props.nodes}
        edges={props.edges}
        nodeTypes={props.nodeTypes}
        edgeTypes={props.edgeTypes ?? DEFAULT_EDGE_TYPES}
        onNodeClick={props.onNodeClick}
        onNodesChange={onNodesChange}
        onPaneClick={props.onPaneClick}
        onEdgeMouseEnter={props.onEdgeMouseEnter}
        onEdgeMouseLeave={props.onEdgeMouseLeave}
        onSelectionChange={props.onSelectionChange}
        onInit={props.onReady}
        onMove={onMove}
        aria-label={labels.canvas}
        ariaLabelConfig={aria}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesFocusable={false}
        elementsSelectable
        onlyRenderVisibleElements
        minZoom={0.05}
        maxZoom={2}
        zoomOnDoubleClick={false}
        selectNodesOnDrag={false}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} className="graph-background" />
        <MiniMap<N>
          pannable
          zoomable
          ariaLabel={labels.minimap}
          className="graph-minimap"
          style={{ width: 168, height: 112 }}
          nodeClassName={props.minimapNodeClass}
          nodeBorderRadius={3}
          maskColor="transparent"
        />
        <Controls labels={labels} />
        <Fitter fitKey={props.fitKey} focus={props.focus} count={props.nodes.length} />
        {props.top && <Panel position="top-left" className="graph-panel-top">{props.top}</Panel>}
        {props.bottom && <Panel position="bottom-center" className="graph-panel-bottom">{props.bottom}</Panel>}
      </ReactFlow>
      {props.children}
    </div>
  );
}

/** Pan / zoom / minimap / fit canvas for node-link diagrams. */
export function GraphCanvas<N extends Node, E extends Edge>(props: GraphCanvasProps<N, E>) {
  return (
    <ReactFlowProvider>
      <Canvas<N, E> {...props} />
    </ReactFlowProvider>
  );
}
