import type { Me } from '../api/types';

/** Core permission strings (docs/api-platform.md). Modules declare their own as "<module>.<action>". */
export const PERMISSIONS = {
  modulesManage: 'platform.modules.manage',
  settingsManage: 'platform.settings.manage',
  usersManage: 'admin.users.manage',
  rolesManage: 'admin.roles.manage',
  auditRead: 'audit.read',
  jobsRead: 'jobs.read',
} as const;

export type CorePermission = (typeof PERMISSIONS)[keyof typeof PERMISSIONS];

export function hasPermission(user: Me | null | undefined, permission: string): boolean {
  if (!user) return false;
  return user.permissions.includes(permission) || user.permissions.includes('*');
}

export function hasAnyPermission(user: Me | null | undefined, permissions: readonly string[]): boolean {
  return permissions.some((p) => hasPermission(user, p));
}
