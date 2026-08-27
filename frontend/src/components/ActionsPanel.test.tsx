import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ActionsPanel } from './ActionsPanel';

vi.mock('../api', () => ({
  runMigrate: vi.fn(),
  runGenerateSampleData: vi.fn(),
  runPipeline: vi.fn(),
  runReset: vi.fn(),
}));

afterEach(() => {
  vi.resetAllMocks();
});

describe('ActionsPanel', () => {
  it('runs migrate and reports the result, notifying the parent on success', async () => {
    const { runMigrate } = await import('../api');
    vi.mocked(runMigrate).mockResolvedValue({ applied: ['0002_add_qpcr.sql'] });
    const onActionComplete = vi.fn();
    const user = userEvent.setup();

    render(<ActionsPanel onActionComplete={onActionComplete} />);
    await user.click(screen.getByRole('button', { name: 'Apply migrations' }));

    expect(await screen.findByText(/Applied migrations: 0002_add_qpcr.sql/)).toBeInTheDocument();
    expect(onActionComplete).toHaveBeenCalledTimes(1);
  });

  it('reports run-pipeline failure without notifying the parent', async () => {
    const { runPipeline } = await import('../api');
    vi.mocked(runPipeline).mockResolvedValue({
      succeeded: false,
      task_results: [
        { task_id: 'ingest_hplc', succeeded: false, attempts: 3, error: 'boom' },
        { task_id: 'ingest_plate_reader', succeeded: true, attempts: 1, error: null },
      ],
    });
    const onActionComplete = vi.fn();
    const user = userEvent.setup();

    render(<ActionsPanel onActionComplete={onActionComplete} />);
    await user.click(screen.getByRole('button', { name: 'Run pipeline' }));

    expect(await screen.findByText(/Pipeline run failed \(1\/2 tasks failed\)/)).toBeInTheDocument();
    expect(onActionComplete).not.toHaveBeenCalled();
  });

  it('requires confirmation before calling reset, and calls it only after confirming', async () => {
    const { runReset } = await import('../api');
    vi.mocked(runReset).mockResolvedValue({ tables_truncated: ['plate_reader_records'] });
    const onActionComplete = vi.fn();
    const user = userEvent.setup();

    render(<ActionsPanel onActionComplete={onActionComplete} />);
    await user.click(screen.getByRole('button', { name: 'Reset demo data' }));

    expect(runReset).not.toHaveBeenCalled();
    expect(screen.getByText(/permanently deletes every record/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Confirm reset' }));

    expect(runReset).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('Truncated 1 tables.')).toBeInTheDocument();
  });

  it('cancels the reset confirmation without calling the API', async () => {
    const { runReset } = await import('../api');
    const user = userEvent.setup();

    render(<ActionsPanel onActionComplete={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Reset demo data' }));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(runReset).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Reset demo data' })).toBeInTheDocument();
  });
});
