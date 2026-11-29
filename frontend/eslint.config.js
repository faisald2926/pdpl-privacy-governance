import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

// Physical (non-logical) Tailwind layout utilities are forbidden: the UI is RTL-first.
const PHYSICAL_UTILITIES =
  /(^|[\s"'`:])-?(ml|mr|pl|pr|left|right|border-l|border-r|rounded-l|rounded-r|rounded-tl|rounded-tr|rounded-bl|rounded-br|text-left|text-right|float-left|float-right)-/;

export default tseslint.config(
  { ignores: ['dist', 'node_modules'] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.strict, ...tseslint.configs.stylistic],
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2023,
      globals: { ...globals.browser },
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      '@typescript-eslint/consistent-type-imports': ['error', { prefer: 'type-imports', fixStyle: 'inline-type-imports' }],
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      '@typescript-eslint/consistent-type-definitions': 'off',
      'no-restricted-syntax': [
        'error',
        {
          selector: `Literal[value=${PHYSICAL_UTILITIES}]`,
          message: 'Use logical Tailwind utilities (ms/me/ps/pe/start/end/text-start), never physical ones.',
        },
        {
          selector: `TemplateElement[value.raw=${PHYSICAL_UTILITIES}]`,
          message: 'Use logical Tailwind utilities (ms/me/ps/pe/start/end/text-start), never physical ones.',
        },
      ],
    },
  },
  {
    files: ['vite.config.ts', 'dev/**/*.ts', 'scripts/**/*.mjs', 'eslint.config.js'],
    languageOptions: { globals: { ...globals.node } },
    rules: { 'no-restricted-syntax': 'off', '@typescript-eslint/no-non-null-assertion': 'off' },
  },
  {
    // Design-system primitives and the shell export helpers next to components by design.
    files: ['src/components/ui/**/*.tsx', 'src/app/**/*.tsx', 'src/modules/*/index.ts'],
    rules: { 'react-refresh/only-export-components': 'off' },
  },
);
