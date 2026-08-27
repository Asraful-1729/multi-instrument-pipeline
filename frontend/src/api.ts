import type {
  DagRun,
  DeadLetter,
  GenerateSampleDataResult,
  IngestionRun,
  JoinRows,
  MigrateResult,
  Report,
  ResetResult,
} from './types';

// Vite dev server: proxied to the backend (see vite.config.ts). Production
// (nginx, docker-compose `webapp` profile, task 7.7): nginx proxies /api
// itself, so the default empty base (same-origin relative paths) works
// there too. VITE_API_BASE_URL only needs setting for a non-proxied setup.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '';

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, init);
  if (!response.ok) {
    const body = await response.text();
    throw new ApiError(response.status, body || response.statusText);
  }
  return (await response.json()) as T;
}

export function getReport(): Promise<Report> {
  return request<Report>('/api/report');
}

export function getIngestionRuns(limit = 200): Promise<IngestionRun[]> {
  return request<IngestionRun[]>(`/api/ingestion-runs?limit=${limit}`);
}

export function getDeadLetters(connector?: string, limit = 200): Promise<DeadLetter[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (connector) params.set('connector', connector);
  return request<DeadLetter[]>(`/api/dead-letters?${params.toString()}`);
}

export function getJoin(): Promise<JoinRows> {
  return request<JoinRows>('/api/join');
}

export function runMigrate(): Promise<MigrateResult> {
  return request<MigrateResult>('/api/actions/migrate', { method: 'POST' });
}

export function runGenerateSampleData(): Promise<GenerateSampleDataResult> {
  return request<GenerateSampleDataResult>('/api/actions/generate-sample-data', {
    method: 'POST',
  });
}

export function runPipeline(): Promise<DagRun> {
  return request<DagRun>('/api/actions/run', { method: 'POST' });
}

export function runReset(): Promise<ResetResult> {
  return request<ResetResult>('/api/actions/reset', { method: 'POST' });
}
