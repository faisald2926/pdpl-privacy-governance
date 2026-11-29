import { useEffect, useMemo, useState } from 'react';
import { layoutGraph, type LayoutBox } from '@/components/graph/layout';
import type { MapEdge, MapNode } from '../../types';
import { groupId, layoutInput, layoutKey, sourceGroupId } from './mapModel';

export interface MapLayout {
  key: string;
  boxes: Map<string, LayoutBox>;
  /** Absolute positions (for export and fitting). */
  absolute: Map<string, LayoutBox>;
}

function absolutes(nodes: MapNode[], boxes: Map<string, LayoutBox>): Map<string, LayoutBox> {
  const multi = new Set(nodes.map((n) => n.source_id)).size > 1;
  const out = new Map<string, LayoutBox>();
  const shift = (id: string, parent?: LayoutBox) => {
    const box = boxes.get(id);
    if (!box) return undefined;
    const abs = parent ? { ...box, x: box.x + parent.x, y: box.y + parent.y } : box;
    out.set(id, abs);
    return abs;
  };
  for (const n of nodes) {
    const src = multi ? (out.get(sourceGroupId(n.source_id)) ?? shift(sourceGroupId(n.source_id))) : undefined;
    const gid = groupId(n.source_id, n.domain_key);
    const group = out.get(gid) ?? shift(gid, src);
    shift(n.id, group);
  }
  return out;
}

/** Lays out the visible tables (in a worker) whenever the visible set changes. */
export function useMapLayout(nodes: MapNode[], edges: MapEdge[], aspectRatio = 1.7) {
  const key = useMemo(() => layoutKey(nodes, edges), [nodes, edges]);
  const input = useMemo(() => layoutInput(nodes, edges, aspectRatio), [nodes, edges, aspectRatio]);
  const [layout, setLayout] = useState<MapLayout | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    setFailed(false);
    if (!nodes.length) {
      setLayout({ key, boxes: new Map(), absolute: new Map() });
      return;
    }
    layoutGraph(input)
      .then((boxes) => {
        if (!cancelled) setLayout({ key, boxes, absolute: absolutes(nodes, boxes) });
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [key, input, nodes]);
  const ready = layout?.key === key;
  return { layout: ready ? layout : null, stale: layout, pending: !ready && !failed, failed };
}
