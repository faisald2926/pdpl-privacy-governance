import type { Edge, Node } from '@xyflow/react';
import type { GraphEdgeData } from '@/components/graph/FloatingEdge';
import { adjacency, withinHops } from '@/components/graph/algorithms';
import type { LayoutBox, LayoutInput } from '@/components/graph/layout';
import type { DataMap, JoinPath, Linkability, MapColumn, MapEdge, MapNode, NdmoLevel, PdplCategory } from '../../types';

/* The data map's model: filters, emphasis (focus, join path, linkability, spotlight) and React Flow elements. */

export const NODE_W = 236;
export const NODE_H = 92;
export const GROUP_HEADER = 40;

export type MapMode = 'explore' | 'path' | 'trace';

export interface MapFilters {
  pdpl: PdplCategory[]; // empty = every category
  ndmo: NdmoLevel[];
  domain: string; // '' = every domain
  declared: boolean;
  inferred: boolean;
  personalOnly: boolean;
}

export const NO_FILTERS: MapFilters = { pdpl: [], ndmo: [], domain: '', declared: true, inferred: true, personalOnly: false };

export function activeFilterCount(f: MapFilters): number {
  return (f.pdpl.length ? 1 : 0) + (f.ndmo.length ? 1 : 0) + (f.domain ? 1 : 0) + (!f.declared || !f.inferred ? 1 : 0) + (f.personalOnly ? 1 : 0);
}

export type Emphasis = 'normal' | 'dim' | 'focus' | 'near' | 'path' | 'direct' | 'value' | 'indirect' | 'spot' | 'match';

export interface TableNodeData extends Record<string, unknown> {
  table: MapNode;
  emphasis: Emphasis;
  selected: boolean;
  labels: TableNodeLabels;
}

export interface TableNodeLabels {
  rows: string;
  personal: string;
  sensitive: string;
  pending: string;
  value: string;
  ndmo: string;
  noKey: string;
  aria: string;
  /** Tooltip of the notes count on the card. */
  notes: (total: number, unconfirmed: number) => string;
}

export interface GroupNodeData extends Record<string, unknown> {
  title: string;
  subtitle: string;
  level: 'source' | 'domain';
  dim: boolean;
}

export type TableFlowNode = Node<TableNodeData, 'table'>;
export type GroupFlowNode = Node<GroupNodeData, 'group'>;
export type MapFlowNode = TableFlowNode | GroupFlowNode;
export type MapFlowEdge = Edge<GraphEdgeData, 'floating'> & { data: GraphEdgeData & { edge: MapEdge } };

export function tableLabel(t: Pick<MapNode, 'schema_name' | 'table_name'>): string {
  return t.schema_name ? `${t.schema_name}.${t.table_name}` : t.table_name;
}

export function groupId(sourceId: string, domain: string | null): string {
  return `dom:${sourceId}:${domain ?? ''}`;
}

export function sourceGroupId(sourceId: string): string {
  return `src:${sourceId}`;
}

/** Tables and relationships that pass the filters. */
export function visibleGraph(map: DataMap, f: MapFilters): { nodes: MapNode[]; edges: MapEdge[] } {
  const nodes = map.nodes.filter(
    (n) =>
      (!f.pdpl.length || f.pdpl.includes(n.pdpl_max)) &&
      (!f.ndmo.length || f.ndmo.includes(n.ndmo_max)) &&
      (!f.domain || (n.domain_key ?? '') === f.domain) &&
      (!f.personalOnly || n.pdpl_max !== 'non_personal'),
  );
  const ids = new Set(nodes.map((n) => n.id));
  const edges = map.edges.filter(
    (e) => ids.has(e.from_table_id) && ids.has(e.to_table_id) && (e.declared ? f.declared : f.inferred),
  );
  return { nodes, edges };
}

/** ELK input for the visible graph: tables in domain boxes (in source boxes when several sources show). */
export function layoutInput(nodes: MapNode[], edges: MapEdge[], aspectRatio: number): LayoutInput {
  const multi = new Set(nodes.map((n) => n.source_id)).size > 1;
  const groups = new Map<string, { id: string; parentId?: string; headerHeight: number }>();
  for (const n of nodes) {
    const gid = groupId(n.source_id, n.domain_key);
    if (multi && !groups.has(sourceGroupId(n.source_id))) groups.set(sourceGroupId(n.source_id), { id: sourceGroupId(n.source_id), headerHeight: GROUP_HEADER });
    if (!groups.has(gid)) groups.set(gid, { id: gid, parentId: multi ? sourceGroupId(n.source_id) : undefined, headerHeight: GROUP_HEADER });
  }
  return {
    groups: [...groups.values()],
    nodes: nodes.map((n) => ({ id: n.id, parentId: groupId(n.source_id, n.domain_key), width: NODE_W, height: NODE_H })),
    edges: edges.map((e) => ({ id: e.id, source: e.from_table_id, target: e.to_table_id })),
    aspectRatio,
  };
}

