import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Monitor, Moon, Sun } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { apiClient } from '@/app/apiClient';
import { platformKeys } from '@/app/api/hooks';
import type { Locale, Me, ThemePreference } from '@/app/api/types';
import { useAuth } from '@/app/auth/AuthProvider';
import { useTheme } from '@/app/theme/ThemeProvider';
import {
  Avatar,
  Badge,
  Button,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  FormField,
  Input,
  KeyValueList,
  PageHeader,
  SegmentedControl,
  toast,
} from '@/components/ui';

const MIN_PASSWORD = 8;

function ProfileCard({ user }: { user: Me }) {
  const { t } = useTranslation('account');
  const qc = useQueryClient();
  const [displayName, setDisplayName] = useState(user.display_name);
  const save = useMutation({
    mutationFn: () => apiClient.patch<Me>('/auth/me', { display_name: displayName.trim() }),
    onSuccess: (me) => {
      qc.setQueryData(platformKeys.me, me);
      toast.success(t('profile.saved'));
    },
  });
  const dirty = displayName.trim() !== user.display_name && displayName.trim().length > 0;

  return (
    <Card as="section">
      <CardHeader title={t('profile.title')} description={t('profile.description')} />
      <CardBody className="flex flex-col gap-5">
        <div className="flex items-center gap-4">
          <Avatar name={user.display_name || user.username} size="lg" />
          <div className="min-w-0">
            <p dir="auto" className="truncate text-lg font-semibold text-fg">
              {user.display_name}
            </p>
            <p dir="ltr" className="truncate text-sm text-fg-muted">
              @{user.username}
            </p>
          </div>
        </div>
        <FormField label={t('profile.display_name')} required>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} maxLength={120} />
        </FormField>
        <KeyValueList
          items={[
            { key: 'username', label: t('profile.username'), value: <span dir="ltr">{user.username}</span> },
            { key: 'email', label: t('profile.email'), value: user.email ? <span dir="ltr">{user.email}</span> : t('profile.no_email') },
            {
              key: 'roles',
              label: t('profile.roles'),
              value: (
                <span className="flex flex-wrap gap-1.5">
                  {user.roles.map((r) => (
                    <Badge key={r} tone="primary">
                      {t(`common:roles.${r}`, { defaultValue: r })}
                    </Badge>
                  ))}
                </span>
              ),
            },
          ]}
        />
      </CardBody>
      <CardFooter className="justify-end">
        <Button onClick={() => save.mutate()} disabled={!dirty} loading={save.isPending}>
          {t('profile.save')}
        </Button>
      </CardFooter>
    </Card>
  );
}

function PreferencesCard() {
  const { t, i18n } = useTranslation('account');
  const { setLocale, setThemePreference } = useAuth();
  const { preference } = useTheme();
  const locale: Locale = i18n.language === 'en' ? 'en' : 'ar';
  return (
    <Card as="section">
      <CardHeader title={t('preferences.title')} description={t('preferences.description')} />
      <CardBody className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium text-fg">{t('preferences.language')}</p>
          <SegmentedControl<Locale>
            label={t('preferences.language')}
            value={locale}
            onChange={setLocale}
            options={[
              { value: 'ar', label: 'العربية', lang: 'ar' },
              { value: 'en', label: 'English', lang: 'en' },
            ]}
          />
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium text-fg">{t('preferences.theme')}</p>
          <SegmentedControl<ThemePreference>
            label={t('preferences.theme')}
            value={preference}
            onChange={setThemePreference}
            options={[
              { value: 'light', label: t('common:topbar.theme_light'), icon: <Sun aria-hidden /> },
              { value: 'dark', label: t('common:topbar.theme_dark'), icon: <Moon aria-hidden /> },
              { value: 'system', label: t('common:topbar.theme_system'), icon: <Monitor aria-hidden /> },
            ]}
          />
        </div>
        <p className="text-xs text-fg-muted">{t('preferences.note')}</p>
      </CardBody>
    </Card>
  );
}

function PasswordCard() {
  const { t } = useTranslation('account');
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [submitted, setSubmitted] = useState(false);

  const change = useMutation({
    mutationFn: () => apiClient.post<undefined>('/auth/change-password', { current_password: current, new_password: next }),
    onSuccess: () => {
      toast.success(t('password.changed'));
      setCurrent('');
      setNext('');
      setConfirm('');
      setSubmitted(false);
    },
  });

  const errors = {
    current: !current ? t('password.required') : undefined,
    next: !next ? t('password.required') : next.length < MIN_PASSWORD ? t('password.too_short', { min: MIN_PASSWORD }) : next === current ? t('password.same') : undefined,
    confirm: confirm !== next ? t('password.mismatch') : undefined,
  };
  const valid = !errors.current && !errors.next && !errors.confirm;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (valid) change.mutate();
  };

  return (
    <Card as="section">
      <form onSubmit={onSubmit} noValidate>
        <CardHeader title={t('password.title')} description={t('password.description')} />
        <CardBody className="flex flex-col gap-4">
          <FormField label={t('password.current')} required error={submitted ? errors.current : undefined}>
            <Input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          </FormField>
          <FormField label={t('password.new')} required help={t('password.help', { min: MIN_PASSWORD })} error={submitted ? errors.next : undefined}>
            <Input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          </FormField>
          <FormField label={t('password.confirm')} required error={submitted ? errors.confirm : undefined}>
            <Input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </FormField>
        </CardBody>
        <CardFooter className="justify-end">
          <Button type="submit" loading={change.isPending}>
            {t('password.submit')}
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
}

export default function AccountPage() {
  const { t } = useTranslation('account');
  const { user } = useAuth();
  if (!user) return null;
  return (
    <div>
      <PageHeader title={t('title')} description={t('description')} />
      <div className="grid gap-6 lg:grid-cols-2">
        <ProfileCard user={user} />
        <div className="flex flex-col gap-6">
          <PreferencesCard />
          <PasswordCard />
        </div>
      </div>
    </div>
  );
}
