import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { linkCitations, plainForCopy } from "../src/lib/citations.ts";

const valid = new Set([1, 2]);

test("display and copy keep function calls and Markdown dividers beside citations", () => {
  const text = "Gọi hàm f() rồi xem [1].\n\n****\n\nGọi g() tiếp.";
  assert.equal(linkCitations(text, valid, true), "Gọi hàm f() rồi xem [1](#cite-1).\n\n****\n\nGọi g() tiếp.");
  assert.equal(plainForCopy(text, valid, true), "Gọi hàm f() rồi xem.\n\n****\n\nGọi g() tiếp.");
});

test("only wrappers emptied by removed citations disappear", () => {
  for (const cite of ["([9])", "**[9]**", "( [9] [8] )", "**[8][9]**", "(**[9]**)", "**([9])**", "(\n[9]\n)"]) {
    const text = "f()\n\n****\n\n" + cite;
    assert.equal(linkCitations(text, valid, true), "f()\n\n****\n\n");
    assert.equal(plainForCopy(text, valid, true), "f()\n\n****\n\n");
  }
});

test("keep wrappers when citations are linked or still awaiting sources", () => {
  const text = "([1]) **[2]**";
  assert.equal(linkCitations(text, valid, true), "([1](#cite-1)) **[2](#cite-2)**");
  assert.equal(plainForCopy("**[2]**", valid, true), "");
  assert.equal(linkCitations(text, new Set(), false), text);
  assert.equal(plainForCopy(text, new Set(), false), text);
});

test("citation links do not change inline code or fenced code", () => {
  const code = "`arr[0]`\n\n~~~python\nfirst = data[0]\nsecond = data[1]\n~~~";
  assert.equal(linkCitations(`${code}\n\nEvidence [1].`, valid, true), `${code}\n\nEvidence [1](#cite-1).`);
});

test("nested, indented and unclosed code blocks keep their text", () => {
  const code = "> ```python\n> arr[1]\n> ```\n\n    arr[0]\n\n```python\narr[1]";
  assert.equal(linkCitations(code, valid, true), code);
});

test("math intervals are preserved while prose citations are linked", () => {
  const text = "aged [18, 60] and x ∈ [0, 1]. Evidence [2].";
  assert.equal(linkCitations(text, valid, true), "aged [18, 60] and x ∈ [0, 1]. Evidence [2](#cite-2).");
});

test("copy removes prose citations while preserving code and both kinds of interval", () => {
  const code = "    first = data[0]\n    second = data[1]\n\n`arr[0]`";
  const text = "aged [18, 60] and x ∈ [0, 1]. Evidence [1, 2].";
  assert.equal(plainForCopy(`${code}\n\n${text}`, valid, true), `${code}\n\naged [18, 60] and x ∈ [0, 1]. Evidence.`);
});

test("existing citation groups and explicit links still render as before", () => {
  const text = "`arr[0]` Evidence [1][2][3][4] and [1](https://example.com).";
  assert.equal(
    linkCitations(text, new Set([1, 2, 3, 4]), true),
    "`arr[0]` Evidence [1–4](#cites-1.2.3.4) and [1](https://example.com).",
  );
});

const ranges = new URL("../../backend/tests/fixtures/citation_ranges.json", import.meta.url);
for (const { text, sources, used } of JSON.parse(readFileSync(ranges, "utf8"))) {
  test(`citation range: ${text}`, () => {
    const known = new Set(Array.isArray(sources) ? sources : Array.from({ length: sources }, (_, i) => i + 1));
    const linked = linkCitations(text, known, true);
    const copied = plainForCopy(text, known, true);
    if (!used.length) {
      assert.equal(linked, text);
      assert.equal(copied, text);
      return;
    }
    const numbers = [...linked.matchAll(/#cites?-([\d.]+)/g)].flatMap((m) => m[1].split(".").map(Number));
    assert.deepEqual(numbers, used);
    assert.equal(copied, "Bản.");
  });
}

test("a bracketed year is text, not a citation whose source is gone", () => {
  const text = "Theo Smith [2019], kết quả tốt [1].";
  assert.equal(linkCitations(text, valid, true), "Theo Smith [2019], kết quả tốt [1](#cite-1).");
  assert.equal(plainForCopy(text, valid, true), "Theo Smith [2019], kết quả tốt.");
  assert.equal(linkCitations("Ý [1000].", new Set([1000]), true), "Ý [1000](#cite-1000).");
});
