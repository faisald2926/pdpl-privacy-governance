import { fileURLToPath, URL } from 'node:url';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig, type PluginOption } from 'vite';
import { mockApi } from './dev/mock-api';

// `npm run dev` proxies /api to the real backend (MIZAN_API_URL, default http://localhost:8000).
// `npm run dev:mock` (vite --mode mock) serves a contract-shaped in-memory API instead,
// so the shell can be developed and reviewed before the backend is running.
const REACT_PACKAGES = new Set(['react', 'react-dom', 'scheduler', 'react-router', 'react-router-dom', '@remix-run/router']);
const GRAPH_PACKAGES = new Set(['elkjs', 'html-to-image', 'classcat', 'zustand', 'd3-zoom', 'd3-drag', 'd3-selection', 'd3-transition', 'd3-dispatch']);
const SHARED_D3 = new Set(['d3-interpolate', 'd3-color', 'd3-ease', 'd3-timer']);

export default defineConfig(({ command, mode }) => {
  const useMock = command === 'serve' && mode === 'mock';
  const apiTarget = process.env.MIZAN_API_URL ?? 'http://localhost:8000';
  const plugins: PluginOption[] = [react(), tailwindcss()];
  if (useMock) plugins.push(mockApi());

  return {
    plugins,
    resolve: {
      alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    },
    server: {
      port: 5173,
      strictPort: false,
      proxy: useMock
        ? undefined
        : {
            '/api': { target: apiTarget, changeOrigin: false },
          },
    },
    preview: {
      port: 4173,
      proxy: { '/api': { target: apiTarget, changeOrigin: false } },
    },
    build: {
      target: 'es2022',
      sourcemap: false,
      chunkSizeWarningLimit: 700,
      // Never inline fonts as data: URLs: the CSP (nginx-security-headers.conf) allows font-src 'self' only.
      assetsInlineLimit: (file: string) => (/\.(woff2?|ttf|otf|eot)$/i.test(file) ? false : undefined),
      rollupOptions: {
        output: {
          manualChunks(id) {
            // Group by the package that owns the file (node_modules/<name>/ or node_modules/@scope/<name>/),
            // never by a path segment: `@floating-ui/react-dom` is not `react-dom`. The loose match put it in
            // the react chunk, which then imported vendor while vendor imported react; that chunk cycle left
            // React undefined at start-up ("Cannot read properties of undefined (reading 'createContext')").
            const pkg = /node_modules[\\/]((?:@[^\\/]+[\\/])?[^\\/]+)/.exec(id)?.[1].replace('\\', '/');
            if (!pkg) return undefined;
            // Graph canvases (data-flow and data maps) and their d3 interaction helpers: loaded only by the pages
            // that draw them.
            if (GRAPH_PACKAGES.has(pkg) || pkg.startsWith('@xyflow/')) return 'graph';
            // d3 helpers shared by the graph canvas and the charts: a small chunk of their own, so neither
            // page pulls the other's library.
            if (SHARED_D3.has(pkg)) return 'd3-shared';
            if (pkg === 'recharts' || pkg.startsWith('d3-') || pkg === 'victory-vendor') return 'charts';
            if (pkg.startsWith('@radix-ui/')) return 'radix';
            if (pkg === 'i18next' || pkg === 'react-i18next') return 'i18n';
            if (REACT_PACKAGES.has(pkg)) return 'react';
            return 'vendor';
          },
        },
      },
    },
  };
});
