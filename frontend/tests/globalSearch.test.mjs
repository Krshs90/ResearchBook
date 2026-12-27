import assert from "node:assert/strict";
import test from "node:test";
import { QueryClient } from "@tanstack/react-query";
import { globalSearchKey, invalidateGlobalSearch, submitGlobalSearch } from "../src/api/globalSearch.ts";

test("resubmitting the same trimmed search refetches, while a new search updates the query", () => {
  const calls = [];
  const setQuery = (query) => calls.push(["query", query]);
  const refetch = () => calls.push(["refetch"]);
  submitGlobalSearch("  sample  ", "sample", setQuery, refetch);
  submitGlobalSearch("  changed  ", "sample", setQuery, refetch);
  submitGlobalSearch(" ", "sample", setQuery, refetch);
  assert.deepEqual(calls, [["refetch"], ["query", "changed"], ["query", ""]]);
});

test("source changes invalidate all cached global searches without invalidating unrelated queries", async () => {
  const client = new QueryClient();
  const first = [...globalSearchKey, "first"];
  const second = [...globalSearchKey, "second"];
  const unrelated = ["notebooks"];
  client.setQueryData(first, ["old result"]);
  client.setQueryData(second, []);
  client.setQueryData(unrelated, []);
  await invalidateGlobalSearch(client);
  assert.equal(client.getQueryState(first).isInvalidated, true);
  assert.equal(client.getQueryState(second).isInvalidated, true);
  assert.equal(client.getQueryState(unrelated).isInvalidated, false);
  client.clear();
});
