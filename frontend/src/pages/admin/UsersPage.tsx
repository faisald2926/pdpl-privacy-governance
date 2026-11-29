import { useEffect, useState, type FormEvent } from 'react';
import { Ellipsis, KeyRound, Pencil, Plus, Search, UserCheck, UserX } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { User } from '@/app/api/types';
import { useAuth } from '@/app/auth/AuthProvider';
import { useFormat } from '@/app/i18n/format';
import {
  Avatar,
  Badge,
  Button,
  Checkbox,
  ConfirmDialog,
  DataTable,
  Dialog,
  Drawer,
  DropdownItem,
  DropdownMenu,
  DropdownSeparator,
  EmptyState,
  FormField,
  IconButton,
  Input,
  PageHeader,
  SecretOnce,
  Switch,
  toast,
  type Column,
} from '@/components/ui';
import { useCreateUser, useResetPassword, useRoles, useUpdateUser, useUsers } from './api';

function useDebounced<T>(value: T, delay = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setV(value), delay);
    return () => window.clearTimeout(id);
  }, [value, delay]);
  return v;
}

interface EditorState {
  mode: 'create' | 'edit';
  user?: User;
}

function UserEditor({ state, onClose }: { state: EditorState | null; onClose: () => void }) {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const roles = useRoles(!!state);
  const create = useCreateUser();
  const update = useUpdateUser();
  const editing = state?.mode === 'edit' ? state.user : undefined;

  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [selectedRoles, setSelectedRoles] = useState<string[]>([]);
  const [active, setActive] = useState(true);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (!state) return;
    setUsername(editing?.username ?? '');
    setDisplayName(editing?.display_name ?? '');
    setEmail(editing?.email ?? '');
    setPassword('');
    setSelectedRoles(editing?.roles ?? []);
    setActive(editing?.is_active ?? true);
    setSubmitted(false);
  }, [state, editing]);

  const errors = {
    username: !editing && !/^[a-zA-Z0-9._-]{3,64}$/.test(username) ? t('users.form.username_invalid') : undefined,
    displayName: !displayName.trim() ? t('users.form.required') : undefined,
    email: email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? t('users.form.email_invalid') : undefined,
    password: !editing && password.length < 8 ? t('users.form.password_short', { min: 8 }) : undefined,
    roles: selectedRoles.length === 0 ? t('users.form.roles_required') : undefined,
  };
  const valid = Object.values(errors).every((e) => !e);
  const pending = create.isPending || update.isPending;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (!valid) return;
    if (editing) {
      update.mutate(
        { id: editing.id, body: { display_name: displayName.trim(), email: email.trim() || null, roles: selectedRoles, is_active: active } },
        {
          onSuccess: () => {
            toast.success(t('users.updated'));
            onClose();
          },
        },
      );
    } else {
      create.mutate(
        { username: username.trim(), display_name: displayName.trim(), email: email.trim() || null, roles: selectedRoles, password },
        {
          onSuccess: () => {
            toast.success(t('users.created'));
            onClose();
          },
        },
      );
    }
  };

  const toggleRole = (key: string, on: boolean) =>
    setSelectedRoles((prev) => (on ? [...new Set([...prev, key])] : prev.filter((r) => r !== key)));

  return (
    <Drawer
      open={!!state}
      onOpenChange={(o) => !o && onClose()}
      title={editing ? t('users.edit_title') : t('users.create_title')}
      description={editing ? t('users.edit_description', { username: editing.username }) : t('users.create_description')}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={pending}>
            {t('common:actions.cancel')}
          </Button>
          <Button type="submit" form="user-form" loading={pending}>
            {editing ? t('common:actions.save') : t('users.create')}
          </Button>
        </>
      }
    >
      <form id="user-form" onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <FormField label={t('users.form.username')} required error={submitted ? errors.username : undefined} help={editing ? t('users.form.username_locked') : t('users.form.username_help')}>
          <Input dir="ltr" value={username} onChange={(e) => setUsername(e.target.value)} readOnly={!!editing} autoComplete="off" spellCheck={false} />
        </FormField>
        <FormField label={t('users.form.display_name')} required error={submitted ? errors.displayName : undefined}>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </FormField>
        <FormField label={t('users.form.email')} optional error={submitted ? errors.email : undefined}>
          <Input dir="ltr" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" />
        </FormField>
        {!editing && (
          <FormField label={t('users.form.password')} required help={t('users.form.password_help')} error={submitted ? errors.password : undefined}>
            <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          </FormField>
        )}
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-2 text-sm font-medium text-fg">
            {t('users.form.roles')}
            <span aria-hidden className="ms-0.5 text-danger">
              *
            </span>
          </legend>
          {(roles.data ?? []).map((role) => (
            <Checkbox
              key={role.key}
              checked={selectedRoles.includes(role.key)}
              onCheckedChange={(v) => toggleRole(role.key, v === true)}
              label={f.l10n(role.name) || role.key}
              description={f.l10n(role.description)}
            />
          ))}
          {submitted && errors.roles && <p className="text-xs font-medium text-danger-strong">{errors.roles}</p>}
        </fieldset>
        {editing && (
          <FormField label={t('users.form.active')} help={t('users.form.active_help')} inline>
            <Switch checked={active} onCheckedChange={setActive} />
          </FormField>
        )}
      </form>
    </Drawer>
  );
}

