import { useState, type FormEvent } from 'react';
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import { BadgeCheck, Eye, EyeOff, ListTree, Server } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { usePlatformInfo } from '@/app/api/hooks';
import { isApiError } from '@/app/apiClient';
import { useAuth } from '@/app/auth/AuthProvider';
import { safeNextPath } from '@/app/auth/guards';
import { translateApiKey } from '@/app/i18n';
import { FullPageStatus } from '@/app/layout/FullPageStatus';
import { LanguageToggle, ThemeToggle } from '@/app/layout/TopbarControls';
import { Logo } from '@/app/layout/Logo';
import { Banner, Button, FormField, Input } from '@/components/ui';

/**
 * The sign-in hero: the Athar mark at large size, on a faint grid of data points. The fine line draws
 * itself once along the trail, then the node and its arc of impact appear (reduced motion: static).
 * Same geometry as AtharMark (32-unit grid), scaled; the canvas stays LTR in both languages.
 */
function TraceHero({ className }: { className?: string }) {
  const s = 7; // grid unit in px
  const at = (v: number) => v * s;
  return (
    <svg viewBox="0 0 224 224" className={className} aria-hidden>
      <defs>
        <pattern id="athar-hero-grid" width={at(2)} height={at(2)} patternUnits="userSpaceOnUse">
          <circle cx={at(1)} cy={at(1)} r="1.1" fill="currentColor" opacity="0.22" />
        </pattern>
      </defs>
      <rect width="224" height="224" rx={at(8)} fill="url(#athar-hero-grid)" />
      <g fill="var(--c-brand-accent)" stroke="var(--c-brand-accent)" strokeLinecap="round">
        <path d={`M${at(8)} ${at(24)} ${at(18)} ${at(14)}`} strokeWidth="2.5" opacity="0.6" pathLength={1} strokeDasharray="1" className="animate-trace" />
        <circle cx={at(8)} cy={at(24)} r={at(1.7)} stroke="none" />
        <circle cx={at(12.25)} cy={at(19.75)} r={at(2.1)} stroke="none" className="origin-center animate-node-in [animation-delay:450ms] [transform-box:fill-box]" />
        <circle cx={at(18)} cy={at(14)} r={at(3.3)} stroke="none" className="origin-center animate-node-in [animation-delay:800ms] [transform-box:fill-box]" />
        <path
          d={`M${at(18)} ${at(7)}a${at(7)} ${at(7)} 0 0 1 ${at(7)} ${at(7)}`}
          fill="none"
          strokeWidth={at(2)}
          className="origin-center animate-node-in [animation-delay:1050ms] [transform-box:fill-box]"
        />
      </g>
    </svg>
  );
}

const PROMISES = [
  { key: 'local', icon: <Server aria-hidden /> },
  { key: 'explainable', icon: <ListTree aria-hidden /> },
  { key: 'approved', icon: <BadgeCheck aria-hidden className="text-brand-accent-fg" /> },
] as const;

function BrandPanel() {
  const { t } = useTranslation('auth');
  const info = usePlatformInfo();
  const env = info.data?.environment;

  return (
    <section className="relative flex flex-col overflow-hidden bg-brand px-6 py-6 text-brand-fg sm:px-10 lg:min-h-dvh lg:px-14 lg:py-12">
      <Logo inverse descriptor size="lg" />

      <div className="flex flex-1 flex-col justify-center pt-6 lg:py-12">
        <TraceHero className="hidden w-full max-w-[260px] text-brand-fg lg:block" />
        <h1 className="mt-0 max-w-xl text-2xl leading-snug font-semibold sm:text-3xl lg:mt-12">{t('common:brand.tagline')}</h1>
        <p className="mt-3 hidden max-w-xl text-md text-brand-muted lg:block">{t('statement_sub')}</p>

        {/* On small screens the promises move below the form so sign-in stays above the fold. */}
        <ul className="mt-8 hidden max-w-xl gap-5 lg:grid xl:grid-cols-3">
          {PROMISES.map((p) => (
            <li key={p.key} className="flex gap-3 border-t border-brand-line pt-4">
              <span className="mt-0.5 shrink-0 [&_svg]:size-[18px]">{p.icon}</span>
              <span className="flex flex-col gap-0.5">
                <span className="text-base font-semibold">{t(`promises.${p.key}.title`)}</span>
                <span className="text-sm text-brand-muted">{t(`promises.${p.key}.body`)}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      {env && env !== 'production' && <p className="mt-6 hidden text-xs text-brand-muted lg:block">{t('environment', { env })}</p>}
    </section>
  );
}

export default function LoginPage() {
  const { t } = useTranslation('auth');
  const { status, login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNextPath(params.get('next'));
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [touched, setTouched] = useState(false);

  const mutation = useMutation({
    mutationFn: () => login(username.trim(), password),
    meta: { silentError: true },
    onSuccess: () => navigate(next, { replace: true }),
  });

  if (status === 'loading') return <FullPageStatus kind="loading" />;
  if (status === 'authenticated') return <Navigate to={next} replace />;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!username.trim() || !password) return;
    mutation.mutate();
  };

  const error = mutation.error;
  const errorText = error
    ? isApiError(error)
      ? translateApiKey(error.messageKey, error.params)
      : t('errors:unknown')
    : null;

  return (
    <div className="grid min-h-dvh bg-surface lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <BrandPanel />

      <section className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex justify-end gap-2">
          <LanguageToggle />
          <ThemeToggle />
        </div>
        <div className="flex flex-1 items-center justify-center py-10">
          <form onSubmit={onSubmit} noValidate className="flex w-full max-w-sm flex-col gap-5" aria-describedby={errorText ? 'login-error' : undefined}>
            <div>
              <h2 className="text-2xl font-semibold text-fg">{t('title')}</h2>
              <p className="mt-1.5 text-base text-fg-muted">{t('subtitle')}</p>
            </div>

            {errorText && (
              <div id="login-error">
                <Banner tone="danger">{errorText}</Banner>
              </div>
            )}

            <FormField label={t('username')} required error={touched && !username.trim() ? t('username_required') : undefined}>
              <Input
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                dir="auto"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoFocus
              />
            </FormField>

            <FormField label={t('password')} required error={touched && !password ? t('password_required') : undefined}>
              <Input
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                trailing={
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? t('hide_password') : t('show_password')}
                    aria-pressed={showPassword}
                    className="grid size-7 place-items-center rounded-md text-fg-subtle hover:bg-surface-3 hover:text-fg"
                  >
                    {showPassword ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
                  </button>
                }
              />
            </FormField>

            <Button type="submit" size="lg" loading={mutation.isPending} className="w-full">
              {t('submit')}
            </Button>

            <p className="text-sm text-fg-muted">{t('help')}</p>

            <ul className="mt-2 flex flex-col gap-3 border-t border-line pt-5 lg:hidden">
              {PROMISES.map((p) => (
                <li key={p.key} className="flex gap-3 text-sm">
                  <span className="mt-0.5 shrink-0 text-primary [&_svg]:size-4">{p.icon}</span>
                  <span>
                    <span className="font-semibold text-fg">{t(`promises.${p.key}.title`)}</span>
                    <span className="text-fg-muted"> {t(`promises.${p.key}.body`)}</span>
                  </span>
                </li>
              ))}
            </ul>
          </form>
        </div>
      </section>
    </div>
  );
}
