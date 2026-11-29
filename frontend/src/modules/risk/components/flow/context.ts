import { createContext, useContext } from 'react';
import type { ActivityFlow, FlowFactor, FlowMitigation, FlowNodeData } from '../../api';
import type { CatalogLinks } from '../../catalogLinks';

export interface Highlight {
  nodes: Set<string>;
  edges: Set<string>;
}

export interface FlowContextValue {
  flow: ActivityFlow;
  factors: Map<string, FlowFactor>;
  mitigations: Map<string, FlowMitigation>;
  highlight: Highlight | null;
  selected: string | null;
  canRequest: boolean;
  requesting: boolean;
  requestEvidence: (paths: string[]) => void;
  catalog: CatalogLinks;
}

export const FlowContext = createContext<FlowContextValue | null>(null);

export function useFlowContext(): FlowContextValue {
  const ctx = useContext(FlowContext);
  if (!ctx) throw new Error('useFlowContext must be used inside the flow map');
  return ctx;
}

/** Missing facts of a node that may be requested from the owner (no open request yet). */
export function requestablePaths(node: FlowNodeData, flow: ActivityFlow): string[] {
  const missing = new Set(flow.missing.filter((m) => !m.open_request_id).map((m) => m.path));
  return node.fact_paths.filter((p) => missing.has(p));
}

/** The node and its neighbours (for hover highlighting). */
export function neighbourhood(flow: ActivityFlow, nodeId: string): Highlight {
  const nodes = new Set([nodeId]);
  const edges = new Set<string>();
  for (const e of flow.edges) {
    if (e.source === nodeId || e.target === nodeId) {
      edges.add(e.id);
      nodes.add(e.source);
      nodes.add(e.target);
    }
  }
  return { nodes, edges };
}