export default function UsersPage() {
  const { t } = useTranslation('admin');
  const f = useFormat();
  const { user: me } = useAuth();
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [resetTarget, setResetTarget] = useState<User | null>(null);
  const [tempPassword, setTempPassword] = useState<string | null>(null);
  const [bulk, setBulk] = useState<{ ids: string[]; active: boolean } | null>(null);
  const debounced = useDebounced(q);
  const users = useUsers({ q: debounced || undefined, page, page_size: pageSize });
  const update = useUpdateUser();
  const reset = useResetPassword();

  useEffect(() => setPage(1), [debounced]);

  const roleLabel = (r: string) => t(`common:roles.${r}`, { defaultValue: r });

  const columns: Column<User>[] = [
    {
      id: 'user',
      header: t('users.col.user'),
      sortable: true,
      sortValue: (u) => u.display_name,
      cell: (u) => (
        <span className="flex items-center gap-3">
          <Avatar name={u.display_name || u.username} size="sm" />
          <span className="flex min-w-0 flex-col">
            <span className="truncate font-medium text-fg">{u.display_name}</span>
            <span dir="ltr" className="truncate text-xs text-fg-muted">
              @{u.username}
            </span>
          </span>
        </span>
      ),
    },
    {
      id: 'email',
      header: t('users.col.email'),
      hideBelow: 'md',
      sortable: true,
      sortValue: (u) => u.email,
      cell: (u) => (u.email ? <span dir="ltr">{u.email}</span> : <span className="text-fg-subtle">—</span>),
    },
    {
      id: 'roles',
      header: t('users.col.roles'),
      cell: (u) => (
        <span className="flex flex-wrap gap-1">
          {u.roles.map((r) => (
            <Badge key={r} tone="primary" size="sm">
              {roleLabel(r)}
            </Badge>
          ))}
        </span>
      ),
    },
    {
      id: 'status',
      header: t('users.col.status'),
      sortable: true,
      sortValue: (u) => u.is_active,
      cell: (u) => (
        <Badge tone={u.is_active ? 'success' : 'neutral'} dot>
          {u.is_active ? t('users.active') : t('users.inactive')}
        </Badge>
      ),
    },
    {
      id: 'last_login',
      header: t('users.col.last_login'),
      hideBelow: 'lg',
      sortable: true,
      sortValue: (u) => u.last_login_at,
      cell: (u) => <span className="num text-fg-muted">{u.last_login_at ? f.relative(u.last_login_at) : t('users.never')}</span>,
    },
    {
      id: 'actions',
      header: <span className="sr-only">{t('common:actions.actions')}</span>,
      align: 'end',
      width: '3.5rem',
      cell: (u) => (
        <DropdownMenu trigger={<IconButton size="sm" label={t('users.actions_for', { name: u.display_name })} icon={<Ellipsis />} tooltip={false} />}>
          <DropdownItem icon={<Pencil aria-hidden />} onSelect={() => setEditor({ mode: 'edit', user: u })}>
            {t('users.edit')}
          </DropdownItem>
          <DropdownItem icon={<KeyRound aria-hidden />} onSelect={() => setResetTarget(u)}>
            {t('users.reset_password')}
          </DropdownItem>
          <DropdownSeparator />
          {u.is_active ? (
            <DropdownItem tone="danger" icon={<UserX aria-hidden />} disabled={u.id === me?.id} onSelect={() => setBulk({ ids: [u.id], active: false })}>
              {t('users.deactivate')}
            </DropdownItem>
          ) : (
            <DropdownItem icon={<UserCheck aria-hidden />} onSelect={() => setBulk({ ids: [u.id], active: true })}>
              {t('users.activate')}
            </DropdownItem>
          )}
        </DropdownMenu>
      ),
    },
  ];

  const runBulk = async () => {
    if (!bulk) return;
    for (const id of bulk.ids) {
      await update.mutateAsync({ id, body: { is_active: bulk.active } });
    }
    toast.success(bulk.active ? t('users.activated', { count: bulk.ids.length }) : t('users.deactivated', { count: bulk.ids.length }));
    setSelected(new Set());
  };

  return (
    <div>
      <PageHeader
        title={t('users.title')}
        description={t('users.description')}
        actions={
          <Button icon={<Plus aria-hidden className="size-4" />} onClick={() => setEditor({ mode: 'create' })}>
            {t('users.create')}
          </Button>
        }
      />

      <div className="mb-4 max-w-sm">
        <Input
          type="search"
          leading={<Search aria-hidden />}
          placeholder={t('users.search')}
          aria-label={t('users.search')}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </div>

      <DataTable
        caption={t('users.title')}
        columns={columns}
        rows={users.data?.items}
        getRowId={(u) => u.id}
        loading={users.isPending}
        selectable
        selectedIds={selected}
        onSelectionChange={setSelected}
        isRowSelectable={(u) => u.id !== me?.id}
        bulkActions={(ids) => (
          <>
            <Button size="sm" variant="secondary" icon={<UserCheck aria-hidden className="size-4" />} onClick={() => setBulk({ ids, active: true })}>
              {t('users.activate')}
            </Button>
            <Button size="sm" variant="secondary" icon={<UserX aria-hidden className="size-4" />} onClick={() => setBulk({ ids, active: false })}>
              {t('users.deactivate')}
            </Button>
          </>
        )}
        empty={
          <EmptyState
            compact
            icon={<Search />}
            title={debounced ? t('users.no_match') : t('users.empty')}
            description={debounced ? t('users.no_match_hint') : t('users.empty_hint')}
          />
        }
        pagination={
          users.data
            ? {
                page,
                pageSize,
                total: users.data.total,
                onPageChange: setPage,
                onPageSizeChange: (n) => {
                  setPageSize(n);
                  setPage(1);
                },
              }
            : undefined
        }
        maxHeight="min(70vh, 760px)"
      />

      <UserEditor state={editor} onClose={() => setEditor(null)} />

      <ConfirmDialog
        open={!!bulk}
        onOpenChange={(o) => !o && setBulk(null)}
        tone={bulk?.active ? 'default' : 'danger'}
        title={bulk?.active ? t('users.activate_title', { count: bulk.ids.length }) : t('users.deactivate_title', { count: bulk?.ids.length ?? 0 })}
        description={bulk?.active ? t('users.activate_body') : t('users.deactivate_body')}
        confirmLabel={bulk?.active ? t('users.activate') : t('users.deactivate')}
        onConfirm={runBulk}
      />

      <ConfirmDialog
        open={!!resetTarget}
        onOpenChange={(o) => !o && setResetTarget(null)}
        title={t('users.reset_title')}
        description={t('users.reset_body', { name: resetTarget?.display_name ?? '' })}
        confirmLabel={t('users.reset_password')}
        onConfirm={async () => {
          if (!resetTarget) return;
          const res = await reset.mutateAsync(resetTarget.id);
          setTempPassword(res.temporary_password);
        }}
      />

      <Dialog
        open={!!tempPassword}
        onOpenChange={(o) => !o && setTempPassword(null)}
        dismissible={false}
        title={t('users.temp_password_title')}
        description={t('users.temp_password_body')}
        footer={<Button onClick={() => setTempPassword(null)}>{t('common:actions.done_copied')}</Button>}
      >
        {tempPassword && <SecretOnce value={tempPassword} />}
      </Dialog>
    </div>
  );
}
