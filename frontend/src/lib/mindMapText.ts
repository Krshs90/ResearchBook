/**
 * Removes the Markdown marks a mind map node does not draw: backticks and italic / bold underscores.
 * Underscores inside a word (learning_rate), in a file name (__init__.py) or in `code` are kept.
 */
const CODE = /(`+)(.+?)\1/g;
const UNDERSCORE_MARK = /(?<![\p{L}\p{N}_])(_{1,3})(?=[^\s_])(.+?)(?<=[^\s_])\1(?![\p{L}\p{N}_]|\.[\p{L}\p{N}])/gu;

export function stripNodeMarks(text: string): string {
  const code: string[] = [];
  // Put code aside so that its underscores are not read as italic.
  const rest = text.replace(CODE, (_whole, _ticks: string, inner: string) => `\uE000${code.push(inner) - 1}\uE001`);
  return rest
    .replace(UNDERSCORE_MARK, "$2")
    .replace(/`/g, "")
    .replace(/\uE000(\d+)\uE001/g, (whole, i: string) => code[Number(i)] ?? whole);
}
