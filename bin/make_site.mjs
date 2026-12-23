#!/usr/bin/env node
// Makes the wallet's site from the page's bundles (npm run build_site) and a settings file. Needs only Node.js.
//
//   node bin/make_site.mjs <settings.json> [output folder, default build/site]
//
// The settings, as in site/config.example.json:
//   network   mainnet, testnet or stagenet
//   site      the address that the site will have, such as https://wallet.example.org
//   nodes     the addresses of the nodes that the page uses, in order; it takes the next one when one does not answer
//   explorer  the address of a block explorer to link transactions to, or ""
//
// The output folder gets the site: every file that is served, _headers, which holds the security headers and which
// Cloudflare applies, and SHA256SUMS. Next to it, <output folder>-hosting gets what the hosts need, made from the same
// settings: wrangler.jsonc for Cloudflare, and for every node an nginx and an ombred configuration. docs/HOSTING.md
// says what to do with them. An address on this computer (http://127.0.0.1:...) makes a site to try here only.
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PARTS = path.join(ROOT, "build/site-parts");
const RESTRICTED_PORT = { mainnet: 19749, testnet: 29749, stagenet: 39749 }; // of ombred, for the public
const COMPATIBILITY_DATE = "2026-12-01"; // of Cloudflare's runtime
const HEADER_LIMIT = 2000; // of a line in _headers

let output, building; // the site's folder, and the one that it is made in until it is complete
const fail = (text) => {
  console.error(`make_site: ${text}`);
  if (building) fs.rmSync(building, { recursive: true, force: true });
  process.exit(1);
};
const read = (file) => fs.readFileSync(path.join(ROOT, file));
const hash = (data, encoding, kind = "sha256") => createHash(kind).update(data).digest(encoding);

// ------------------------------------------------------------------------------------------- the settings

const [settingsFile, outputFolder = path.join(ROOT, "build/site")] = process.argv.slice(2);
if (!settingsFile) fail("name a settings file, such as a copy of site/config.example.json");
const TEXTS = ["packages.txt", "packages-reader.txt", "notices.txt", "notices-reader.txt"];
for (const part of ["app.js", "worker.js", "reader.js", "version.txt", ...TEXTS]) {
  if (!fs.existsSync(path.join(PARTS, part)))
    fail("the page's bundles are not built: run npm run build_site (bin/build_all.sh does it too)");
}

let settings;
try {
  settings = JSON.parse(fs.readFileSync(settingsFile, "utf8"));
} catch (error) {
  fail(`${settingsFile}: ${error.message}`);
}
const KEYS = ["network", "site", "nodes", "explorer"];
for (const key of Object.keys(settings))
  if (!KEYS.includes(key)) fail(`${settingsFile} has a setting that does not exist: ${key}`);
if (!Object.hasOwn(RESTRICTED_PORT, settings.network))
  fail(`"network" must be mainnet, testnet or stagenet, not ${JSON.stringify(settings.network)}`);

const isLocal = (url) => ["127.0.0.1", "localhost"].includes(url.hostname);

/** An address without a path, as browsers write origins: they compare it letter by letter. */
function origin(value, what) {
  let url;
  try {
    url = new URL(value);
  } catch {
    fail(`${what} is not an address: ${JSON.stringify(value)}`);
  }
  if (url.origin !== value) fail(`${what} must be written ${url.origin}, not ${value}`);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && isLocal(url)))
    fail(`${what} must start with https://, not ${value}`);
  return url;
}

const site = origin(settings.site, '"site"');
if (!Array.isArray(settings.nodes) || !settings.nodes.length) fail('"nodes" must be a list with one address at least');
const nodes = settings.nodes.map((node) => origin(node, "a node's address"));
if (new Set(settings.nodes).size !== nodes.length) fail("a node is in the list twice");
if (!isLocal(site)) {
  for (const node of nodes)
    if (isLocal(node))
      fail(`visitors of ${site.origin} cannot reach ${node.origin}: it is an address of their own computer`);
  if (new Set(nodes.map((node) => node.hostname)).size !== nodes.length)
    fail("two nodes have the same host name; each needs one of its own");
}
const explorer = settings.explorer ? origin(settings.explorer, '"explorer"').origin : "";

// ------------------------------------------------------------------------------------------- the site

