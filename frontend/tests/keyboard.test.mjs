import assert from "node:assert/strict";
import test from "node:test";
import { isTopLayer, menuIndex, registerLayer } from "../src/components/common/keyboard.ts";

test("dismissing a confirmation leaves the underlying dialog active", () => {
  const dialog = {}, confirmation = {};
  const close = registerLayer(dialog);
  const dismiss = registerLayer(confirmation);
  try {
    assert.equal(isTopLayer(dialog), false);
    assert.equal(isTopLayer(confirmation), true);
    dismiss();
    assert.equal(isTopLayer(dialog), true);
  } finally {
    dismiss();
    close();
  }
});

test("unmounting an older layer does not remove a newer one", () => {
  const dialog = {}, menu = {};
  const close = registerLayer(dialog);
  const dismiss = registerLayer(menu, dialog);
  try {
    close();
    assert.equal(isTopLayer(menu), true);
  } finally {
    dismiss();
    close();
  }
});

test("menu arrows wrap, Home and End jump, and other controls keep their keys", () => {
  assert.equal(menuIndex("ArrowUp", 0, 3), 2);
  assert.equal(menuIndex("ArrowDown", 2, 3), 0);
  assert.equal(menuIndex("ArrowDown", 0, 3), 1);
  assert.equal(menuIndex("Home", 1, 3), 0);
  assert.equal(menuIndex("End", 1, 3), 2);
  assert.equal(menuIndex("ArrowUp", 0, 1), 0);
  assert.equal(menuIndex("ArrowDown", -1, 3), null);
  assert.equal(menuIndex("End", 0, 0), null);
  assert.equal(menuIndex("Enter", 1, 3), null);
  assert.equal(menuIndex("Tab", 0, 3), null);
});
