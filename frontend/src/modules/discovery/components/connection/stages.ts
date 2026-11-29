/** The stages of "How Athar reads this database", in data-flow order. */
export const STAGES = ['source', 'connector', 'read', 'classify', 'catalog', 'risk'] as const;
export type StageKey = (typeof STAGES)[number];

export function isStage(value: string | null): value is StageKey {
  return !!value && (STAGES as readonly string[]).includes(value);
}