output = path.resolve(outputFolder);
const hosting = `${output}-hosting`;
for (const [folder, mark] of [
  [output, "SHA256SUMS"],
  [hosting, ".made"],
]) {
  if (fs.existsSync(folder) && fs.readdirSync(folder).length && !fs.existsSync(path.join(folder, mark))) {
    fail(`${folder} holds something else than a site of this program; choose another folder`);
  }
}
building = `${output}.new`;
fs.rmSync(building, { recursive: true, force: true });
const written = new Map();
function write(file, data) {
  fs.mkdirSync(path.dirname(path.join(building, file)), { recursive: true });
  fs.writeFileSync(path.join(building, file), data);
  written.set(file, hash(data, "hex"));
}
/** Writes a file under a name that changes with what it holds, so that browsers can keep it for good. */
function asset(name, data) {
  const { name: stem, ext } = path.parse(name);
  const file = `assets/${stem}.${hash(data, "hex").slice(0, 16)}${ext}`;
  write(file, data);
  return `/${file}`;
}
/** Fills in the {{NAMES}} of a template, all of them and no others. */
function fill(file, values) {
  const left = new Set(Object.keys(values));
  const text = read(file)
    .toString()
    .replace(/\{\{([A-Z_]+)\}\}/g, (_, name) => {
      if (!(name in values)) fail(`${file} asks for ${name}`);
      left.delete(name);
      return values[name].replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
    });
  if (left.size) fail(`${file} does not use ${[...left].join(", ")}`);
  return text;
}
const integrity = (data) => `sha384-${hash(data, "base64", "sha384")}`;

const FONTS = "node_modules/@fontsource";
const style = Buffer.from(
  fill("site/style.css", {
    TEXT: asset(
      "text.woff2",
      read(`${FONTS}/atkinson-hyperlegible-next/files/atkinson-hyperlegible-next-latin-400-normal.woff2`),
    ),
    STRONG: asset(
      "strong.woff2",
      read(`${FONTS}/atkinson-hyperlegible-next/files/atkinson-hyperlegible-next-latin-600-normal.woff2`),
    ),
    CODE: asset(
      "code.woff2",
      read(`${FONTS}/atkinson-hyperlegible-mono/files/atkinson-hyperlegible-mono-latin-400-normal.woff2`),
    ),
  }),
);
const part = (name) => fs.readFileSync(path.join(PARTS, name));
const app = part("app.js"),
  worker = asset("worker.js", part("worker.js")),
  freeWorker = asset("free-worker.js", part("worker.js")), // the same program, with another header: see below
  reader = asset("reader.js", part("reader.js")),
  version = part("version.txt").toString().trim();

write(
  "index.html",
  fill("site/index.html", {
    NETWORK: settings.network,
    SITE: site.origin,
    NODES: nodes.map((node) => node.origin).join(" "),
    EXPLORER: explorer,
    VERSION: version,
    STYLE: asset("style.css", style),
    STYLE_HASH: integrity(style),
    APP: asset("app.js", app),
    APP_HASH: integrity(app),
    WORKER: worker,
    FREE_WORKER: freeWorker,
    READER: reader,
  }),
);
write("favicon.svg", read("site/favicon.svg"));
const [packages, packagesReader, ...notices] = TEXTS.map(part);
const heading = `${"-".repeat(100)}\nCopyright notices inside the code of these packages\n`;
write("licenses.txt", [read("site/licenses.txt"), packages, packagesReader, heading, ...notices].join("\n"));

/** The page's icon as a PNG file for a phone's home screen: the bars of favicon.svg on the page's own colour, small enough
 *  for the round and the drop-shaped masks that phones cut icons with. The pixels are not compressed, so that every version
 *  of Node.js writes the same file. */
