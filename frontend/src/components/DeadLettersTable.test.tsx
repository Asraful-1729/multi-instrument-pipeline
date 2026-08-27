import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DeadLetter } from '../types';
import { DeadLettersTable } from './DeadLettersTable';

const deadLetters: DeadLetter[] = [
  {
    id: 1,
    run_id: '11111111-1111-1111-1111-111111111111',
    connector: 'plate_reader',
    source_file: '/data/raw/plate_reader/plate.csv',
    row_number: 3,
    raw_fragment: 'A1,not-a-number,450,2026-01-15T00:00:00',
    reason: 'invalid numeric value',
    detected_at: '2026-01-15T00:00:00Z',
  },
];

vi.mock('../api', () => ({
  getDeadLetters: vi.fn(),
}));

afterEach(() => {
  vi.resetAllMocks();
});

describe('DeadLettersTable', () => {
  it('renders dead-letter rows', async () => {
    const { getDeadLetters } = await import('../api');
    vi.mocked(getDeadLetters).mockResolvedValue(deadLetters);

    render(<DeadLettersTable refreshKey={0} />);

    expect(await screen.findByText('invalid numeric value')).toBeInTheDocument();
    expect(getDeadLetters).toHaveBeenCalledWith(undefined);
  });

  it('re-fetches with the selected connector when the filter changes', async () => {
    const { getDeadLetters } = await import('../api');
    vi.mocked(getDeadLetters).mockResolvedValue([]);
    const user = userEvent.setup();

    render(<DeadLettersTable refreshKey={0} />);
    await screen.findByText('No dead letters.');

    await user.selectOptions(screen.getByLabelText('Connector:'), 'qpcr');

    expect(getDeadLetters).toHaveBeenLastCalledWith('qpcr');
  });
});
