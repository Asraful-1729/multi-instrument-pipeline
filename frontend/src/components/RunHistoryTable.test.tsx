import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { IngestionRun } from '../types';
import { RunHistoryTable } from './RunHistoryTable';

const runs: IngestionRun[] = [
  {
    run_id: '11111111-1111-1111-1111-111111111111',
    connector: 'plate_reader',
    source_file: '/data/raw/plate_reader/plate.csv',
    started_at: '2026-01-15T00:00:00Z',
    finished_at: '2026-01-15T00:00:01Z',
    status: 'success',
    records_loaded: 10,
    dead_letter_count: 0,
  },
  {
    run_id: '22222222-2222-2222-2222-222222222222',
    connector: 'hplc',
    source_file: '/data/raw/hplc/hplc.txt',
    started_at: '2026-01-15T00:01:00Z',
    finished_at: null,
    status: 'failed',
    records_loaded: 0,
    dead_letter_count: 3,
  },
];

vi.mock('../api', () => ({
  getIngestionRuns: vi.fn(),
}));

afterEach(() => {
  vi.resetAllMocks();
});

describe('RunHistoryTable', () => {
  it('renders one row per run with a status pill', async () => {
    const { getIngestionRuns } = await import('../api');
    vi.mocked(getIngestionRuns).mockResolvedValue(runs);

    render(<RunHistoryTable refreshKey={0} />);

    expect(await screen.findByText('plate_reader')).toBeInTheDocument();
    expect(screen.getByText('hplc')).toBeInTheDocument();
    expect(screen.getByText('Success')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
  });

  it('shows an empty state when there are no runs', async () => {
    const { getIngestionRuns } = await import('../api');
    vi.mocked(getIngestionRuns).mockResolvedValue([]);

    render(<RunHistoryTable refreshKey={0} />);

    expect(await screen.findByText('No ingestion runs yet.')).toBeInTheDocument();
  });
});
