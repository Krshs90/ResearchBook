import assert from "node:assert/strict";
import test from "node:test";
import { utf16Offsets } from "../src/lib/utf16.ts";

test("offsets skip the second half of emoji, in any order", () => {
  const text = "😀a😀b";
  const at = utf16Offsets(text);
  assert.deepEqual([0, 1, 2, 3, 4, 99].map(at), [0, 2, 3, 5, 6, 6]);
  assert.equal(at(1), 2); // quay lại vị trí trước
  assert.equal(text.slice(at(3), at(4)), "b");
});

test("text without emoji keeps its offsets", () => {
  const at = utf16Offsets("Tiếng Việt");
  assert.deepEqual([-1, 0, 4, 99].map(at), [0, 0, 4, 10]);
});
