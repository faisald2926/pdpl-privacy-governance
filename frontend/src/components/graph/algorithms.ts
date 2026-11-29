/*
 * Small graph helpers for interactive canvases (pure, no library): adjacency and k-hop neighbourhoods,
 * used for focus mode (dim everything but a node's neighbours).
 */

export interface LinkLike {
  source: string;
  target: string;
}

export type Adjacency = Map<string, Set<string>>;

/** Undirected adjacency (self-loops ignored). */
export function adjacency(links: Iterable<LinkLike>): Adjacency {
  const out: Adjacency = new Map();
  const add = (a: string, b: string) => {
    const set = out.get(a) ?? new Set<string>();
    set.add(b);
    out.set(a, set);
  };
  for (const l of links) {
    if (l.source === l.target) continue;
    add(l.source, l.target);
    add(l.target, l.source);
  }
  return out;
}

/** Nodes within `depth` hops of `start`, with their distance (start = 0). */
export function withinHops(adj: Adjacency, start: string, depth: number): Map<string, number> {
  const seen = new Map<string, number>([[start, 0]]);
  let frontier = [start];
  for (let d = 1; d <= depth && frontier.length; d += 1) {
    const next: string[] = [];
    for (const id of frontier) {
      for (const n of adj.get(id) ?? []) {
        if (!seen.has(n)) {
          seen.set(n, d);
          next.push(n);
        }
      }
    }
    frontier = next;
  }
  return seen;
}
