import { getReport } from '../api';
import { formatPercent } from '../format';
import type { Report } from '../types';
import { useApi } from '../useApi';
import { StatTile } from './StatTile';

export function OverviewStats({ refreshKey }: { refreshKey: number }) {
  const { data, error, loading } = useApi<Report>(getReport, [refreshKey]);

  if (loading) return <p className="muted">Loading report…</p>;
  if (error) return <p className="error-banner">Failed to load report: {error}</p>;
  if (!data) return null;

  const totalRecords = data.stats.reduce((sum, s) => sum + s.records, 0);
  const totalDeadLetters = data.stats.reduce((sum, s) => sum + s.dead_letters, 0);

  return (
    <section>
      <h2>Overview</h2>
      <p className="muted">Generated at {new Date(data.generated_at).toLocaleString()}</p>

      <div className="stat-tiles">
        <StatTile value={totalRecords.toLocaleString()} label="Total records" />
        <StatTile value={totalDeadLetters.toLocaleString()} label="Total dead letters" />
        <StatTile value={formatPercent(data.join.plate_reader_match_rate)} label="Plate reader match rate" />
        <StatTile value={formatPercent(data.join.qpcr_match_rate)} label="qPCR match rate" />
      </div>

      <div className="table-scroll">
        <table>
          <caption>Per-connector stats</caption>
          <thead>
            <tr>
              <th>Connector</th>
              <th>Records</th>
              <th>Dead letters</th>
              <th>Dead-letter rate</th>
              <th>Operator-known rate</th>
              <th>Numeric field</th>
              <th>Outliers</th>
              <th>Null numeric</th>
            </tr>
          </thead>
          <tbody>
            {data.stats.map((s) => (
              <tr key={s.connector}>
                <td>{s.connector}</td>
                <td>{s.records.toLocaleString()}</td>
                <td>{s.dead_letters.toLocaleString()}</td>
                <td>{formatPercent(s.dead_letter_rate)}</td>
                <td>{formatPercent(s.operator_known_rate)}</td>
                <td>{s.numeric_field}</td>
                <td>{s.outlier_count.toLocaleString()}</td>
                <td>{s.null_numeric_count.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
