import { Position, getBezierPath } from '@xyflow/react';

/*
 * Floating-edge geometry: an edge leaves and enters a card on the side facing the other card, so a
 * clustered map reads cleanly in any direction. Pure functions on rectangles, shared by the canvas edge
 * and the SVG export (the exported picture draws the same curves).
 */

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

function center(r: Rect) {
  return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
}

/** Where the line from `from`'s centre to `to`'s centre leaves `from`'s border. */
function intersection(from: Rect, to: Rect) {
  const w = from.width / 2;
  const h = from.height / 2;
  const a = center(from);
  const b = center(to);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  if (dx === 0 && dy === 0) return a;
  const scale = Math.min(w / Math.abs(dx || Number.EPSILON), h / Math.abs(dy || Number.EPSILON));
  return { x: a.x + dx * scale, y: a.y + dy * scale };
}

function side(rect: Rect, point: { x: number; y: number }): Position {
  const px = Math.round(point.x);
  const py = Math.round(point.y);
  if (px <= Math.round(rect.x) + 1) return Position.Left;
  if (px >= Math.round(rect.x + rect.width) - 1) return Position.Right;
  if (py <= Math.round(rect.y) + 1) return Position.Top;
  return Position.Bottom;
}

export interface FloatingPath {
  path: string;
  labelX: number;
  labelY: number;
}

/** A bezier between the facing borders of two cards (a loop for a self-reference). */
export function floatingPath(source: Rect, target: Rect): FloatingPath {
  if (source === target || (source.x === target.x && source.y === target.y)) {
    const x = source.x + source.width;
    const y = source.y + source.height / 2;
    const path = `M ${x} ${y - 10} C ${x + 44} ${y - 34}, ${x + 44} ${y + 34}, ${x} ${y + 10}`;
    return { path, labelX: x + 34, labelY: y };
  }
  const s = intersection(source, target);
  const t = intersection(target, source);
  const [path, labelX, labelY] = getBezierPath({
    sourceX: s.x,
    sourceY: s.y,
    sourcePosition: side(source, s),
    targetX: t.x,
    targetY: t.y,
    targetPosition: side(target, t),
    curvature: 0.2,
  });
  return { path, labelX, labelY };
}
