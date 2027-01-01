// node --experimental-strip-types --test tests/studioRun.test.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";

const STUBS = {
  react: `
    const h = globalThis.studioTest;
    export const useState = (init) => [h.state ?? (typeof init === "function" ? init() : init), (v) => { h.state = typeof v === "function" ? v(h.state) : v; }];
    export const useEffect = (fn) => { fn(); };
    export const useRef = (current) => (h.ref ??= { current });
    export const useCallback = (fn) => fn;`,
  "@tanstack/react-query": "export const useQueryClient = () => ({ invalidateQueries: async () => {} });",
  "../../api/client": "export class ApiError extends Error {} export const api = { studioUrl: () => '/studio' };",
  "../../api/hooks": "export const keys = { notes: () => ['notes'], budget: ['budget'] };",
  "../../lib/cost": "export const addSessionCost = () => {};",
  "../../i18n": "export const t = (s) => s;",
  "../../api/sse": "export const postSSE = (_url, _body, signal) => globalThis.studioTest.open(signal);",
};

register(`data:text/javascript,${encodeURIComponent(`
  const stubs = ${JSON.stringify(STUBS)};
  export async function resolve(specifier, context, next) {
    if (stubs[specifier]) return { url: "stub:" + specifier, shortCircuit: true };
    return next(/^\\.\\/\\w+$/.test(specifier) ? specifier + ".ts" : specifier, context);
  }
  export async function load(url, context, next) {
    if (!url.startsWith("stub:")) return next(url, context);
    return { format: "module", source: stubs[url.slice(5)], shortCircuit: true };
  }`)}`);

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

function stream(signal) {
  const queue = [];
  let wake = () => {};
  signal.addEventListener("abort", () => wake());
  return {
    send(event) {
      queue.push(event);
      wake();
    },
    async *events() {
      while (true) {
        while (queue.length) {
          const event = queue.shift();
          if (event === null) return;
          yield event;
        }
        if (signal.aborted) return;
        await new Promise((resolve) => (wake = resolve));
      }
    },
  };
}

let nextNb = 0;
async function setup() {
  const nbId = `nb-${++nextNb}`;
  const streams = [];
  globalThis.studioTest = {
    state: null,
    open(signal) {
      const s = stream(signal);
      streams.push(s);
      return s.events();
    },
  };
  const { useStudioRun } = await import("../src/components/studio/useStudioRun.ts");
  return { streams, hook: () => useStudioRun(nbId) };
}

test("a superseded run never changes the status of the new one", async () => {
  const { streams, hook } = await setup();
  const first = hook().start("summary", "Tóm tắt", null, null);
  streams[0].send({ type: "start", model_label: "A", parts: 1 });
  await tick();
  assert.equal(hook().run.modelLabel, "A");

  const second = hook().start("custom", "Mẫu", null, null);
  streams[0].send({ type: "done", note_id: "old" });
  await first;
  await tick();
  assert.equal(hook().run.title, "Mẫu");
  assert.equal(hook().run.status, "running");
  assert.equal(hook().run.noteId, null);
  assert.equal(hook().busy, true);

  streams[1].send({ type: "done", note_id: "new" });
  streams[1].send(null);
  await second;
  assert.equal(hook().run.status, "done");
  assert.equal(hook().run.noteId, "new");
});

test("stopping the current run still shows it as stopped", async () => {
  const { streams, hook } = await setup();
  const run = hook().start("summary", "Tóm tắt", null, null);
  streams[0].send({ type: "start", model_label: "A", parts: 1 });
  await tick();
  hook().stop();
  await run;
  assert.equal(hook().run.status, "stopped");
  assert.equal(hook().busy, false);
});
