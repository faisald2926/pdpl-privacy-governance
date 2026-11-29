import { getNodesBounds, getViewportForBounds, type Node } from '@xyflow/react';

/*
 * Export the whole map (not just the visible part) as PNG or SVG. The viewport element is
 * rendered at a transform that fits every node, with the theme's surface colour behind it.
 * html-to-image is loaded only when someone exports. The PNG embeds the page fonts; the SVG
 * leaves them out (it stays small, and viewers fall back to a local Arabic font).
 */

const PADDING = 32;

function download(dataUrl: string, filename: string) {
  const a = document.createElement('a');
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export async function exportFlowImage(kind: 'png' | 'svg', container: HTMLElement, nodes: Node[], filename: string): Promise<void> {
  const viewport = container.querySelector<HTMLElement>('.react-flow__viewport');
  if (!viewport || nodes.length === 0) return;
  const bounds = getNodesBounds(nodes);
  const width = Math.ceil(bounds.width + PADDING * 2);
  const height = Math.ceil(bounds.height + PADDING * 2);
  const fit = getViewportForBounds(bounds, width, height, 1, 1, 0);
  const background = getComputedStyle(document.documentElement).getPropertyValue('--c-surface').trim() || '#ffffff';
  const { toPng, toSvg } = await import('html-to-image');
  const options = {
    backgroundColor: background,
    width,
    height,
    style: {
      width: `${width}px`,
      height: `${height}px`,
      transform: `translate(${fit.x}px, ${fit.y}px) scale(${fit.zoom})`,
    },
    // Interactive helpers never belong in a printed map.
    filter: (el: HTMLElement) => el.dataset?.exportIgnore !== 'true',
  };
  const url = kind === 'png' ? await toPng(viewport, { ...options, pixelRatio: 2 }) : await toSvg(viewport, { ...options, skipFonts: true });
  download(url, `${filename}.${kind}`);
}
