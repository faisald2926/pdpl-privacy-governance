import * as ElkApi from 'elkjs/lib/elk-api';
import type { ELK, ElkNode } from 'elkjs/lib/elk-api';
import elkWorkerUrl from 'elkjs/lib/elk-worker.min.js?url';
import { FLOW_STAGES, type FlowStage } from '../../api';

/*
 * Layered left-to-right layout (ELK) for the data-flow map. Every stage is an ELK partition,
 * so the columns keep the order data subjects -> ... -> retention whatever the edges say, and
 * ELK only orders nodes inside a column to keep crossings low. The layout runs in a Web Worker
 * (the ELK engine is large), loaded only with this page.
 */

export interface LayoutInput {
  id: string;
  stage: FlowStage;
  width: number;
  height: number;
}

export interface LayoutResult {
  positions: Map<string, { x: number; y: number }>;
  /** Left edge and width of each stage's column (for the stage headings). */
  columns: Map<FlowStage, { x: number; width: number }>;
  top: number;
}

type ElkConstructor = new (args?: { workerUrl?: string }) => ELK;
let engine: ELK | null = null;

function elk(): ELK {
  if (!engine) {
    // elk-api is CommonJS: depending on the bundler's interop the class sits at `default` or
    // `default.default`. Unwrap until the constructor is found.
    let candidate: unknown = ElkApi;
    for (let i = 0; i < 3 && typeof candidate !== 'function'; i += 1) {
      candidate = (candidate as { default?: unknown }).default;
    }
    const Ctor = candidate as ElkConstructor;
    engine = new Ctor({ workerUrl: elkWorkerUrl });
  }
  return engine;
}

export async function layoutFlow(nodes: LayoutInput[], edges: { id: string; source: string; target: string }[]): Promise<LayoutResult> {
  const graph: ElkNode = {
    id: 'flow',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.partitioning.activate': 'true',
      'elk.separateConnectedComponents': 'false',
      'elk.layered.spacing.nodeNodeBetweenLayers': '64',
      'elk.spacing.nodeNode': '22',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.crossingMinimization.forceNodeModelOrder': 'false',
      'elk.padding': '[top=8,left=8,bottom=8,right=8]',
    },
    children: nodes.map((n) => ({
      id: n.id,
      width: n.width,
      height: n.height,
      layoutOptions: { 'elk.partitioning.partition': String(FLOW_STAGES.indexOf(n.stage)) },
    })),
    edges: edges.map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  };
  const result = await elk().layout(graph);
  const positions = new Map<string, { x: number; y: number }>();
  const columns = new Map<FlowStage, { x: number; width: number }>();
  const stageOf = new Map(nodes.map((n) => [n.id, n.stage]));
  let top = Number.POSITIVE_INFINITY;
  for (const child of result.children ?? []) {
    const x = child.x ?? 0;
    const y = child.y ?? 0;
    positions.set(child.id, { x, y });
    top = Math.min(top, y);
    const stage = stageOf.get(child.id);
    if (!stage) continue;
    const width = child.width ?? 0;
    const column = columns.get(stage);
    if (!column) columns.set(stage, { x, width });
    else {
      const left = Math.min(column.x, x);
      const right = Math.max(column.x + column.width, x + width);
      columns.set(stage, { x: left, width: right - left });
    }
  }
  return { positions, columns, top: Number.isFinite(top) ? top : 0 };
}