export function layoutKey(nodes: MapNode[], edges: MapEdge[]): string {
  return `${nodes.length}:${edges.length}:${nodes.map((n) => n.id.slice(0, 8)).join('')}:${edges.map((e) => e.id.slice(0, 4)).join('')}`;
}

export interface EmphasisInput {
  mode: MapMode;
  focusId?: string | null;
  hops: number;
  path?: JoinPath | null;
  trace?: Linkability | null;
  spotlight?: string[] | null;
  matches?: Set<string>;
}

export interface EmphasisResult {
  nodes: Map<string, Emphasis>;
  edges: Map<string, { state: 'normal' | 'highlight' | 'dim'; tone: GraphEdgeData['tone'] }>;
  /** Node ids to fit the view on when the emphasis changes. */
  fit: string[];
  key: string;
}

/** Who is in front and who fades back, for the current mode. */
export function emphasis(nodes: MapNode[], edges: MapEdge[], input: EmphasisInput): EmphasisResult {
  const out: EmphasisResult = { nodes: new Map(), edges: new Map(), fit: [], key: 'none' };
  const dimAll = () => {
    for (const n of nodes) out.nodes.set(n.id, 'dim');
    for (const e of edges) out.edges.set(e.id, { state: 'dim', tone: 'default' });
  };
  const ids = new Set(nodes.map((n) => n.id));

  if (input.mode === 'path' && input.path?.found && input.path.hops.length) {
    dimAll();
    const onPath = new Set<string>();
    for (const h of input.path.hops) {
      onPath.add(h.start_table_id);
      onPath.add(h.end_table_id);
      out.edges.set(h.edge_id, { state: 'highlight', tone: 'primary' });
    }
    for (const id of onPath) if (ids.has(id)) out.nodes.set(id, 'path');
    out.fit = [...onPath].filter((id) => ids.has(id));
    out.key = `path:${input.path.from_table_id}:${input.path.to_table_id}`;
    return out;
  }

  if (input.mode === 'trace' && input.trace) {
    dimAll();
    const t = input.trace;
    for (const r of t.indirect) if (ids.has(r.table_id)) out.nodes.set(r.table_id, 'indirect');
    for (const r of t.value_match) if (ids.has(r.table_id)) out.nodes.set(r.table_id, 'value');
    for (const r of t.direct) if (ids.has(r.table_id)) out.nodes.set(r.table_id, 'direct');
    for (const r of t.indirect) if (r.via_edge_id) out.edges.set(r.via_edge_id, { state: 'highlight', tone: 'info' });
    for (const r of t.direct) if (r.via_edge_id) out.edges.set(r.via_edge_id, { state: 'highlight', tone: 'danger' });
    out.fit = [...t.direct, ...t.value_match].map((r) => r.table_id).filter((id) => ids.has(id));
    out.key = `trace:${t.column_id}`;
    return out;
  }

  if (input.spotlight?.length) {
    dimAll();
    for (const id of input.spotlight) if (ids.has(id)) out.nodes.set(id, 'spot');
    for (const e of edges) {
      if (input.spotlight.includes(e.from_table_id) || input.spotlight.includes(e.to_table_id)) out.edges.set(e.id, { state: 'normal', tone: 'default' });
    }
    out.fit = input.spotlight.filter((id) => ids.has(id));
    out.key = `spot:${input.spotlight.join(',')}`;
    return out;
  }

  if (input.mode === 'explore' && input.focusId && ids.has(input.focusId)) {
    const adj = adjacency(edges.map((e) => ({ source: e.from_table_id, target: e.to_table_id })));
    const near = withinHops(adj, input.focusId, input.hops);
    for (const n of nodes) out.nodes.set(n.id, n.id === input.focusId ? 'focus' : near.has(n.id) ? 'near' : 'dim');
    for (const e of edges) {
      const touches = e.from_table_id === input.focusId || e.to_table_id === input.focusId;
      const inside = near.has(e.from_table_id) && near.has(e.to_table_id);
      out.edges.set(e.id, { state: touches ? 'highlight' : inside ? 'normal' : 'dim', tone: 'primary' });
    }
    out.fit = [...near.keys()];
    out.key = `focus:${input.focusId}:${input.hops}`;
    return out;
  }

  for (const n of nodes) out.nodes.set(n.id, input.matches?.has(n.id) ? 'match' : 'normal');
  for (const e of edges) out.edges.set(e.id, { state: 'normal', tone: 'default' });
  return out;
}

/** A short edge label: inferred joins show their confidence. */
export function edgeLabel(e: MapEdge, percent: (v: number) => string): string | undefined {
  return e.declared ? undefined : `~${percent(e.confidence)}`;
}

