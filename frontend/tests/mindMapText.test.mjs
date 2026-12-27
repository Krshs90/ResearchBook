// node --experimental-strip-types --test tests/mindMapText.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { stripNodeMarks } from "../src/lib/mindMapText.ts";

test("underscores in names are kept", () => {
  for (const name of ["learning_rate", "__init__.py", "train_test_split", "_private", "a_b and c_d", "tốc_độ_học"]) {
    assert.equal(stripNodeMarks(name), name);
  }
});

test("italic and bold underscores are removed", () => {
  assert.equal(stripNodeMarks("_text_"), "text");
  assert.equal(stripNodeMarks("see _this text_, and __that__."), "see this text, and that.");
  assert.equal(stripNodeMarks("_một_ và _hai_"), "một và hai");
  assert.equal(stripNodeMarks("_use learning_rate here_"), "use learning_rate here");
});

test("code keeps its underscores and loses its backticks", () => {
  assert.equal(stripNodeMarks("`__init__` and `_x_`"), "__init__ and _x_");
  assert.equal(stripNodeMarks("_call `train_test_split` first_"), "call train_test_split first");
  assert.equal(stripNodeMarks("a stray ` tick"), "a stray  tick");
});
