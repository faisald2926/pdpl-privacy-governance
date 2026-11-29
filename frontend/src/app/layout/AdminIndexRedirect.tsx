import { Navigate } from 'react-router-dom';
import { Forbidden } from '../auth/guards';
import { useAuth } from '../auth/AuthProvider';
import { ADMIN_LINKS } from './Sidebar';

/** /admin has no page of its own: go to the first admin page the user may open. */
export function AdminIndexRedirect() {
  const { can } = useAuth();
  const first = ADMIN_LINKS.find((l) => can(l.permission));
  return first ? <Navigate to={first.to} replace /> : <Forbidden />;
}