/** React Flow nodes (groups first, then tables) and edges for the laid-out, emphasised graph. */
export function flowElements(args: {
  map: DataMap;
  nodes: MapNode[];
  edges: MapEdge[];
  boxes: Map<string, LayoutBox>;
  emph: EmphasisResult;
  selectedId?: string | null;
  groupTitle: (sourceId: string, domain: string | null) => { title: string; subtitle: string };
  sourceTitle: (sourceId: string) => { title: string; subtitle: string };
  nodeLabels: (n: MapNode) => TableNodeLabels;
  edgeText: (e: MapEdge) => string | undefined;
}): { nodes: MapFlowNode[]; edges: MapFlowEdge[] } {
  const { nodes, edges, boxes, emph } = args;
  const multi = new Set(nodes.map((n) => n.source_id)).size > 1;
  const groupNodes: GroupFlowNode[] = [];
  const domainDim = new Map<string, boolean>();
  for (const n of nodes) {
    const gid = groupId(n.source_id, n.domain_key);
    const dim = (emph.nodes.get(n.id) ?? 'normal') === 'dim';
    domainDim.set(gid, (domainDim.get(gid) ?? true) && dim);
  }
  const seen = new Set<string>();
  for (const n of nodes) {
    if (multi && !seen.has(sourceGroupId(n.source_id))) {
      const sid = sourceGroupId(n.source_id);
      seen.add(sid);
      const box = boxes.get(sid);
      if (box) {
        const t = args.sourceTitle(n.source_id);
        groupNodes.push({
          id: sid,
          type: 'group',
          position: { x: box.x, y: box.y },
          width: box.width,
          height: box.height,
          data: { ...t, level: 'source', dim: false },
          selectable: false,
          focusable: false,
          draggable: false,
          zIndex: -2,
          className: 'graph-node-group',
        });
      }
    }
  }
  for (const n of nodes) {
    const gid = groupId(n.source_id, n.domain_key);
    if (seen.has(gid)) continue;
    seen.add(gid);
    const box = boxes.get(gid);
    if (!box) continue;
    const t = args.groupTitle(n.source_id, n.domain_key);
    groupNodes.push({
      id: gid,
      type: 'group',
      parentId: multi ? sourceGroupId(n.source_id) : undefined,
      position: { x: box.x, y: box.y },
      width: box.width,
      height: box.height,
      data: { ...t, level: 'domain', dim: domainDim.get(gid) ?? false },
      selectable: false,
      focusable: false,
      draggable: false,
      zIndex: -1,
      className: 'graph-node-group',
    });
  }
  const tableNodes: TableFlowNode[] = [];
  for (const n of nodes) {
    const box = boxes.get(n.id);
    if (!box) continue;
    const labels = args.nodeLabels(n);
    tableNodes.push({
      id: n.id,
      type: 'table',
      parentId: groupId(n.source_id, n.domain_key),
      position: { x: box.x, y: box.y },
      width: NODE_W,
      height: NODE_H,
      data: { table: n, emphasis: emph.nodes.get(n.id) ?? 'normal', selected: args.selectedId === n.id, labels },
      ariaLabel: labels.aria,
      draggable: false,
      selected: args.selectedId === n.id,
    });
  }
  const flowEdges: MapFlowEdge[] = edges.map((e) => {
    const state = emph.edges.get(e.id) ?? { state: 'normal' as const, tone: 'default' as const };
    return {
      id: e.id,
      type: 'floating',
      source: e.from_table_id,
      target: e.to_table_id,
      zIndex: state.state === 'highlight' ? 2 : 0,
      data: { variant: e.declared ? 'solid' : 'dashed', state: state.state, tone: state.tone, label: args.edgeText(e), edge: e },
    };
  });
  return { nodes: [...groupNodes, ...tableNodes], edges: flowEdges };
}

/** Identifier columns a person can trace (direct identifiers that are personal), by table. */
export function identifierColumns(map: DataMap): MapColumn[] {
  return map.columns.filter((c) => c.identifier_strength === 'direct' && c.pdpl_category !== 'non_personal');
}

export interface SearchHit {
  kind: 'table' | 'column';
  tableId: string;
  columnId?: string;
  label: string;
}

/** Table and column hits for a query (tables first), at most `limit`. */
export function searchMap(map: DataMap, query: string, limit = 8): SearchHit[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const names = new Map(map.nodes.map((n) => [n.id, tableLabel(n)] as const));
  const tables: SearchHit[] = map.nodes
    .filter((n) => tableLabel(n).toLowerCase().includes(q))
    .map((n) => ({ kind: 'table', tableId: n.id, label: tableLabel(n) }));
  const columns: SearchHit[] = map.columns
    .filter((c) => c.name.toLowerCase().includes(q))
    .map((c) => ({ kind: 'column', tableId: c.table_id, columnId: c.id, label: `${names.get(c.table_id) ?? ''}.${c.name}` }));
  return [...tables, ...columns].slice(0, limit);
}
