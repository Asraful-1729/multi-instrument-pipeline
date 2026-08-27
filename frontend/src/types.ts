// Mirrors backend/schemas.py (BUILD_PLAN task 7.2/7.3). Keep field names
// and shapes in sync with that file — there is no shared codegen between
// the two, so a backend schema change must be reflected here by hand.

export interface ConnectorStats {
  connector: string;
  records: number;
  dead_letters: number;
  dead_letter_rate: number;
  operator_known_rate: number;
  numeric_field: string;
  outlier_count: number;
  null_numeric_count: number;
}

export interface JoinSummary {
  matched: number;
  unmatched_plate_reader: number;
  unmatched_qpcr: number;
  plate_reader_match_rate: number;
  qpcr_match_rate: number;
}

export interface Report {
  generated_at: string;
  stats: ConnectorStats[];
  run_summary: Record<string, Record<string, number>>;
  join: JoinSummary;
}

export interface IngestionRun {
  run_id: string;
  connector: string;
  source_file: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  records_loaded: number;
  dead_letter_count: number;
}

export interface DeadLetter {
  id: number;
  run_id: string;
  connector: string;
  source_file: string;
  row_number: number;
  raw_fragment: string;
  reason: string;
  detected_at: string;
}

// Row shape varies by connector's harmonized schema (see backend/schemas.py's
// JoinRowsOut docstring) — not worth a fully-typed model on this side either.
export type JoinRow = Record<string, unknown>;

export interface JoinRows {
  summary: JoinSummary;
  matched: JoinRow[];
  unmatched_plate_reader: JoinRow[];
  unmatched_qpcr: JoinRow[];
}

export interface TaskResult {
  task_id: string;
  succeeded: boolean;
  attempts: number;
  error: string | null;
}

export interface DagRun {
  succeeded: boolean;
  task_results: TaskResult[];
}

export interface MigrateResult {
  applied: string[];
}

export interface GenerateSampleDataResult {
  written: string[];
}

export interface ResetResult {
  tables_truncated: string[];
}
