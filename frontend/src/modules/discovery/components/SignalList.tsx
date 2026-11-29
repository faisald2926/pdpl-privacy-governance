import { Cpu, Fingerprint, ShieldCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFormat } from '@/app/i18n/format';
import { Badge, BasisBadge, PdplBadge, Tooltip, cn } from '@/components/ui';
import { useReasonText, useTaxonomyNames } from '../lib/text';
import type { Signal } from '../types';

function StrengthBar({ value }: { value: number }) {
  const f = useFormat();
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-surface-3">
        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.max(4, value * 100)}%` }} />
      </span>
      <span className="num text-xs text-fg-muted">{f.percent(value)}</span>
    </span>
  );
}

function AiReading({ signal }: { signal: Signal }) {
  const { t, i18n } = useTranslation('discovery');
  const params = signal.reason.params ?? {};
  const meaning = String((i18n.language === 'en' ? params.meaning_en : params.meaning_ar) || params.meaning_en || '');
  const rationale = String(params.rationale ?? '');
  return (
    <div className="flex flex-col gap-1 rounded-md border border-dashed border-line-strong bg-surface-2 px-3 py-2 text-sm">
      {meaning && (
        <p className="text-fg">
          <span className="font-medium">{t('drawer.ai_meaning')}</span> {meaning}
        </p>
      )}
      {rationale && (
        <p className="text-fg-muted">
          <span className="font-medium">{t('drawer.ai_rationale')}</span>{' '}
          <span dir="ltr" lang="en">
            {rationale}
          </span>
        </p>
      )}
      {typeof params.pdpl === 'string' && params.pdpl !== signal.pdpl && (
        <p className="text-xs text-fg-subtle">{t('drawer.ai_stated', { pdpl: t(`labels:pdpl.${String(params.pdpl)}`) })}</p>
      )}
    </div>
  );
}

function SignalRow({ signal }: { signal: Signal }) {
  const { t } = useTranslation('discovery');
  const reasonText = useReasonText();
  const names = useTaxonomyNames();
  const isAi = signal.producer === 'llm';
  return (
    <li className="flex flex-col gap-1.5 border-b border-line py-2.5 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2">
        <Badge size="sm" tone={isAi ? 'ai' : 'primary'} variant="outline">
          {t(`producers.${signal.producer}`, { defaultValue: signal.producer })}
        </Badge>
        {isAi && signal.model && (
          <Tooltip content={t('drawer.ai_model_help')}>
            <span tabIndex={0}>
              <Badge size="sm" tone="ai" variant="provisional" icon={<Cpu aria-hidden />}>
                <span dir="ltr">{signal.model}</span>
              </Badge>
            </span>
          </Tooltip>
        )}
        <span className="text-sm font-medium text-fg">{names.typeName(signal.type_key)}</span>
        <PdplBadge value={signal.pdpl} size="sm" />
        {signal.hard && (
          <Tooltip content={t('drawer.hard_help')}>
            <span tabIndex={0}>
              <Badge size="sm" tone="success" icon={<ShieldCheck aria-hidden />}>
                {t('drawer.hard')}
              </Badge>
            </span>
          </Tooltip>
        )}
        <span className="ms-auto flex items-center gap-2">
          <BasisBadge value={signal.basis} size="sm" />
          <StrengthBar value={signal.strength} />
        </span>
      </div>
      <p className="text-sm text-fg-muted">{reasonText(signal.reason, signal.rule)}</p>
      {isAi && <AiReading signal={signal} />}
      {signal.contains.length > 0 && (
        <p className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
          <Fingerprint aria-hidden className="size-3.5" />
          {t('drawer.contains')}
          {signal.contains.map((c) => (
            <Badge key={c} size="sm" tone="neutral" variant="outline">
              {names.typeName(c)}
            </Badge>
          ))}
        </p>
      )}
    </li>
  );
}

/** Evidence grouped into what supports the decision and what competes with it. */
export function SignalList({ signals }: { signals: Signal[] }) {
  const { t } = useTranslation('discovery');
  const supporting = signals.filter((s) => s.supports);
  const competing = signals.filter((s) => !s.supports);
  if (!signals.length) return <p className="text-sm text-fg-muted">{t('drawer.no_signals')}</p>;
  return (
    <div className="flex flex-col gap-4">
      {[
        { key: 'supports', items: supporting },
        { key: 'competing', items: competing },
      ]
        .filter((g) => g.items.length > 0)
        .map((group) => (
          <section key={group.key}>
            <h4 className={cn('mb-1 text-xs font-semibold tracking-wide uppercase', group.key === 'supports' ? 'text-success-strong' : 'text-fg-muted')}>
              {t(`drawer.${group.key}`)}
            </h4>
            <ul>
              {group.items.map((s, i) => (
                <SignalRow key={`${s.source}-${s.type_key}-${i}`} signal={s} />
              ))}
            </ul>
          </section>
        ))}
    </div>
  );
}
