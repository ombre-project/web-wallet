"use strict";
// The browser part of tests/ombre/commit-4.5-check.py: bundled with webpack (tests/ombre/webpack.browser-check.js)
// into build/browser-check/bundle.js, which the check serves beside dist/monero.worker.js and opens in a headless
// Chromium. It reads the check's plan from /plan.json, runs the WebAssembly wallet in the browser's web worker
// against ombred's restricted RPC port (which allows the page's origin), and posts what it saw to /result. Progress
// lines go to /log.
const ombre = require("../../dist/index.js");
const { MoneroNetworkType, MoneroUtils, LibraryUtils } = ombre;

async function post(path, data) {
  await fetch(path, { method: "POST",
                      body: JSON.stringify(data, (key, value) => typeof value === "bigint" ? value.toString() : value) });
}

async function log(text) {
  await post("/log", { text });
}

(async () => {
  const plan = await (await fetch("/plan.json")).json();
  // a page served without COOP/COEP headers is not cross-origin isolated and has no SharedArrayBuffer
  const seen = { user_agent: navigator.userAgent, cross_origin_isolated: self.crossOriginIsolated === true,
                 shared_array_buffer: typeof SharedArrayBuffer !== "undefined" };
  try {
    LibraryUtils.setWorkerDistPath("/monero.worker.js");
    seen.version = ombre.getVersion();
    seen.one_au = MoneroUtils.atomicUnitsToXmr(1n);
    await log("full wallet A in the web worker, restored from keys: sync from block 0");
    const a = await ombre.createWalletFull({ networkType: MoneroNetworkType.TESTNET, password: plan.password,
                                             privateSpendKey: plan.a.spend, restoreHeight: 0,
                                             server: { uri: plan.daemon }, proxyToWorker: true });
    await a.sync();
    seen.primary = await a.getPrimaryAddress();
    seen.height = await a.getHeight();
    seen.balance = await a.getBalance();
    seen.unlocked = await a.getUnlockedBalance();
    await log("A sends to wallet B's subaddress");
    const tx = await a.createTx({ accountIndex: 0, address: plan.b.subaddress, amount: BigInt(plan.amount_browser),
                                  relay: true });
    seen.tx = { hash: tx.getHash(), fee: tx.getFee(), key: tx.getKey(), relayed: tx.getIsRelayed() };
    await a.close();
    seen.done = true;
  } catch (e) {
    seen.error = String(e && e.stack ? e.stack : e);
  }
  await post("/result", seen);
})();
