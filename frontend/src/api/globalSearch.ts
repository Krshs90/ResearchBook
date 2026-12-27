import type { QueryClient } from "@tanstack/react-query";

export const globalSearchKey = ["global-search"] as const;

export function invalidateGlobalSearch(client: QueryClient) {
  return client.invalidateQueries({ queryKey: globalSearchKey });
}

export function submitGlobalSearch(
  input: string,
  query: string,
  setQuery: (query: string) => void,
  refetch: () => unknown,
) {
  const next = input.trim();
  if (next && next === query) {
    void refetch();
  } else {
    setQuery(next);
  }
}
