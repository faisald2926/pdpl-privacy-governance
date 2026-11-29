import { Component, type ErrorInfo, type ReactNode } from 'react';
import { RouterProvider } from 'react-router-dom';
import { DirectionProvider } from '@radix-ui/react-direction';
import { QueryClientProvider } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Toaster, TooltipProvider } from '@/components/ui';
import { AuthProvider } from './auth/AuthProvider';
import i18n from './i18n';
import { queryClient } from './queryClient';
import { router } from './router';
import { ThemeProvider } from './theme/ThemeProvider';

/** Keeps Radix primitives (menus, tabs, tooltips) in step with the active reading direction. */
function DirectionSync({ children }: { children: ReactNode }) {
  const { i18n: inst } = useTranslation();
  return <DirectionProvider dir={inst.language === 'en' ? 'ltr' : 'rtl'}>{children}</DirectionProvider>;
}

/** Last-resort boundary for errors outside the router (providers). Plain markup: nothing here may throw. */
class RootErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    if (import.meta.env.DEV) console.error(error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="grid min-h-dvh place-items-center bg-canvas p-6 text-center">
        <div className="max-w-md">
          <h1 className="text-xl font-semibold text-fg">{i18n.t('common:crash.title')}</h1>
          <p className="mt-2 text-base text-fg-muted">{i18n.t('common:crash.body')}</p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-4 h-9 rounded-md bg-primary px-4 text-base font-medium text-on-primary"
          >
            {i18n.t('common:actions.reload')}
          </button>
        </div>
      </div>
    );
  }
}

export function App() {
  return (
    <RootErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <AuthProvider>
            <DirectionSync>
              <TooltipProvider delayDuration={300} skipDelayDuration={150}>
                <RouterProvider router={router} future={{ v7_startTransition: true }} />
                <Toaster />
              </TooltipProvider>
            </DirectionSync>
          </AuthProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </RootErrorBoundary>
  );
}
