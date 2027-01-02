import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { ApiError } from "../api/errors";

export type AsyncState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "done"; data: T }
  | { state: "failed"; error: ApiError };

function asApiError(problem: unknown): ApiError {
  if (problem instanceof ApiError) return problem;
  return new ApiError({ kind: "invalid_response", message: String((problem as Error)?.message ?? problem) });
}

/** Loads data for a screen; re-runs when `key` changes, cancels stale requests. */
export function useLoad<T>(load: ((signal: AbortSignal) => Promise<T>) | null, key: string) {
  const [result, setResult] = useState<AsyncState<T>>({ state: "idle" });
  const [tick, setTick] = useState(0);
  const loader = useRef(load);
  useLayoutEffect(() => {
    loader.current = load;
  });
  useEffect(() => {
    const run = loader.current;
    if (!run) {
      setResult({ state: "idle" });
      return;
    }
    const controller = new AbortController();
    setResult({ state: "loading" });
    run(controller.signal).then(
      (data) => !controller.signal.aborted && setResult({ state: "done", data }),
      (problem) => {
        const error = asApiError(problem);
        if (!controller.signal.aborted && error.kind !== "aborted") setResult({ state: "failed", error });
      });
    return () => controller.abort();
  }, [key, tick]);
  const reload = useCallback(() => setTick((n) => n + 1), []);
  return [result, reload] as const;
}

/** Runs a user action (a POST) and keeps its state. */
export function useAction<A extends unknown[], T>(action: (...args: A) => Promise<T>) {
  const [result, setResult] = useState<AsyncState<T>>({ state: "idle" });
  const run = useCallback(async (...args: A) => {
    setResult({ state: "loading" });
    try {
      const data = await action(...args);
      setResult({ state: "done", data });
      return data;
    } catch (problem) {
      setResult({ state: "failed", error: asApiError(problem) });
      return undefined;
    }
  }, [action]);
  const reset = useCallback(() => setResult({ state: "idle" }), []);
  return [result, run, reset] as const;
}
