import { Link, useNavigate } from 'react-router-dom';
import { ChevronDown, LogOut, Monitor, Moon, Sun, UserRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  Avatar,
  DropdownItem,
  DropdownLabel,
  DropdownMenu,
  DropdownRadioGroup,
  DropdownSeparator,
  IconButton,
  Skeleton,
  Tooltip,
  cn,
} from '@/components/ui';
import { useAiStatus, useAiTasks } from '../api/hooks';
import type { ThemePreference } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { PERMISSIONS } from '../auth/permissions';
import { useFormat } from '../i18n/format';
import { useTheme } from '../theme/ThemeProvider';

/**
 * The platform's AI status: whether the local AI provider is connected and, on hover, which model
 * each AI task uses. Rules-only mode is a normal, safe state, not an error.
 */
export function AiStatusChip() {
  const { t } = useTranslation();
  const { can, user } = useAuth();
  const f = useFormat();
  const ai = useAiStatus(!!user);
  const tasks = useAiTasks(!!user);

  if (ai.isPending) return <Skeleton className="h-7 w-28 rounded-full" />;

  const connected = !!ai.data?.connected;
  const active = Object.entries(ai.data?.active ?? {});
  const installed = new Set((ai.data?.models_available ?? []).map((m) => m.name));
  const models = new Set(active.map(([, m]) => m));
  const missing = active.filter(([, m]) => !installed.has(m)).length;
  const taskName = (key: string) => {
    const task = tasks.data?.find((x) => x.key === key);
    return task ? f.l10n(task.name) : key;
  };
  const label = connected ? t('ai.connected_models', { count: models.size, formatted: f.number(models.size) }) : t('ai.not_connected');
  const short = connected ? t('ai.connected_short') : t('ai.rules_only');

  const tooltip = (
    <span className="flex max-w-80 flex-col gap-1.5">
      <span className="font-semibold">{connected ? t('ai.provider_connected') : t('ai.not_connected')}</span>
      {connected ? (
        <>
          <span className="text-2xs opacity-80">{t('ai.models_by_task')}</span>
          <span className="flex flex-col gap-1">
            {active.map(([task, model]) => (
              <span key={task} className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate">{taskName(task)}</span>
                <span dir="ltr" className="shrink-0 font-mono text-2xs opacity-80">
                  {model}
                  {!installed.has(model) && ` · ${t('ai.not_installed')}`}
                </span>
              </span>
            ))}
          </span>
          {missing > 0 && <span className="text-2xs">{t('ai.missing_help')}</span>}
          <span className="text-2xs opacity-80">{t('ai.connected_help')}</span>
        </>
      ) : (
        <span>{t('ai.rules_only_help')}</span>
      )}
    </span>
  );

  const chip = cn(
    'inline-flex h-7 max-w-56 xl:max-w-80 items-center gap-2 rounded-full border px-2.5 text-xs font-medium transition-colors',
    connected ? 'border-success-line bg-success-soft text-success-strong' : 'border-line-strong bg-surface-2 text-fg-muted',
  );
  const content = (
    <>
      <span aria-hidden className={cn('size-2 shrink-0 rounded-full', connected ? (missing ? 'bg-warning' : 'bg-success') : 'bg-fg-subtle')} />
      {/* The full label (with the model count) where there is room; the hover lists every task. */}
      <span className="truncate max-xl:hidden">{label}</span>
      <span className="truncate xl:hidden">{short}</span>
    </>
  );

  if (can(PERMISSIONS.settingsManage)) {
    return (
      <Tooltip content={tooltip}>
        <Link to="/admin/settings" className={cn(chip, 'hover:brightness-95')} aria-label={label}>
          {content}
        </Link>
      </Tooltip>
    );
  }
  return (
    <Tooltip content={tooltip}>
      <span tabIndex={0} className={chip} aria-label={label}>
        {content}
      </span>
    </Tooltip>
  );
}

/** One button that switches to the other language; its label is written in that language. */
export function LanguageToggle({ className }: { className?: string }) {
  const { t, i18n } = useTranslation();
  const { setLocale } = useAuth();
  const isArabic = i18n.language !== 'en';
  const target = isArabic ? 'en' : 'ar';
  return (
    <Tooltip content={t('topbar.switch_language')}>
      <button
        type="button"
        onClick={() => setLocale(target)}
        lang={target}
        aria-label={t('topbar.switch_language')}
        className={cn(
          'grid h-9 min-w-9 place-items-center rounded-md border border-line px-2 text-sm font-semibold text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg',
          className,
        )}
      >
        {isArabic ? 'EN' : 'ع'}
      </button>
    </Tooltip>
  );
}

export function ThemeToggle() {
  const { t } = useTranslation();
  const { preference, resolved } = useTheme();
  const { setThemePreference } = useAuth();
  const icon = preference === 'system' ? <Monitor aria-hidden /> : resolved === 'dark' ? <Moon aria-hidden /> : <Sun aria-hidden />;
  return (
    <DropdownMenu
      label={t('topbar.theme')}
      trigger={<IconButton label={t('topbar.theme')} icon={icon} />}
    >
      <DropdownRadioGroup<ThemePreference>
        value={preference}
        onValueChange={setThemePreference}
        options={[
          { value: 'light', label: t('topbar.theme_light'), icon: <Sun aria-hidden /> },
          { value: 'dark', label: t('topbar.theme_dark'), icon: <Moon aria-hidden /> },
          { value: 'system', label: t('topbar.theme_system'), icon: <Monitor aria-hidden /> },
        ]}
      />
    </DropdownMenu>
  );
}

export function UserMenu() {
  const { t } = useTranslation();
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const f = useFormat();
  if (!user) return null;
  const roles = f.list(user.roles.map((r) => t(`roles.${r}`, { defaultValue: r })));
  return (
    <DropdownMenu
      trigger={
        <button
          type="button"
          aria-label={t('topbar.user_menu')}
          className="flex h-9 items-center gap-2 rounded-md ps-1 pe-2 transition-colors hover:bg-surface-3"
        >
          <Avatar name={user.display_name || user.username} size="sm" />
          <span dir="auto" className="max-w-44 truncate text-base font-medium text-fg max-lg:hidden">
            {user.display_name || user.username}
          </span>
          <ChevronDown aria-hidden className="size-4 text-fg-subtle max-lg:hidden" />
        </button>
      }
    >
      <div className="flex items-center gap-3 px-2.5 py-2">
        <Avatar name={user.display_name || user.username} />
        <div className="min-w-0">
          <p dir="auto" className="truncate font-medium text-fg">
            {user.display_name}
          </p>
          <p className="truncate text-xs text-fg-muted" dir="ltr">
            @{user.username}
          </p>
          <p className="truncate text-xs text-fg-subtle">{roles}</p>
        </div>
      </div>
      <DropdownSeparator />
      <DropdownLabel>{t('topbar.account')}</DropdownLabel>
      <DropdownItem icon={<UserRound aria-hidden />} onSelect={() => navigate('/account')}>
        {t('topbar.account_settings')}
      </DropdownItem>
      <DropdownSeparator />
      <DropdownItem
        icon={<LogOut aria-hidden className="flip-rtl" />}
        onSelect={() => {
          void logout().then(() => navigate('/login', { replace: true }));
        }}
      >
        {t('topbar.sign_out')}
      </DropdownItem>
    </DropdownMenu>
  );
}
