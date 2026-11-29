import { downloadBlob, sceneToSvg, svgToPng, tokenColor, type Scene, type SceneBox, type SceneEdge } from '@/components/graph/exportImage';
import type { MapEdge, MapNode } from '../../types';
import type { EmphasisResult } from './mapModel';
import { groupId, sourceGroupId, tableLabel } from './mapModel';
import type { MapLayout } from './useMapLayout';

export interface ExportText {
  title: string;
  subtitle: string;
  group: (sourceId: string, domain: string | null) => { title: string; subtitle: string };
  source: (sourceId: string) => { title: string; subtitle: string };
  lines: (n: MapNode) => string[];
  rows: (n: MapNode) => string;
  edge: (e: MapEdge) => string | undefined;
  legend: { sensitive: string; personal: string; nonPersonal: string; declared: string; inferred: string };
}

const PDPL_TOKEN = { sensitive: '--c-sev3-dot', personal: '--c-info', non_personal: '--c-sev0-dot' } as const;

/** The current map (layout, emphasis) as a picture scene. */
export function mapScene(nodes: MapNode[], edges: MapEdge[], layout: MapLayout, emph: EmphasisResult, text: ExportText): Scene {
  const multi = new Set(nodes.map((n) => n.source_id)).size > 1;
  const boxes: SceneBox[] = [];
  const seen = new Set<string>();
  for (const n of nodes) {
    if (multi && !seen.has(sourceGroupId(n.source_id))) {
      seen.add(sourceGroupId(n.source_id));
      const box = layout.absolute.get(sourceGroupId(n.source_id));
      if (box) boxes.push({ ...box, kind: 'group', ...text.source(n.source_id) });
    }
  }
  for (const n of nodes) {
    const gid = groupId(n.source_id, n.domain_key);
    if (seen.has(gid)) continue;
    seen.add(gid);
    const box = layout.absolute.get(gid);
    if (box) boxes.push({ ...box, kind: 'group', ...text.group(n.source_id, n.domain_key) });
  }
  for (const n of nodes) {
    const box = layout.absolute.get(n.id);
    if (!box) continue;
    const state = emph.nodes.get(n.id) ?? 'normal';
    boxes.push({
      ...box,
      kind: 'node',
      title: tableLabel(n),
      subtitle: text.rows(n),
      lines: text.lines(n),
      accent: tokenColor(PDPL_TOKEN[n.pdpl_max]),
      dim: state === 'dim',
      highlight: !['normal', 'dim'].includes(state),
    });
  }
  const sceneEdges: SceneEdge[] = [];
  for (const e of edges) {
    const a = layout.absolute.get(e.from_table_id);
    const b = layout.absolute.get(e.to_table_id);
    if (!a || !b) continue;
    const state = emph.edges.get(e.id)?.state ?? 'normal';
    sceneEdges.push({
      source: a,
      target: e.from_table_id === e.to_table_id ? a : b,
      dashed: !e.declared,
      dim: state === 'dim',
      color: state === 'highlight' ? tokenColor('--c-primary') : undefined,
      width: state === 'highlight' ? 2.4 : 1.4,
      label: text.edge(e),
    });
  }
  return {
    boxes,
    edges: sceneEdges,
    title: text.title,
    subtitle: text.subtitle,
    legend: [
      { label: text.legend.sensitive, color: tokenColor(PDPL_TOKEN.sensitive) },
      { label: text.legend.personal, color: tokenColor(PDPL_TOKEN.personal) },
      { label: text.legend.nonPersonal, color: tokenColor(PDPL_TOKEN.non_personal) },
      { label: text.legend.declared, color: tokenColor('--c-fg-subtle'), line: true },
      { label: text.legend.inferred, color: tokenColor('--c-fg-subtle'), line: true, dashed: true },
    ],
  };
}

export async function exportMap(scene: Scene, format: 'svg' | 'png', filename: string): Promise<void> {
  const { svg, width, height } = sceneToSvg(scene);
  if (format === 'svg') {
    downloadBlob(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }), `${filename}.svg`);
    return;
  }
  downloadBlob(await svgToPng(svg, width, height), `${filename}.png`);
}
