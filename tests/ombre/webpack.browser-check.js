"use strict"

// Bundles tests/ombre/browser-check.js and the library for the browser part of commit-4.5-check.py, with the
// library's own browser settings (webpack.base.js), into build/browser-check/bundle.js.
const path = require("path");
const configBase = require("../../webpack.base.js");

module.exports = Object.assign({}, configBase, {
  name: "Ombre browser check",
  entry: "./tests/ombre/browser-check.js",
  output: {
    path: path.resolve(__dirname, "../../build/browser-check"),
    filename: "bundle.js"
  },
  devtool: false,
  performance: { hints: false },
});
