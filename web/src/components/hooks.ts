"use client";

import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import type { Branch } from "@/lib/types";

export function useBranches() {
  return useApi<Branch[]>("branches", { dedupingInterval: 60_000 });
}

/** Delay a fast-changing value (search boxes) so we don't hit the API on every keystroke. */
export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}
