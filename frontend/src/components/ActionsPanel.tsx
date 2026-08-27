import { useState } from 'react';
import { runGenerateSampleData, runMigrate, runPipeline, runReset } from '../api';

type ActionKey = 'migrate' | 'generate' | 'run' | 'reset';

interface ActionOutcome {
  message: string;
  isError: boolean;
}

export function ActionsPanel({ onActionComplete }: { onActionComplete: () => void }) {
  const [running, setRunning] = useState<ActionKey | null>(null);
  const [outcome, setOutcome] = useState<ActionOutcome | null>(null);
  const [confirmingReset, setConfirmingReset] = useState(false);

  async function perform(key: ActionKey, action: () => Promise<ActionOutcome>) {
    setRunning(key);
    setOutcome(null);
    try {
      const result = await action();
      setOutcome(result);
      if (!result.isError) onActionComplete();
    } finally {
      setRunning(null);
    }
  }

  const disabled = running !== null;

  return (
    <section>
      <h2>Actions</h2>
      {outcome && (
        <p className={outcome.isError ? 'error-banner' : 'muted'}>{outcome.message}</p>
      )}

      <div className="stat-tiles">
        <button
          type="button"
          disabled={disabled}
          onClick={() =>
            perform('migrate', async () => {
              const result = await runMigrate();
              return {
                isError: false,
                message:
                  result.applied.length === 0
                    ? 'No pending migrations.'
                    : `Applied migrations: ${result.applied.join(', ')}`,
              };
            }).catch((err: unknown) =>
              setOutcome({ isError: true, message: `Migrate failed: ${String(err)}` }),
            )
          }
        >
          {running === 'migrate' ? 'Applying…' : 'Apply migrations'}
        </button>

        <button
          type="button"
          disabled={disabled}
          onClick={() =>
            perform('generate', async () => {
              const result = await runGenerateSampleData();
              return { isError: false, message: `Wrote ${result.written.length} sample files.` };
            }).catch((err: unknown) =>
              setOutcome({ isError: true, message: `Generate sample data failed: ${String(err)}` }),
            )
          }
        >
          {running === 'generate' ? 'Generating…' : 'Generate sample data'}
        </button>

        <button
          type="button"
          className="primary"
          disabled={disabled}
          onClick={() =>
            perform('run', async () => {
              const result = await runPipeline();
              const failed = result.task_results.filter((t) => !t.succeeded).length;
              return {
                isError: !result.succeeded,
                message: result.succeeded
                  ? `Pipeline run succeeded (${result.task_results.length} tasks).`
                  : `Pipeline run failed (${failed}/${result.task_results.length} tasks failed).`,
              };
            }).catch((err: unknown) =>
              setOutcome({ isError: true, message: `Run failed: ${String(err)}` }),
            )
          }
        >
          {running === 'run' ? 'Running…' : 'Run pipeline'}
        </button>

        {!confirmingReset ? (
          <button
            type="button"
            className="danger"
            disabled={disabled}
            onClick={() => setConfirmingReset(true)}
          >
            Reset demo data
          </button>
        ) : (
          <div className="stat-tile">
            <p className="error-banner">
              This permanently deletes every record in every table. Are you sure?
            </p>
            <button
              type="button"
              className="danger"
              disabled={disabled}
              onClick={() => {
                setConfirmingReset(false);
                void perform('reset', async () => {
                  const result = await runReset();
                  return {
                    isError: false,
                    message: `Truncated ${result.tables_truncated.length} tables.`,
                  };
                }).catch((err: unknown) =>
                  setOutcome({ isError: true, message: `Reset failed: ${String(err)}` }),
                );
              }}
            >
              {running === 'reset' ? 'Resetting…' : 'Confirm reset'}
            </button>
            <button type="button" disabled={disabled} onClick={() => setConfirmingReset(false)}>
              Cancel
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
