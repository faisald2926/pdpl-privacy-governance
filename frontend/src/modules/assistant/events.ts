/** Window event that asks the top-bar launcher to open the assistant (optionally with a draft). */
export const OPEN_EVENT = 'mizan:assistant:open';

export interface OpenDetail {
  draft?: string;
}
