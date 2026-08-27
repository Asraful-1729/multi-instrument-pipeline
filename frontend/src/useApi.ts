import { useEffect, useState } from 'react';

export interface AsyncState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

// Re-fetches whenever `deps` changes (e.g. a filter or a refresh counter
// bumped after an action succeeds) — every view stays in sync with the
// backend without a shared store.
export function useApi<T>(fetcher: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [state, setState] = useState<AsyncState<T>>({ data: null, error: null, loading: true });

  // `deps` is this hook's whole point: callers pass their own dependency
  // list, which oxlint can't statically verify — that's expected here.
  /* oxlint-disable react-hooks/exhaustive-deps */
  useEffect(() => {
    let cancelled = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    fetcher()
      .then((data) => {
        if (!cancelled) setState({ data, error: null, loading: false });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({ data: null, error: err instanceof Error ? err.message : String(err), loading: false });
        }
      });
    return () => {
      cancelled = true;
    };
  }, deps);
  /* oxlint-enable react-hooks/exhaustive-deps */

  return state;
}
