import { useState } from 'react';
import { getDeadLetters } from '../api';
import type { DeadLetter } from '../types';
import { useApi } from '../useApi';

const CONNECTORS = ['plate_reader', 'hplc', 'flow_cytometry', 'qpcr'];

export function DeadLettersTable({ refreshKey }: { refreshKey: number }) {
  const [connector, setConnector] = useState('');
  const { data, error, loading } = useApi<DeadLetter[]>(
    () => getDeadLetters(connector || undefined),
    [refreshKey, connector],
  );

  return (
    <section>
      <h2>Dead letters</h2>
      <label htmlFor="connector-filter">Connector: </label>
      <select
        id="connector-filter"
        value={connector}
        onChange={(e) => setConnector(e.target.value)}
      >
        <option value="">All</option>
        {CONNECTORS.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>

      {loading && <p className="muted">Loading dead letters…</p>}
      {error && <p className="error-banner">Failed to load dead letters: {error}</p>}
      {data && data.length === 0 && <p className="muted">No dead letters.</p>}
      {data && data.length > 0 && (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Detected at</th>
                <th>Connector</th>
                <th>Source file</th>
                <th>Row</th>
                <th>Reason</th>
                <th>Raw fragment</th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id}>
                  <td>{new Date(d.detected_at).toLocaleString()}</td>
                  <td>{d.connector}</td>
                  <td>{d.source_file}</td>
                  <td>{d.row_number}</td>
                  <td>{d.reason}</td>
                  <td>{d.raw_fragment}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
