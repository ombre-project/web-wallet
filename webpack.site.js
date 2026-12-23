"use strict";

// Bundles the wallet page of site/ into build/site-parts, for bin/make_site.mjs:
//   app.js        the page; it holds nothing of the library or of node_modules
//   worker.js     the wallet, which the page runs in a worker: site/src/worker.ts, the library and its WebAssembly
//   reader.js     reads QR codes in the camera's pictures, in a worker of its own: site/src/reader.ts and the package qr
//   packages.txt  the npm packages in worker.js, with their licences
//   notices.txt   the copyright notices inside their code, which the bundle leaves out
//   packages-reader.txt and notices-reader.txt, the same for reader.js
//   version.txt   the commit that all of them are made from
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const { sources } = require("webpack");
const TerserPlugin = require("terser-webpack-plugin");
const configBase = require("./webpack.base.js");

const output = path.resolve(__dirname, "build/site-parts");

function version() {
  const git = (...args) => execFileSync("git", args, { cwd: __dirname, encoding: "utf8" }).trim();
  try {
    return (
      git("rev-parse", "--short=10", "HEAD") +
      (git("status", "--porcelain", "--untracked-files=no") ? " with changes" : "")
    );
  } catch {
    return "unknown";
  }
}

class WriteVersion {
  apply(compiler) {
    compiler.hooks.thisCompilation.tap("WriteVersion", (compilation) => {
      compilation.hooks.processAssets.tap("WriteVersion", () =>
        compilation.emitAsset("version.txt", new sources.RawSource(version() + "\n")),
      );
    });
  }
}

class WritePackages {
  constructor(file) {
    this.file = file;
  }
  apply(compiler) {
    compiler.hooks.compilation.tap("WritePackages", (compilation) => {
      compilation.hooks.processAssets.tap("WritePackages", () => {
        const folders = new Set();
        for (const module of compilation.modules) {
          for (const { resource = "" } of module.modules ?? [module]) {
            const folder = /^.*[\\/]node_modules[\\/](?:@[^\\/]+[\\/])?[^\\/]+(?=[\\/])/.exec(resource);
            if (folder) folders.add(folder[0]);
          }
        }
        const texts = new Map();
        for (const folder of folders) {
          const about = JSON.parse(fs.readFileSync(path.join(folder, "package.json"), "utf8"));
          const file = fs.readdirSync(folder).find((name) => /^(licen[cs]e|copying)/i.test(name));
          const text = file
            ? fs.readFileSync(path.join(folder, file), "utf8").trim()
            : `(the package has no licence file; its package.json says ${about.license})`;
          texts.set(`${about.name} ${about.version}, ${about.license}`, text);
        }
        const all = [...texts]
          .sort(([a], [b]) => (a < b ? -1 : 1))
          .map(([name, text]) => `${"-".repeat(100)}\n${name}\n\n${text}\n`)
          .join("\n");
        compilation.emitAsset(this.file, new sources.RawSource(all));
      });
    });
  }
}

/** Terser, webpack's own minimizer; it writes the copyright notices that it finds into `notices`. */
const minimizer = (notices) =>
  new TerserPlugin({
    terserOptions: { compress: { passes: 2 } },
    extractComments: { filename: notices, banner: "The licences of what is in here: /licenses.txt" },
  });

const page = {
  name: "Ombre's wallet page",
  mode: "production",
  context: __dirname,
  entry: "./site/src/app.ts",
  output: { path: output, filename: "app.js", compareBeforeEmit: false },
  module: {
    rules: [
      { test: /\.ts$/, loader: "ts-loader", options: { configFile: path.resolve(__dirname, "site/tsconfig.json") } },
    ],
  },
  resolve: { extensions: [".ts"], modules: [] },
  plugins: [new WriteVersion()],
};

const reader = {
  ...page,
  name: "Ombre's QR code reader",
  entry: "./site/src/reader.ts",
  output: { path: output, filename: "reader.js", compareBeforeEmit: false },
  resolve: { extensions: [".ts", ".js"], modules: ["node_modules"] },
  plugins: [new WritePackages("packages-reader.txt")],
  optimization: { minimizer: [minimizer("notices-reader.txt")] },
};

// The library's own settings, without the browser stand-ins for Node.js's crypto, fs, http and https: the wallet's
// cryptography and random numbers are in its WebAssembly and the browser, it has no files here, and those stand-ins
// bring some sixty packages, several of them with published advisories.
const libraryRules = configBase.module.rules.map((rule) =>
  rule.loader === "ts-loader"
    ? {
        ...rule,
        options: { configFile: path.resolve(__dirname, "tsconfig.json"), compilerOptions: { declaration: false } },
      }
    : rule,
);
const noAgents = path.resolve(__dirname, "site/src/no-agents.js");

const worker = Object.assign({}, configBase, {
  name: "Ombre's wallet worker",
  entry: "./site/src/worker.ts",
  output: { path: output, filename: "worker.js", compareBeforeEmit: false },
  module: { rules: libraryRules },
  resolve: { ...configBase.resolve, alias: { fs: false, crypto: false, http: noAgents, https: noAgents } },
  plugins: [...configBase.plugins, new WritePackages("packages.txt")],
  optimization: { minimizer: [minimizer("notices.txt")] },
  devtool: false,
  performance: { hints: false },
});

module.exports = [page, reader, worker];
