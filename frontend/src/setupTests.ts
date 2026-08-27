import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';
import '@testing-library/jest-dom/vitest';

// `globals: false` in vite.config.ts means React Testing Library's own
// afterEach(cleanup) auto-registration (which looks for a global
// `afterEach`) never fires — do it explicitly instead, or renders leak
// across tests within the same file.
afterEach(cleanup);
