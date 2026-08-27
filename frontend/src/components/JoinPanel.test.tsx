import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { JoinRows } from '../types';
import { JoinPanel } from './JoinPanel';

const joinRows: JoinRows = {
  summary: {
    matched: 1,
    unmatched_plate_reader: 1,
    unmatched_qpcr: 0,
    plate_reader_match_rate: 0.5,
    qpcr_match_rate: 1.0,
  },
  matched: [{ well_id: 'A1', sample_id: 'S1' }],
  unmatched_plate_reader: [{ well_id: 'A2' }],
  unmatched_qpcr: [],
};

vi.mock('../api', () => ({
  getJoin: vi.fn(),
}));

afterEach(() => {
  vi.resetAllMocks();
});

describe('JoinPanel', () => {
  it('renders summary tiles and row previews, with an empty-state for zero rows', async () => {
    const { getJoin } = await import('../api');
    vi.mocked(getJoin).mockResolvedValue(joinRows);

    render(<JoinPanel refreshKey={0} />);

    expect(await screen.findByText('50.0%')).toBeInTheDocument();
    expect(screen.getByText('100.0%')).toBeInTheDocument();
    expect(screen.getByText('A1')).toBeInTheDocument();
    expect(screen.getByText('A2')).toBeInTheDocument();
    expect(screen.getByText('Unmatched qPCR rows: none')).toBeInTheDocument();
  });
});
