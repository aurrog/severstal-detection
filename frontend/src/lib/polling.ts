import { useCallback, useEffect, useState } from "react";
import type { PageRequest } from "../api/operations";
import { errorMessage } from "../api/http";

type Load<T> = (signal: AbortSignal) => Promise<T>;

export function usePolling<T>(load: Load<T>, interval: number | false = 3000) {
  const [result, setResult] = useState<{ load: Load<T>; data?: T; error?: string }>();
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function update() {
      try {
        const data = await load(controller.signal);
        if (!controller.signal.aborted) setResult({ load, data });
      } catch (failure) {
        if (!controller.signal.aborted) {
          setResult((previous) => ({
            load,
            data: previous?.load === load ? previous.data : undefined,
            error: errorMessage(failure),
          }));
        }
      } finally {
        if (!controller.signal.aborted && interval !== false) timer = setTimeout(() => void update(), interval);
      }
    }
    void update();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [load, revision, interval]);

  return { data: result?.load === load ? result.data : undefined, error: result?.load === load ? result.error : undefined, refresh };
}

const PAGE_SIZE = 25;

export function usePage<T>(fetchPage: PageRequest<T>, interval?: number | false) {
  const [index, setIndex] = useState(0);
  const load = useCallback(
    (signal: AbortSignal) => fetchPage(index * PAGE_SIZE, PAGE_SIZE + 1, signal),
    [fetchPage, index],
  );
  const { data, error } = usePolling(load, interval);
  return {
    items: data?.slice(0, PAGE_SIZE),
    error,
    index,
    hasNext: (data?.length ?? 0) > PAGE_SIZE,
    setIndex,
  };
}
