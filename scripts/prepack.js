#!/usr/bin/env node
/*
 * Chạy tự động trước `npm pack` / `npm publish` (package.json -> scripts.prepack):
 *   1. phiên bản trong package.json phải khớp backend/app/__init__.py (vd. "1.8.0" <-> "1.8");
 *   2. build lại giao diện (frontend/dist) - gói npm dùng bản build sẵn, người dùng không cần build;
 *   3. xoá __pycache__ trong backend/app để không lọt vào gói;
 *   4. bin/rsbook.js xuống dòng kiểu LF: trên Mac / Linux dòng "#!/usr/bin/env node" có \r là không chạy được
 *      (git trên Windows có thể đổi sang CRLF khi checkout).
 */
"use strict";

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { spawnSync } = require("child_process");

const ROOT = path.resolve(__dirname, "..");
const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, "package.json"), "utf8"));
const init = fs.readFileSync(path.join(ROOT, "backend", "app", "__init__.py"), "utf8");
const m = init.match(/__version__\s*=\s*"([^"]+)"/);

function norm(v) {
  const nums = (String(v).split("-")[0].match(/\d+/g) || []).map(Number);
  while (nums.length < 3) nums.push(0);
  return nums.slice(0, 3).join(".");
}

function frontendFingerprint(frontendDir) {
  const hash = crypto.createHash("sha256");
  const roots = ["src", "public", "index.html", "package.json", "package-lock.json", "vite.config.ts", "vite.config.js", "tsconfig.json"];
  const files = [];
  function walk(abs, rel) {
    if (!fs.existsSync(abs)) return;
    const st = fs.statSync(abs);
    if (st.isDirectory()) {
      for (const name of fs.readdirSync(abs).sort()) {
        walk(path.join(abs, name), `${rel}/${name}`);
      }
    } else if (st.isFile()) {
      files.push([rel, abs]);
    }
  }
  for (const r of roots) walk(path.join(frontendDir, r), r);
  files.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  for (const [rel, abs] of files) {
    hash.update(rel);
    hash.update("\0");
    hash.update(fs.readFileSync(abs));
    hash.update("\0");
  }
  return hash.digest("hex");
}

if (!m || norm(m[1]) !== norm(pkg.version)) {
  console.error(`Phiên bản không khớp: package.json ${pkg.version} - backend/app/__init__.py ${m ? m[1] : "?"}`);
  process.exit(1);
}

const citationFile = path.join(ROOT, "CITATION.cff");
if (fs.existsSync(citationFile)) {
  const cff = fs.readFileSync(citationFile, "utf8");
  const cm = cff.match(/^version:\s*"?([^"\r\n]+?)"?\s*$/m);
  if (!cm || norm(cm[1]) !== norm(pkg.version)) {
    console.error(`Phiên bản không khớp: package.json ${pkg.version} - CITATION.cff ${cm ? cm[1] : "?"}`);
    process.exit(1);
  }
}

const serverFile = path.join(ROOT, "server.json");
if (fs.existsSync(serverFile)) {
  const server = JSON.parse(fs.readFileSync(serverFile, "utf8"));
  const badPkg = (server.packages || []).find((p) => p.version !== pkg.version);
  if (server.version !== pkg.version || badPkg) {
    console.error(
      `Phiên bản không khớp: package.json ${pkg.version} - server.json ${badPkg ? badPkg.version : server.version}`,
    );
    process.exit(1);
  }
}

const frontend = path.join(ROOT, "frontend");
const stampFile = path.join(frontend, "dist", ".source-fingerprint");
const currentFp = frontendFingerprint(frontend);
if (fs.existsSync(path.join(frontend, "node_modules"))) {
  // Windows: npm là npm.cmd nên chạy qua shell (một chuỗi lệnh, không truyền mảng tham số).
  const r = process.platform === "win32"
    ? spawnSync("npm run build", { cwd: frontend, stdio: "inherit", shell: true })
    : spawnSync("npm", ["run", "build"], { cwd: frontend, stdio: "inherit" });
  if (r.status !== 0) process.exit(r.status || 1);
  fs.writeFileSync(stampFile, `${currentFp}\n`);
}
if (!fs.existsSync(path.join(frontend, "dist", "index.html"))) {
  console.error("Thiếu frontend/dist: chạy `npm ci` trong thư mục frontend rồi thử lại.");
  process.exit(1);
}
const builtFp = fs.existsSync(stampFile) ? fs.readFileSync(stampFile, "utf8").trim() : "";
if (builtFp !== currentFp) {
  console.error(
    "frontend/dist có thể đã cũ (không khớp mã nguồn frontend). Chạy `npm ci && npm run build` trong thư mục frontend rồi thử lại.",
  );
  process.exit(1);
}

(function clean(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!e.isDirectory()) continue;
    const p = path.join(dir, e.name);
    if (e.name === "__pycache__") fs.rmSync(p, { recursive: true, force: true });
    else clean(p);
  }
})(path.join(ROOT, "backend", "app"));

const cli = path.join(ROOT, "bin", "rsbook.js");
const cliText = fs.readFileSync(cli, "utf8");
if (cliText.includes("\r")) {
  fs.writeFileSync(cli, cliText.replace(/\r\n/g, "\n"));
  console.log("bin/rsbook.js: đã đổi xuống dòng CRLF -> LF (cho Mac / Linux).");
}

console.log(`researchbook ${pkg.version}: sẵn sàng đóng gói.`);
