import { lazy } from 'react';
import { MessageSquareText } from 'lucide-react';
import type { ModuleManifest } from '@/app/modules';
import ar from './i18n/ar.json';
import en from './i18n/en.json';

// Module manifest (docs/architecture.md section 5). Deleting this folder removes the module from the UI,
// including its top-bar launcher.
const manifest: ModuleManifest = {
  key: 'assistant',
  icon: MessageSquareText,
  navLabelKey: 'nav.label',
  order: 50,
  routes: [
    { path: '', element: lazy(() => import('./pages/AssistantPage')), permission: 'assistant.use' },
    { path: 'help', element: lazy(() => import('./pages/HelpPage')), crumbKey: 'crumbs.help', permission: 'assistant.use' },
    { path: 'settings', element: lazy(() => import('./pages/SettingsPage')), crumbKey: 'crumbs.settings', permission: 'assistant.manage' },
  ],
  // On the home page the assistant is an entry (home-entry.ts), not a module card.
  homeEntry: true,
  topbarAction: lazy(() => import('./components/Launcher')),
  topbarPermission: 'assistant.use',
  i18n: { ar, en },
};

export default manifest;