function icon(size) {
  const colours = [
    "f6f8f7",
    ...read("site/favicon.svg")
      .toString()
      .match(/(?<=fill="#)[0-9a-f]{6}/g),
  ];
  const bar = Math.round(size * 0.121),
    gap = Math.round(size * 0.02),
    side = colours.length * (bar + gap) - bar - 2 * gap,
    edge = (size - side) >> 1;
  const colour = (x, y) => {
    const [across, down] = [x - edge, y - edge];
    const inside = across >= 0 && across < side && down >= 0 && down < side && across % (bar + gap) < bar;
    return inside ? 1 + Math.floor(across / (bar + gap)) : 0;
  };
  const rows = Buffer.concat(
    Array.from({ length: size }, (_, y) =>
      Buffer.from([0, ...Array.from({ length: size / 2 }, (_, i) => (colour(2 * i, y) << 4) | colour(2 * i + 1, y))]),
    ),
  );
  const crc = (data) => {
    let rest = ~0;
    for (const byte of data) {
      rest ^= byte;
      for (let i = 0; i < 8; i++) rest = (rest >>> 1) ^ (rest & 1 ? 0xedb88320 : 0);
    }
    return ~rest >>> 0;
  };
  const number = (value, bytes = 4) => Buffer.from(value.toString(16).padStart(2 * bytes, "0"), "hex");
  const chunk = (kind, data) => {
    const body = Buffer.concat([Buffer.from(kind), data]);
    return Buffer.concat([number(data.length), body, number(crc(body))]);
  };
  const blocks = [];
  for (let at = 0; at < rows.length; at += 0xffff) {
    const block = rows.subarray(at, at + 0xffff),
      length = Buffer.alloc(4);
    length.writeUInt16LE(block.length, 0);
    length.writeUInt16LE(0xffff - block.length, 2);
    blocks.push(Buffer.from([at + 0xffff >= rows.length ? 1 : 0]), length, block);
  }
  let [a, b] = [1, 0]; // Adler-32
  for (const byte of rows) [a, b] = [(a + byte) % 65521, (a + b + byte) % 65521];
  return Buffer.concat([
    Buffer.from("\x89PNG\r\n\x1a\n", "latin1"),
    chunk("IHDR", Buffer.concat([number(size), number(size), Buffer.from([4, 3, 0, 0, 0])])), // 4 bits a pixel, by colour table
    chunk("PLTE", Buffer.from(colours.join(""), "hex")),
    chunk("IDAT", Buffer.concat([Buffer.from([0x78, 0x01]), ...blocks, number(b, 2), number(a, 2)])),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

// what browsers need to put the page on a home screen. There is no service worker: it could keep an old version of the
// page alive, and a wallet must be up to date
const icons = [192, 512].map((size) => ({ src: asset(`icon-${size}.png`, icon(size)), sizes: `${size}x${size}` }));
write(
  "manifest.webmanifest",
  JSON.stringify(
    {
      name: `Ombre wallet${settings.network === "mainnet" ? "" : ` (${settings.network})`}`,
      short_name: "Ombre",
      description: "A wallet for Ombre (OMB) that runs in your browser.",
      ...{ id: "/", start_url: "/", scope: "/", display: "standalone", lang: "en" },
      ...{ background_color: "#f6f8f7", theme_color: "#f6f8f7" },
      icons: ["any", "maskable"].flatMap((purpose) => icons.map((one) => ({ ...one, type: "image/png", purpose }))),
    },
    null,
    2,
  ) + "\n",
);

// ------------------------------------------------------------------------------------------- its headers

/** The Content-Security-Policy of a file. A worker follows the one that its own file comes with, not that of the page. */
const policy = (connect) =>
  Object.entries({
    "default-src": "'none'",
    "script-src": "'self' 'wasm-unsafe-eval'", // no inline scripts, no eval; WebAssembly needs the second word
    "worker-src": "'self'",
    "style-src": "'self'",
    "font-src": "'self'",
    "img-src": "'self'",
    "manifest-src": "'self'",
    "connect-src": connect,
    "base-uri": "'none'",
    "form-action": "'none'",
    "frame-ancestors": "'none'",
    "require-trusted-types-for": "'script'",
    "trusted-types": "ombre-worker",
  })
    .map(([name, value]) => `${name} ${value}`)
    .join("; ");
const everywhere = {
  // no-transform keeps Cloudflare from putting its own scripts into the page (Web Analytics does so by default)
  "Cache-Control": "public, max-age=0, must-revalidate, no-transform",
  "Content-Security-Policy": policy(nodes.map((node) => node.origin).join(" ")), // these nodes, and nothing else
  "Cross-Origin-Opener-Policy": "same-origin",
  "Cross-Origin-Resource-Policy": "same-origin",
  "Permissions-Policy": "camera=(self), display-capture=(), geolocation=(), microphone=(), payment=(), usb=()",
  "Referrer-Policy": "no-referrer",
  ...(isLocal(site) ? {} : { "Strict-Transport-Security": "max-age=31536000" }),
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
};
const headers = [
  "/*",
  ...Object.entries(everywhere).map(([name, value]) => `  ${name}: ${value}`),
  "",
  "/assets/*",
  "  ! Cache-Control",
  "  Cache-Control: public, max-age=31536000, immutable",
  "",
  // the wallet program for people who have added nodes of their own: it may ask any node. Browsers allow plain HTTP only
  // for one on the same computer
  freeWorker,
  "  ! Content-Security-Policy",
  `  Content-Security-Policy: ${policy("https: http://127.0.0.1:* http://localhost:*")}`,
  "",
  // the program that sees the camera's pictures may ask nobody
  reader,
  "  ! Content-Security-Policy",
  `  Content-Security-Policy: ${policy("'none'")}`,
  "",
];
for (const line of headers)
  if (line.length > HEADER_LIMIT)
    fail(`a line of _headers has ${line.length} characters, more than Cloudflare's ${HEADER_LIMIT}: name fewer nodes`);
write("_headers", headers.join("\n"));
fs.writeFileSync(
  path.join(building, "SHA256SUMS"),
  [...written]
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([file, sum]) => `${sum}  ${file}\n`)
    .join(""),
);

for (const folder of [output, hosting]) fs.rmSync(folder, { recursive: true, force: true });
fs.renameSync(building, output);
building = undefined;
console.log(
  `${path.relative(process.cwd(), output) || output}: the ${settings.network} wallet for ${site.origin}, version ${version}, ${written.size + 1} files`,
);
if (isLocal(site)) process.exit(0);

// ------------------------------------------------------------------------------------------- what the hosts need

fs.mkdirSync(hosting, { recursive: true });
const give = (file, text) => fs.writeFileSync(path.join(hosting, file), text);
give(".made", "by bin/make_site.mjs\n");
give(
  "wrangler.jsonc",
  `// Cloudflare: "npx wrangler@4 deploy" in this folder puts the site at ${site.origin}. docs/HOSTING.md, step 4.
${JSON.stringify(
  {
    name: `ombre-wallet-${settings.network}`,
    compatibility_date: COMPATIBILITY_DATE,
    workers_dev: false, // only at the address that the nodes answer,
    preview_urls: false, // and no copies at other ones
    routes: [{ pattern: site.host, custom_domain: true }],
    assets: { directory: path.relative(hosting, output) },
  },
  null,
  2,
)}
`,
);
const port = RESTRICTED_PORT[settings.network];
for (const node of nodes) {
  if (isLocal(node)) continue;
  const file = `${node.hostname}${node.port ? `-${node.port}` : ""}.conf`; // one host can have a node for each network
  // nginx keeps such names for all sites of a server together, so each node has its own: a server can have several
  const mark = hash(node.host, "hex").slice(0, 8);
  const certbot = `certbot adds the HTTPS part${node.port ? `; give it --https-port ${node.port}` : ""}.`;
  give(
    `nginx-${file}`,
    `# nginx for the node at ${node.origin}: docs/HOSTING.md, step 3.
# ${certbot}
# Every client gets 20 requests a second and may save up 200; an IPv6 client is its /64 network.
map $binary_remote_addr $ombre_client_${mark} {
    default                     $binary_remote_addr;
    "~(?s)^(?<network>.{8}).{8}$"   $network;
}
limit_req_zone $ombre_client_${mark} zone=ombre_requests_${mark}:10m rate=20r/s;
limit_conn_zone $ombre_client_${mark} zone=ombre_connections_${mark}:10m;

server {
    listen 80;
    listen [::]:80;
    server_name ${node.hostname};
    access_log off;                                 # who asked for which blocks is nobody's business
    location / {
        limit_req zone=ombre_requests_${mark} burst=200 nodelay;
        limit_req_status 429;
        limit_conn ombre_connections_${mark} 20;
        limit_conn_status 429;
        client_max_body_size 1m;
        proxy_pass http://127.0.0.1:${port};
        proxy_read_timeout 300s;
        add_header Access-Control-Max-Age 7200;     # browsers may remember the node's permission to ask it
    }
}
`,
  );
  give(
    `ombred-${file}`,
    `# ombred for the node at ${node.origin}: docs/HOSTING.md, step 2. Only nginx, on the same machine, reaches this port.
${settings.network === "mainnet" ? "" : `${settings.network}=1\n`}rpc-restricted-bind-ip=127.0.0.1
rpc-restricted-bind-port=${port}
rpc-access-control-origins=${site.origin}
# all clients come through nginx, from 127.0.0.1: one that errs must not get the others refused, and nginx counts them
disable-rpc-ban=1
rpc-max-connections-per-private-ip=100
`,
  );
}
console.log(
  `${path.relative(process.cwd(), hosting) || hosting}: ${fs
    .readdirSync(hosting)
    .filter((name) => name !== ".made")
    .join(", ")}`,
);
