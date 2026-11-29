import { useTranslation } from 'react-i18next';
import { chartColors } from '@/components/ui';
import type { EvalApproach } from '../types';

/** Series colour per approach: fixed by the approach's position (rules first), never cycled. */
export function approachColor(index: number): string {
  return chartColors.series[index % chartColors.series.length] ?? chartColors.series[0];
}

/** Human name of an approach ("Rules only", "Rules + qwen3:8b"). */
export function useApproachName() {
  const { t } = useTranslation('discovery');
  return (a: Pick<EvalApproach, 'model'>) => (a.model ? t('evaluation.approach_model', { model: a.model }) : t('evaluation.approach_rules'));
}
