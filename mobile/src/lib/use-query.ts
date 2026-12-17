import { useCallback, useEffect, useState } from "react";
import { useApi } from "./auth";

/** Minimal fetch-on-mount hook with pull-to-refresh support. */
export function useQuery<T>(path: string | null) {
  const api = useApi();
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<Error | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    if (!path) return;
    setRefreshing(true);
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e : new Error("Request failed"));
    } finally {
      setRefreshing(false);
    }
  }, [api, path]);

  useEffect(() => {
    void load();
  }, [load]);

  return { data, error, refreshing, reload: load };
}
