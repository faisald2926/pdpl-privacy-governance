import type { ELK, ElkExtendedEdge, ElkNode, LayoutOptions } from 'elkjs/lib/elk-api';

/*
 * Compound graph layout with ELK, run in a Web Worker (elkjs is loaded only when a page lays out a graph).
 *
 * Model: boxes (groups) can contain groups or leaves; leaves are fixed-size cards. A group whose children
 * are leaves is laid out with ELK "layered" on its own internal edges (disconnected parts are packed in rows);
 * a group of groups, and the root, use "rectpacking" in an order that keeps strongly connected groups next to
 * each other. Edges between groups do not steer ELK: the canvas draws them as floating edges.
 *
 * Positions come back relative to the parent box, which is what React Flow expects for child nodes.
 */

export interface LayoutGroup {
  id: string;
  parentId?: string;
  /** Room for the group's header (px). */
  headerHeight?: number;
}

export interface LayoutLeaf {
  id: string;
  parentId?: string;
  width: number;
  height: number;
}

export interface LayoutLink {
  id: string;
  source: string;
  target: string;
}

export interface LayoutInput {
  groups: LayoutGroup[];
  nodes: LayoutLeaf[];
  edges: LayoutLink[];
  /** Target width / height of the whole drawing (the viewport's ratio works well). */
  aspectRatio?: number;
  /** Flow direction inside a group: RIGHT (default) or DOWN. */
  direction?: 'RIGHT' | 'DOWN';
}

export interface LayoutBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

let engine: Promise<ELK> | null = null;

function elk(): Promise<ELK> {
  engine ??= Promise.all([import('elkjs/lib/elk-api.js'), import('elkjs/lib/elk-worker.min.js?url')]).then(
    ([api, worker]) => {
      const Elk = api.default;
      return new Elk({ workerFactory: () => new Worker(worker.default) });
    },
  );
  return engine;
}

const PAD = 16;

function leafGroupOptions(direction: 'RIGHT' | 'DOWN', header: number): LayoutOptions {
  return {
    'elk.algorithm': 'layered',
    'elk.direction': direction,
    'elk.spacing.nodeNode': '20',
    'elk.layered.spacing.nodeNodeBetweenLayers': '56',
    'elk.spacing.componentComponent': '24',
    'elk.separateConnectedComponents': 'true',
    'elk.aspectRatio': '1.4',
    'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
    'elk.padding': `[top=${header + PAD},left=${PAD},bottom=${PAD},right=${PAD}]`,
  };
}

function packOptions(aspect: number, header: number): LayoutOptions {
  return {
    'elk.algorithm': 'rectpacking',
    'elk.aspectRatio': String(aspect),
    'elk.spacing.nodeNode': '40',
    'elk.padding': `[top=${header + PAD},left=${PAD},bottom=${PAD},right=${PAD}]`,
  };
}

/** Orders sibling groups greedily so the most connected ones sit next to each other. */
function orderSiblings(ids: string[], weight: (a: string, b: string) => number): string[] {
  if (ids.length < 3) return ids;
  const left = new Set(ids);
  const total = (id: string) => ids.reduce((sum, other) => (other === id ? sum : sum + weight(id, other)), 0);
  let current = [...left].sort((a, b) => total(b) - total(a) || a.localeCompare(b))[0];
  const ordered: string[] = [];
  while (current) {
    ordered.push(current);
    left.delete(current);
    if (!left.size) break;
    const placed = ordered;
    current = [...left].sort((a, b) => {
      const wa = placed.reduce((s, p) => s + weight(a, p), 0);
      const wb = placed.reduce((s, p) => s + weight(b, p), 0);
      return wb - wa || total(b) - total(a) || a.localeCompare(b);
    })[0];
  }
  return ordered;
}

/** Lays out a compound graph; returns each box (groups and leaves) relative to its parent. */
export async function layoutGraph(input: LayoutInput): Promise<Map<string, LayoutBox>> {
  const direction = input.direction ?? 'RIGHT';
  const aspect = input.aspectRatio ?? 1.6;
  const groups = new Map(input.groups.map((g) => [g.id, g] as const));
  const parentOf = new Map<string, string | undefined>();
  for (const g of input.groups) parentOf.set(g.id, g.parentId);
  for (const n of input.nodes) parentOf.set(n.id, n.parentId);

  const children = new Map<string | undefined, string[]>();
  const add = (parent: string | undefined, id: string) => {
    const list = children.get(parent) ?? [];
    list.push(id);
    children.set(parent, list);
  };
  for (const g of input.groups) add(g.parentId, g.id);
  for (const n of input.nodes) add(n.parentId, n.id);

  // The ancestor of `id` directly under `container` (for group-to-group weights).
  const under = (id: string, container: string | undefined): string | undefined => {
    let cur: string | undefined = id;
    while (cur !== undefined && parentOf.get(cur) !== container) cur = parentOf.get(cur);
    return cur;
  };
  const weights = new Map<string, number>();
  const key = (a: string, b: string) => (a < b ? `${a}\u0000${b}` : `${b}\u0000${a}`);
  const internal = new Map<string | undefined, ElkExtendedEdge[]>();
  for (const e of input.edges) {
    if (!parentOf.has(e.source) || !parentOf.has(e.target) || e.source === e.target) continue;
    const ps = parentOf.get(e.source);
    if (ps === parentOf.get(e.target)) {
      const list = internal.get(ps) ?? [];
      list.push({ id: e.id, sources: [e.source], targets: [e.target] });
      internal.set(ps, list);
    }
    // Weight between the two branches at every level where they part.
    let container = ps;
    while (true) {
      const a = under(e.source, container);
      const b = under(e.target, container);
      if (a && b && a !== b) weights.set(key(a, b), (weights.get(key(a, b)) ?? 0) + 1);
      if (container === undefined) break;
      container = parentOf.get(container);
    }
  }
  const weight = (a: string, b: string) => weights.get(key(a, b)) ?? 0;

  const nodesById = new Map(input.nodes.map((n) => [n.id, n] as const));
  const build = (id: string): ElkNode => {
    const leaf = nodesById.get(id);
    if (leaf) return { id, width: leaf.width, height: leaf.height };
    const group = groups.get(id);
    const kids = children.get(id) ?? [];
    const leafOnly = kids.every((k) => nodesById.has(k));
    const header = group?.headerHeight ?? 36;
    return {
      id,
      layoutOptions: leafOnly ? leafGroupOptions(direction, header) : packOptions(aspect, header),
      children: (leafOnly ? kids : orderSiblings(kids, weight)).map(build),
      edges: internal.get(id) ?? [],
    };
  };
  const top = children.get(undefined) ?? [];
  const topLeafOnly = top.every((k) => nodesById.has(k));
  const root: ElkNode = {
    id: '__root__',
    layoutOptions: topLeafOnly ? { ...leafGroupOptions(direction, 0), 'elk.aspectRatio': String(aspect) } : packOptions(aspect, 0),
    children: (topLeafOnly ? top : orderSiblings(top, weight)).map(build),
    edges: internal.get(undefined) ?? [],
  };

  const laid = await (await elk()).layout(root);
  const boxes = new Map<string, LayoutBox>();
  const walk = (node: ElkNode) => {
    for (const child of node.children ?? []) {
      boxes.set(child.id, { x: child.x ?? 0, y: child.y ?? 0, width: child.width ?? 0, height: child.height ?? 0 });
      walk(child);
    }
  };
  walk(laid);
  return boxes;
}
