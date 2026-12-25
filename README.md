# Ombre web wallet

Ombre's browser wallet, in two parts:

- the wallet page (`site/`), a static web page with a whole wallet in it: it makes or restores the wallet, scans the
  chain, receives and sends, all in the visitor's browser;
- the library below it: [monero-ts](https://github.com/woodser/monero-ts) v0.11.23 by woodser, ported to Ombre 2.0.0
  "Phoenix". Its WebAssembly wallet is compiled from Ombre's own core source (wallet2 and everything it uses), so it
  follows Ombre's rules, addresses and amounts, and it runs in browsers and in Node.js.

## The wallet page

- It sends to one receiver or to several, with a choice of fees; it shows and scans QR codes, and it writes and reads
  the `ombre:` payment links of Ombre's other wallets. A wallet can have several accounts. The history takes notes, can
  be searched, and goes into a table (CSV) with exact amounts.
- The keys are made in the browser, by its own random generator, and stay there. The browser stores the wallet as
  Ombre's own two wallet files, encrypted with the password, and Ombre's other wallets can open them.
- A wallet comes back from its 25 words, from a backup or wallet files, or from its address and both private keys, such
  as those that `utils/ombre/legacy.py`, in Ombre's sources, makes of the words of an old wallet.
- With the address and the private view key alone, or from a file of such a wallet, a wallet can only watch. It sees
  what comes in, and learns what was paid out from the key images of the wallet that can spend. The page saves and reads
  them as `ombre-wallet-cli` does (`export_key_images`, `import_key_images`), and saves the list of coins for a wallet
  that is never online (`import_outputs`).
- It makes and checks the proofs of Ombre's other wallets: that a payment was made, who made it, what a wallet has, and
  who signed a message. The page hands a proof on in one text, with everything that it takes to check it
  (`site/src/evidence.ts`).
- The wallet runs in a web worker (`site/src/worker.ts`). Locking the wallet ends the worker, and with it the memory
  that held the keys. The page (`site/src/app.ts` and its neighbours) only shows what the worker tells it. It has no
  dependencies: about 80 KB of script, no framework, and no HTML made of strings.
- The page talks to the site's own nodes and to nobody else. Its headers forbid everything else to the browser: scripts
  from other places or in the page itself, `eval`, frames, and connections to any other host. People can add nodes of
  their own. For them, a second copy of the worker runs, `free-worker.js`, and only its header allows other nodes.
- It reads QR codes with the browser's own reader. Where there is none, or where it fails or finds nothing, a second
  worker does that, `reader.js`, with the package [qr](https://github.com/paulmillr/qr) in it; its header lets it ask
  nobody anything.
- The page can be put on a phone's home screen. It has no service worker on purpose: that could keep an old version of a
  wallet alive.
- The worker leaves out the browser stand-ins for Node.js's crypto, files and http that monero-ts's worker has. The
  wallet does not use them, and several of their packages have published advisories (`npm audit`).

To try it on your computer with play money, after building (below):

```bash
python3.15 tests/ombre/run-tests.py --ombre ~/ombre chain
python3.15 tests/ombre/try-site.py --ombre ~/ombre
```

`try-site.py` starts a private testnet, serves the page at <http://127.0.0.1:8080>, and prints the 25 words of two
test wallets that own coins there. [docs/HOSTING.md](docs/HOSTING.md) says how to put the page on Cloudflare and a node
behind it. `bin/make_site.mjs` makes the site, its headers and the settings of both hosts from one file, and
`bin/check_site.py` compares a hosted site with it.

A backup of a wallet is one file, `<name>.ombre`: JSON around the wallet's own files, which are encrypted already. The
page adds no encryption of its own, so what is in it opens in Ombre's other wallets. `site/src/backup.ts` describes the
format, and `bin/unpack_backup.py` takes the files out:

```bash
python3.15 bin/unpack_backup.py My-wallet.ombre
ombre-wallet-cli --wallet-file My-wallet
```

The page does not take the words of old-chain wallets, which `legacy.py` turns into keys, and it does not open multisig
wallets.

## How the library differs from monero-ts

- The WebAssembly is compiled from an Ombre source folder named by `OMBRE_DIR` (core commit 3.19 or later), built
  natively once, since the wallet takes its translations header from that build. There is no Monero submodule.
- The wallet's error messages name Ombre's source files by their place in Ombre's folder, not in the folder of the
  machine that built it.
- When a node refuses a transaction, `relayTxs` says why; monero-ts says only `Failed to commit tx`.
- A payment can be locked until a time, and wallet2 may then have to ask the node for the time before it can tell what
  is unlocked. `getUnlockedBalance`, `getAccounts`, `getAccount` and `getSubaddresses` wait for that answer; in
  monero-ts they fail with `replace is not a function`.
- Payment links (`getPaymentUri`, `parsePaymentUri`) start with `ombre:`, as in Ombre's other wallets; monero-ts writes
  and reads `monero:`.
- Labels and notes can hold any text. In monero-ts, one with a colon and a long number in it, such as
  `"Rent": 1234567890123456`, makes the wallet's answers unreadable from then on.
- A payment that waits for a block, or that failed, has the time at which the wallet made it or first saw it
  (`getReceivedTimestamp`); monero-ts leaves that time out.
- A request of `HttpClient` can have a function `onProgress`, which is called when a part of the answer arrives.
- `exportKeyImagesFile` and `importKeyImagesFile` write and read the file of `ombre-wallet-cli`'s `export_key_images`.
  `importKeyImages`, which monero-ts has, shows the node all key images at once, and leaves payments between the
  wallet's own accounts wrong in the history. `importKeyImagesFile` asks nobody: the wallet scans the chain again with
  the next `sync`, and finds everything itself. `getWatchOnlyKeysFile` gives the keys file of a copy that can only
  watch. These three are not there for wallets that run in the library's own web worker.
- `exportOutputs` fails if something is wrong; in monero-ts it returns the message as if it were the outputs. `getSeed`
  gives English words for a wallet whose files name no language, such as one of `ombre-wallet-rpc`'s
  `generate_from_keys`; in monero-ts it fails.
- Ombre's `crypto.cpp` is compiled with `NDEBUG`, as in Ombre's own programs. Without that, an `assert` in it ended the
  whole WebAssembly program when somebody checked a proof or a transaction key that has a wrong key in it.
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
first time), then the WebAssembly wallet, the browser worker and the Node.js files, and bundles the wallet page. It
writes `dist/`, and `build/site-parts` for `bin/make_site.mjs`:

- `dist/monero.js`: the WebAssembly wallet, inlined and compressed;
- `dist/monero.worker.js`: the web worker that browsers run it in;
- `dist/index.js` and `dist/src/`: the library for Node.js and for bundlers;
- `build/site-parts/app.js`, `worker.js` and `reader.js`: the wallet page, its worker and its reader of QR codes.
  `npm run build_site` makes only these.

## Using the library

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

`chain` builds a private testnet once, in `build/testnet-chain`: block 1 with the testnet claims. `checks` runs four
scripts, each with `ombred` and `ombre-wallet-rpc` on a copy of that chain. Logs are in `build/logs`.

- `tests/ombre/commit-4.8-check.py` uses wallets from keys, wallets that can only watch, key images, proofs and signed
  messages. Whatever the page makes, `ombre-wallet-rpc` or `ombre-wallet-cli` reads, and the other way round.
- `tests/ombre/commit-4.7-check.py` uses what makes the page easier every day: nodes of one's own, settings, backup
  files, notes, search and the CSV table, accounts, payment links, QR codes with a camera that shows them, several
  receivers, and scanning again. It reads the page's QR codes with a decoder of its own.
- `tests/ombre/commit-4.6-check.py` uses the wallet page in a headless Chromium as a person does, under the headers
  that the site will have: a new wallet and its 25 words, payments in both directions, locking, files, restoring, and
  nodes that fail. It works out the expected keys, addresses and words itself, and `ombre-wallet-rpc` proves the
  payments.
- `tests/ombre/commit-4.5-check.py` drives the library in Node.js with `tests/ombre/wallet-check.cjs`: keys, addresses
  and seeds of all three networks, amounts, syncing, the block 1 claim, transactions to and from Ombre's own wallet, and
  saving and reopening the wallet. Then it runs the same wallet in Chromium, through monero-ts's web worker.

## License

monero-ts and monero-cpp are MIT licensed (`LICENSE.txt`, `external/monero-cpp/LICENSE.txt`), and so is the wallet page.
The WebAssembly also contains Ombre's core (BSD 3-Clause, from Monero), Boost (Boost Software License) and parts of
libsodium (ISC). OpenSSL is built for its headers only, and nothing of it is in the WebAssembly. The reader of QR codes
is the package qr (MIT or Apache 2.0). The page's fonts are Atkinson Hyperlegible Next and Mono (SIL Open Font License).
`site/licenses.txt` has the texts, and every site serves them with those of the npm packages in it, as `/licenses.txt`.
