import { QUIZ_ANSWER, QUIZ_EXPLAIN, QUIZ_SPLIT } from "./markers.ts";

const KEYS = ["A", "B", "C", "D", "E", "F"] as const;
type QuizKey = (typeof KEYS)[number];

export interface QuizQuestion {
  n: number;
  question: string;
  options: { key: QuizKey; text: string }[];
  answer: QuizKey | null;
  explanation: string;
}

function findAnswerLine(lines: string[]): number {
  const start = lines.findIndex((line) => line.trim());
  const found = lines.flatMap((line, at) => {
    const match = at > start ? line.trim().match(QUIZ_ANSWER) : null;
    return match ? [{ at, labelled: /[:：]/.test(match[0]) }] : [];
  });
  return (found.find((line) => line.labelled) ?? found[0])?.at ?? -1;
}

export function parseQuiz(markdown: string): QuizQuestion[] {
  const blocks = markdown.replace(/\r\n/g, "\n").split(QUIZ_SPLIT);
  const out: QuizQuestion[] = [];
  // split có nhóm bắt: [trước, số, nội dung, số, nội dung...]
  for (let i = 1; i < blocks.length; i += 2) {
    const n = Number(blocks[i]);
    const body = blocks[i + 1] ?? "";
    const lines = body.split("\n");
    const answerLine = findAnswerLine(lines);
    const qLines: string[] = [];
    const options: QuizQuestion["options"] = [];
    let answer: QuizQuestion["answer"] = null;
    const explain: string[] = [];
    let mode: "q" | "opt" | "exp" = "q";
    for (const [at, raw] of lines.entries()) {
      const line = raw.trim();
      if (!line) continue;
      // Dòng đầu tiên luôn là nội dung câu hỏi (kể cả khi mở đầu bằng "Giải thích…", "Explanation…").
      const first = mode === "q" && !qLines.length;
      // Tiếng Trung có thể viết "A．" / "A、" / "A：" (dấu toàn khổ).
      const opt = line.match(/^(?:[-*]\s*)?\*{0,2}([A-F])\*{0,2}\s*[.)\]:．、：）]\s*(.+)$/);
      // Only the first answer counts: a later "Answer A is wrong because…" belongs to the explanation.
      const ans = first ? null : line.match(QUIZ_ANSWER);
      const exp = first ? null : line.match(QUIZ_EXPLAIN);
      if (ans && at === answerLine) {
        answer = ans[1].toUpperCase() as QuizKey;
        mode = "exp";
      } else if (exp) {
        if (exp[1]) explain.push(exp[1]);
        mode = "exp";
      } else if (opt && mode !== "exp" && opt[1] === KEYS[options.length]) {
        options.push({ key: opt[1] as QuizKey, text: opt[2].trim() });
        mode = "opt";
      } else if (mode === "q") {
        qLines.push(line);
      } else if (mode === "exp" || ans) {
        explain.push(line);
        mode = "exp";
      } else if (options.length) {
        options[options.length - 1].text += " " + line;
      }
    }
    // Fewer than four options (true/false…) need an answer: without one the question may be cut off.
    if (qLines.length && (options.length >= 4 || (options.length >= 2 && answer))) {
      out.push({ n: Number.isFinite(n) ? n : out.length + 1, question: qLines.join(" "), options, answer, explanation: explain.join("\n") });
    }
  }
  return out;
}
