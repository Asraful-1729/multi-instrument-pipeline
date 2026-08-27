import { getIngestionRuns } from '../api';
import type { IngestionRun } from '../types';
import { useApi } from '../useApi';
import { StatusPill } from './StatusPill';

export function RunHistoryTable({ refreshKey }: { refreshKey: number }) {
  const { data, error, loading } = useApi<IngestionRun[]>(getIngestionRuns, [refreshKey]);

  return (
    <section>
      <h2>Run history</h2>
      {loading && <p className="muted">Loading run history…</p>}
      {error && <p className="error-banner">Failed to load run history: {error}</p>}
      {data && data.length === 0 && <p className="muted">No ingestion runs yet.</p>}
      {data && data.length > 0 && (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Started at</th>
                <th>Connector</th>
                <th>Status</th>
                <th>Records loaded</th>
                <th>Dead letters</th>
                <th>Source file</th>
              </tr>
            </thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.run_id}>
                  <td>{new Date(r.started_at).toLocaleString()}</td>
                  <td>{r.connector}</td>
                  <td>
                    <StatusPill status={r.status} />
                  </td>
                  <td>{r.records_loaded.toLocaleString()}</td>
                  <td>{r.dead_letter_count.toLocaleString()}</td>
                  <td>{r.source_file}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
