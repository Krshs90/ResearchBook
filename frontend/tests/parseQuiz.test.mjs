// node --experimental-strip-types --test tests/parseQuiz.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { parseQuiz } from "../src/components/studio/parseQuiz.ts";

const OPTIONS = "A. Huế\nB. Đà Nẵng\nC. Hà Nội\nD. Cần Thơ";

test("later lines about other options stay in the explanation (English)", () => {
  const [q] = parseQuiz(
    `### Question 1. Which city?\n${OPTIONS}\n**Answer:** C\n**Explanation:** The capital was moved in 1010 [1].\n` +
      "Answer A is wrong because it was only founded later.\nAnswer B is wrong too.",
  );
  assert.equal(q.answer, "C");
  assert.equal(
    q.explanation,
    "The capital was moved in 1010 [1].\nAnswer A is wrong because it was only founded later.\nAnswer B is wrong too.",
  );
});

test("later lines about other options stay in the explanation (Vietnamese)", () => {
  const [q] = parseQuiz(
    `### Câu 1. Thành phố nào?\n${OPTIONS}\n**Đáp án:** B\n**Giải thích:** Theo nguồn [1].\n` +
      "Đáp án A sai vì được lập sau.\nĐáp án còn lại không có trong nguồn.",
  );
  assert.equal(q.answer, "B");
  assert.equal(q.explanation, "Theo nguồn [1].\nĐáp án A sai vì được lập sau.\nĐáp án còn lại không có trong nguồn.");
});

test("the first letter of a word is not an answer", () => {
  for (const line of ["Đáp án còn lại không có trong nguồn", "Đáp án còn lại".normalize("NFD"), "Answer correctly"]) {
    const [q] = parseQuiz(`### Câu 1. Thành phố nào?\n${OPTIONS}\n${line}`);
    assert.equal(q.answer, null, line);
  }
  for (const line of ["**Đáp án:** C", "**Answer:** C.", "**答案：** C", "**答案：** C是正确的", "**Réponse :** C", "Answer: **C**"]) {
    const [q] = parseQuiz(`### Câu 1. Thành phố nào?\n${OPTIONS}\n${line}`);
    assert.equal(q.answer, "C", line);
  }
});

test("true/false and five-option questions are kept in a mixed quiz", () => {
  const quiz = parseQuiz(
    "### Question 1. Is water wet?\nA. True\nB. False\n**Answer:** A\n**Explanation:** Yes.\n\n" +
      `### Question 2. Which city?\n${OPTIONS}\nE. Vinh\n**Answer:** E\n**Explanation:** See [2].`,
  );
  assert.deepEqual(quiz.map((q) => [q.n, q.options.length, q.answer]), [[1, 2, "A"], [2, 5, "E"]]);
  assert.deepEqual(quiz[1].options.slice(3), [{ key: "D", text: "Cần Thơ" }, { key: "E", text: "Vinh" }]);
});

test("a question that was cut off before its options ended is left out", () => {
  assert.deepEqual(parseQuiz("### Question 1. Which city?\nA. Huế\nB. Đà"), []);
});

test("a labelled answer wins over a sentence that comes before it", () => {
  const [q] = parseQuiz(
    `### Question 1. Which city?\n${OPTIONS}\n**Explanation:** The capital was moved in 1010 [1].\n` +
      "Answer A is wrong because it was only founded later.\n**Answer:** C",
  );
  assert.equal(q.answer, "C");
  assert.equal(
    q.explanation,
    "The capital was moved in 1010 [1].\nAnswer A is wrong because it was only founded later.",
  );
  const [v] = parseQuiz(`### Câu 1. Thành phố nào?\n${OPTIONS}\nĐáp án A sai vì được lập sau.\n**Đáp án:** B`);
  assert.equal(v.answer, "B");
  assert.equal(v.explanation, "Đáp án A sai vì được lập sau.");
  assert.equal(v.options.at(-1).text, "Cần Thơ");
});

test("an answer without a colon is still read when it is the only one", () => {
  const [q] = parseQuiz(`### Question 1. Which city?\n${OPTIONS}\n**Answer** C\nBecause of [1].`);
  assert.equal(q.answer, "C");
  assert.equal(q.explanation, "Because of [1].");
});
