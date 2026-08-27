import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Report } from '../types';
import { OverviewStats } from './OverviewStats';

const mockReport: Report = {
  generated_at: '2026-01-15T00:00:00Z',
  stats: [
    {
      connector: 'plate_reader',
      records: 10,
      dead_letters: 1,
      dead_letter_rate: 0.1,
      operator_known_rate: 0.9,
      numeric_field: 'absorbance',
      outlier_count: 2,
      null_numeric_count: 0,
    },
  ],
  run_summary: {},
  join: {
    matched: 5,
    unmatched_plate_reader: 3,
    unmatched_qpcr: 2,
    plate_reader_match_rate: 0.625,
    qpcr_match_rate: 0.7143,
  },
};

vi.mock('../api', () => ({
  getReport: vi.fn(),
}));

afterEach(() => {
  vi.resetAllMocks();
});

describe('OverviewStats', () => {
  it('renders per-connector stats and headline tiles from the report', async () => {
    const { getReport } = await import('../api');
    vi.mocked(getReport).mockResolvedValue(mockReport);

    render(<OverviewStats refreshKey={0} />);

    expect(await screen.findByText('plate_reader')).toBeInTheDocument();
    expect(screen.getAllByText('10')).toHaveLength(2); // total-records tile + the one connector's row
    expect(screen.getByText('absorbance')).toBeInTheDocument();
    expect(screen.getByText('62.5%')).toBeInTheDocument();
    expect(screen.getByText('71.4%')).toBeInTheDocument();
  });

  it('shows an error banner when the report fails to load', async () => {
    const { getReport } = await import('../api');
    vi.mocked(getReport).mockRejectedValue(new Error('network down'));

    render(<OverviewStats refreshKey={0} />);

    expect(await screen.findByText(/Failed to load report/)).toBeInTheDocument();
    expect(screen.getByText(/network down/)).toBeInTheDocument();
  });
});
