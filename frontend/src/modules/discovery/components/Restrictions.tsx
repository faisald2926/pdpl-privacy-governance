import { Ban, Clock, Eye, FileWarning, HeartPulse, Lock, MapPin, Megaphone, ShieldAlert, Baby } from 'lucide-react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Badge, Tooltip, type BadgeTone } from '@/components/ui';
import { useFindingText } from '../lib/text';
import type { Restriction } from '../types';

const ICONS: Record<string, ReactNode> = {
  special_category: <HeartPulse aria-hidden />,
  consent_unknown: <Megaphone aria-hidden />,
  marketing_without_consent: <Megaphone aria-hidden />,
  retention_exceeded: <Clock aria-hidden />,
  prohibited_storage: <Ban aria-hidden />,
  unknown_purpose: <FileWarning aria-hidden />,
  unstructured_personal_data: <Eye aria-hidden />,
  employee_monitoring: <MapPin aria-hidden />,
  minors_data: <Baby aria-hidden />,
  precise_location: <MapPin aria-hidden />,
};

const severityTone: Record<string, BadgeTone> = { high: 'danger', critical: 'danger', medium: 'warning', low: 'info' };

/** Usage restrictions as chips; the full sentence is in the tooltip (and in the list variant). */
export function RestrictionChips({ restrictions, max = 4 }: { restrictions: Restriction[]; max?: number }) {
  const { t } = useTranslation('discovery');
  const finding = useFindingText();
  if (!restrictions.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1.5">
      {restrictions.slice(0, max).map((r, i) => (
        <Tooltip key={`${r.kind}-${r.column ?? ''}-${i}`} content={finding('restrictions', r.kind, { ...(r.params ?? {}), column: r.column })}>
          <span tabIndex={0}>
            <Badge tone={severityTone[r.severity ?? ''] ?? 'warning'} icon={ICONS[r.kind] ?? <ShieldAlert aria-hidden />}>
              {t(`restriction_names.${r.kind}`, { defaultValue: r.kind })}
            </Badge>
          </span>
        </Tooltip>
      ))}
      {restrictions.length > max && (
        <Badge tone="neutral" variant="outline" icon={<Lock aria-hidden />}>
          +{restrictions.length - max}
        </Badge>
      )}
    </span>
  );
}

export function RestrictionList({ restrictions }: { restrictions: Restriction[] }) {
  const { t } = useTranslation('discovery');
  const finding = useFindingText();
  if (!restrictions.length) return <p className="text-sm text-fg-muted">{t('value.no_restrictions')}</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {restrictions.map((r, i) => (
        <li key={`${r.kind}-${r.column ?? ''}-${i}`} className="flex gap-2.5">
          <span className="mt-0.5 shrink-0 text-warning [&_svg]:size-4">{ICONS[r.kind] ?? <ShieldAlert aria-hidden />}</span>
          <span className="text-fg">
            <span className="font-medium">{t(`restriction_names.${r.kind}`, { defaultValue: r.kind })}: </span>
            {finding('restrictions', r.kind, { ...(r.params ?? {}), column: r.column })}
          </span>
        </li>
      ))}
    </ul>
  );
}
