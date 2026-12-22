# Ombre web wallet library

The wallet library of Ombre's browser wallet: [monero-ts](https://github.com/woodser/monero-ts) v0.11.23 by woodser,
ported to Ombre 2.0.0 "Phoenix". Its WebAssembly wallet is compiled from Ombre's own core source (wallet2 and
everything it uses), so it follows Ombre's rules, addresses and amounts, and it runs in browsers and in Node.js. The
browser wallet's front end is built on it.

## How it differs from monero-ts

- The WebAssembly is compiled from an Ombre source folder named by `OMBRE_DIR` (core commit 3.15 or later), built
  natively once, since the wallet takes its translations header from that build. There is no Monero submodule.
- monero-cpp (woodser/monero-cpp `d04eaa63`) is a plain folder, `external/monero-cpp`; the repository has no
  submodules.
- 1 OMB is 10^9 atomic units. `MoneroUtils.AU_PER_XMR` is 10^9, and `MoneroUtils.xmrToAtomicUnits` and
  `atomicUnitsToXmr` convert OMB with 9 decimals: the API keeps monero-ts's names. `getVersion()` returns
  `0.11.23-ombre.1`.
- The daemon client keeps amounts above 2^53 atomic units (9,007,199.254740992 OMB) exact when it reads the JSON of
  blocks and transactions; monero-ts parsed it with plain JSON numbers. Block 1's claims are visible amounts and can
  be that large.
- `unbound.h`, which `util.cpp` includes, comes from the build machine's libunbound-dev.
- The runtime dependencies in `package-lock.json` are at versions that had no published advisories when this
  library was ported (`npm audit --omit=dev` found none); the build tools keep monero-ts's versions.
- `dist/` is built by `bin/build_all.sh` and is not kept in git.
- The checks are in `tests/ombre`: they run the WebAssembly wallet against a private Ombre testnet. monero-ts's own
  tests in `src/test` need monerod and are not run.

## Building

Needs emsdk 3.1.66, Node.js 20 or newer with npm, cmake, make, perl, python3, git, libunbound-dev, and an Ombre
source folder whose programs are built. emsdk puts the Node.js and npm that it installs on `PATH` only when no other
`node` is there; with a system Node.js, the build runs that one and needs its npm (Debian: `apt install nodejs npm`).

```bash
git clone https://github.com/emscripten-core/emsdk.git ~/emsdk
~/emsdk/emsdk install 3.1.66
~/emsdk/emsdk activate 3.1.66
source ~/emsdk/emsdk_env.sh
export OMBRE_DIR=~/ombre
./bin/build_all.sh
```

`build_all.sh` runs `npm ci`, builds Boost 1.83.0 and OpenSSL 1.1.1q for WebAssembly (it downloads their sources the
first time), then the WebAssembly wallet, the browser worker and the Node.js files. It writes `dist/`:

- `dist/monero.js`: the WebAssembly wallet, inlined and compressed;
- `dist/monero.worker.js`: the web worker that browsers run it in;
- `dist/index.js` and `dist/src/`: the library for Node.js and for bundlers.

## Using it

```js
const ombre = require("./dist/index.js");

async function main() {
  const wallet = await ombre.createWalletFull({
    networkType: ombre.MoneroNetworkType.MAINNET,
    password: "a strong password",
    server: { uri: "http://127.0.0.1:19744" }
  });
  await wallet.sync();
  const au = await wallet.getBalance();            // a bigint of atomic units; 1 OMB is 10^9
  const omb = `${au / 10n ** 9n}.${(au % 10n ** 9n).toString().padStart(9, "0")}`;
  console.log(await wallet.getPrimaryAddress(), omb, "OMB");
  await wallet.close();
  await ombre.shutdown();                          // ends the web worker, so that Node.js can exit
}

main();
```

Amounts are bigints of atomic units everywhere in the API. `MoneroUtils.atomicUnitsToXmr` returns a JavaScript
number, which holds every 9-decimal amount only below 8,388,608 OMB (2^23); show amounts from the bigint, as above.
`MoneroUtils.xmrToAtomicUnits` is exact up to the whole supply when it is given a string.

Ombre's RPC ports are 19744 (mainnet), 29744 (testnet) and 39744 (stagenet). In a browser, the library runs the
wallet in a web worker that it loads from `/monero.worker.js`, at the site's root, unless
`LibraryUtils.setWorkerDistPath` names another path. The WebAssembly is single-threaded, so the site needs no
cross-origin isolation (no COOP or COEP headers). A page can reach a node only if the node allows the page's origin,
as in `ombred --rpc-access-control-origins https://wallet.example.org`, and browsers block plain-HTTP nodes from
pages served over HTTPS.

The API reference is monero-ts's: <https://woodser.github.io/monero-ts/typedocs/>. Its method names say XMR; the
amounts are OMB.

## Checks

Run from this folder, with the Ombre source folder whose programs are built, Node.js 20 or newer and Chromium:

```bash
python3.15 tests/ombre/run-tests.py selftest
python3.15 tests/ombre/run-tests.py --ombre ~/ombre chain
python3.15 tests/ombre/run-tests.py --ombre ~/ombre checks
```

`chain` builds a private testnet once, in `build/testnet-chain`: block 1 with the testnet claims. `checks` runs
`tests/ombre/commit-4.5-check.py`, which starts `ombred` on a copy of that chain and drives the WebAssembly wallet in
Node.js with `tests/ombre/wallet-check.cjs`: keys, addresses and seeds of all three networks, amounts, syncing, the
block 1 claim, transactions to and from Ombre's own wallet, and saving and reopening the wallet. Then it bundles
`tests/ombre/browser-check.js` with webpack and runs the same wallet in a headless Chromium, through the browser's web
worker and CORS, on a page without cross-origin isolation. Logs are in `build/logs`.

## License

monero-ts and monero-cpp are MIT licensed (`LICENSE.txt`, `external/monero-cpp/LICENSE.txt`). The WebAssembly also
contains Ombre's core (BSD 3-Clause, from Monero), Boost (Boost Software License) and parts of libsodium (ISC).
