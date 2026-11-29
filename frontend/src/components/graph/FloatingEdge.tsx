import { memo } from 'react';
import { BaseEdge, EdgeLabelRenderer, useInternalNode, type Edge, type EdgeProps, type InternalNode } from '@xyflow/react';
import { cn } from '@/components/ui';
import { floatingPath, type Rect } from './floating';

export type GraphEdgeState = 'normal' | 'highlight' | 'dim';
export type GraphEdgeTone = 'default' | 'primary' | 'danger' | 'warning' | 'info';

export type GraphEdgeData = {
  /** Solid for a confirmed link, dashed for an inferred one. */
  variant?: 'solid' | 'dashed';
  state?: GraphEdgeState;
  tone?: GraphEdgeTone;
  /** Short text at the middle of the edge (shown when zoomed in, or always when highlighted). */
  label?: string;
  [key: string]: unknown;
};

export type FloatingEdgeType = Edge<GraphEdgeData, 'floating'>;

function rect(node: InternalNode): Rect {
  return {
    x: node.internals.positionAbsolute.x,
    y: node.internals.positionAbsolute.y,
    width: node.measured.width ?? node.width ?? 0,
    height: node.measured.height ?? node.height ?? 0,
  };
}

/** An edge that attaches to the facing sides of two cards; styled through `data` (no inline colours). */
export const FloatingEdge = memo(function FloatingEdge({ id, source, target, data, selected }: EdgeProps<FloatingEdgeType>) {
  const from = useInternalNode(source);
  const to = useInternalNode(target);
  if (!from || !to) return null;
  const { path, labelX, labelY } = floatingPath(rect(from), source === target ? rect(from) : rect(to));
  const state = data?.state ?? 'normal';
  const tone = data?.tone ?? 'default';
  const marker = state === 'highlight' ? 'url(#graph-arrow-strong)' : state === 'dim' ? 'url(#graph-arrow-dim)' : 'url(#graph-arrow)';
  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={marker}
        interactionWidth={14}
        className={cn(
          'graph-edge',
          data?.variant === 'dashed' && 'graph-edge--dashed',
          `graph-edge--${state}`,
          `graph-edge--tone-${tone}`,
          selected && 'graph-edge--selected',
        )}
      />
      {data?.label && state !== 'dim' && (
        <EdgeLabelRenderer>
          <div
            className={cn('graph-edge-label nodrag nopan', state === 'highlight' ? 'graph-edge-label--strong' : 'graph-edge-label--lod')}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          >
            {data.label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
});

/** Arrow markers referenced by FloatingEdge (render once inside the canvas). */
export function GraphMarkers() {
  return (
    <svg aria-hidden className="graph-markers" width="0" height="0">
      <defs>
        {[
          ['graph-arrow', 'graph-marker'],
          ['graph-arrow-strong', 'graph-marker graph-marker--strong'],
          ['graph-arrow-dim', 'graph-marker graph-marker--dim'],
        ].map(([markerId, cls]) => (
          <marker key={markerId} id={markerId} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1 L 9 5 L 0 9 z" className={cls} />
          </marker>
        ))}
      </defs>
    </svg>
  );
}
