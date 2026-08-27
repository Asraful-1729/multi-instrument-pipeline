import { getJoin } from '../api';
import { formatPercent } from '../format';
import type { JoinRow, JoinRows } from '../types';
import { useApi } from '../useApi';
import { StatTile } from './StatTile';

const PREVIEW_LIMIT = 10;

function RowsTable({ caption, rows }: { caption: string; rows: JoinRow[] }) {
  if (rows.length === 0) {
    return (
      <p className="muted">
        {caption}: none
      </p>
    );
  }
  const columns = Object.keys(rows[0]);
  const preview = rows.slice(0, PREVIEW_LIMIT);
  return (
    <div className="table-scroll">
      <table>
        <caption>
          {caption} ({rows.length.toLocaleString()}{rows.length > PREVIEW_LIMIT ? `, showing first ${PREVIEW_LIMIT}` : ''})
        </caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.map((row, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c}>{String(row[c] ?? '')}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function JoinPanel({ refreshKey }: { refreshKey: number }) {
  const { data, error, loading } = useApi<JoinRows>(getJoin, [refreshKey]);

  if (loading) return <p className="muted">Loading join…</p>;
  if (error) return <p className="error-banner">Failed to load join: {error}</p>;
  if (!data) return null;

  return (
    <section>
      <h2>Cross-instrument join</h2>
      <div className="stat-tiles">
        <StatTile value={data.summary.matched.toLocaleString()} label="Matched" />
        <StatTile
          value={formatPercent(data.summary.plate_reader_match_rate)}
          label="Plate reader match rate"
        />
        <StatTile value={formatPercent(data.summary.qpcr_match_rate)} label="qPCR match rate" />
      </div>
      <RowsTable caption="Matched rows" rows={data.matched} />
      <RowsTable caption="Unmatched plate reader rows" rows={data.unmatched_plate_reader} />
      <RowsTable caption="Unmatched qPCR rows" rows={data.unmatched_qpcr} />
    </section>
  );
}
