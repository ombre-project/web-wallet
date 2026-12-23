/**
 * The wallet worker of Ombre's wallet page: one wallet of the library, open in a thread of its own.
 *
 * The page starts a worker before a wallet is opened and ends it when the wallet is locked, which throws away all the
 * memory that held the keys. Nothing here knows how the page looks. The worker answers the page's calls (`calls`,
 * below), follows the chain between them, stores the wallet's encrypted files in this browser, and sends the page every
 * change of `State`.
 *
 * The library runs one request at a time, and a scan of the chain is one long request. So the scan is made of steps:
 * each ends after SLICE ms, when the chain's end is reached, or when the page asks for something.
 */
import GenUtils from "../../src/main/ts/common/GenUtils";
import HttpClient from "../../src/main/ts/common/HttpClient";
import LibraryUtils from "../../src/main/ts/common/LibraryUtils";
import MoneroNetworkType from "../../src/main/ts/daemon/model/MoneroNetworkType";
import MoneroRpcConnection from "../../src/main/ts/common/MoneroRpcConnection";
import MoneroTxWallet from "../../src/main/ts/wallet/model/MoneroTxWallet";
import MoneroUtils from "../../src/main/ts/common/MoneroUtils";
import MoneroWalletConfig from "../../src/main/ts/wallet/model/MoneroWalletConfig";
import MoneroWalletFull from "../../src/main/ts/wallet/MoneroWalletFull";
import MoneroWalletListener from "../../src/main/ts/wallet/model/MoneroWalletListener";
import type { About, Calls, Entry, FromPage, FromWorker, Sent, Setup, State } from "./protocol";
import { holdWallet, Info, readWallet, removeWallet, writeWallet } from "./store";

const SLICE = 30_000; // ms that one step of a long scan may take; the wallet is stored after each
const LOOK = 20_000; // ms between two looks at the chain's end; a block takes a minute
const RETRY = 15_000; // ms before the next try when no node can be used
const STORE = 600_000; // ms after which even an uneventful wallet is stored again
const PATIENCE = 2_000; // ms that a call of the page leaves the node for the answer that a step waits for
const ANSWER = 20_000; // ms that a node has to answer the question whether it can be used
const HANGING = 30_000; // ms between two looks for requests that get no answer: the second one ends them
const NEAR = 10; // blocks that a wallet at the chain's end may be behind for a moment, and still counts as up to date
const SPENDABLE_AGE = 10; // CRYPTONOTE_DEFAULT_TX_SPENDABLE_AGE: blocks before a payment can be spent
const MAX_BLOCK_NUMBER = 500_000_000; // CRYPTONOTE_MAX_BLOCK_NUMBER: a lock time from here on is one of the clock
const BLOCKS_A_DAY = 1440;

/** Something to tell the person in these words. Any other error goes through explain(). */
class Told extends Error {
  constructor(
    text: string,
    readonly about: About = "",
  ) {
    super(text);
  }
}

const scope = self as unknown as {
  postMessage(message: FromWorker): void;
  onmessage: (event: { data: FromPage }) => void;
};

// the WebAssembly looks for these in the worker's global scope, as in the library's own MoneroWebWorker.ts
Object.assign(self, { HttpClient, LibraryUtils, GenUtils });
MoneroUtils.setProxyToWorker(false);

let mute = false; // the wallet cannot ask the node anything now
const request = HttpClient.request.bind(HttpClient);
HttpClient.request = (question) => (mute ? Promise.reject(new Error("The node is not asked now.")) : request(question));

let setup: Setup;
let wallet: MoneroWalletFull | undefined;
let info: Info; // of the wallet in the store
let secret = ""; // the wallet's password, to check it before the words are shown
let release: (() => void) | undefined; // lets another tab open the wallet
let prepared: MoneroTxWallet[] = [];
let state: State;

// ------------------------------------------------------------------------------------------- one thing at a time

let queue: Promise<unknown> = Promise.resolve();

/** Runs `work` alone, after everything that was asked for before it. */
function alone<T>(work: () => Promise<T>): Promise<T> {
  const turn = queue.then(work);
  queue = turn.catch(() => {});
  return turn;
}

let step: { interrupted: boolean; asking: AbortController } | undefined; // the step of the scan that runs now
let wake: (() => void) | undefined; // ends the pause between two steps
let hurry = false; // the next pause is to be left out

/** The wallet's requests that wait for the node's answer now, each as the function that cancels it. */
const waiting = () => Object.values(LibraryUtils.getWasmModule().httpRequestCancels ?? {}) as ((why: string) => void)[];

/** Does `work`, and ends the requests in it that a node leaves without an answer. */
async function impatiently<T>(work: () => Promise<T>): Promise<T> {
  let seen: unknown[] = [];
  const timer = setInterval(() => {
    const now = waiting();
    for (const cancel of now) if (seen.includes(cancel)) cancel("no answer");
    seen = now;
  }, HANGING);
  try {
    return await work();
  } finally {
    clearInterval(timer);
  }
}

/** Runs a call of the page alone, and makes the running step of the scan end soon. */
function between<T>(work: () => Promise<T>): Promise<T> {
  const running = step;
  if (running && wallet) {
    running.interrupted = true;
    const stop = () => wallet!.stopSyncing().catch(() => {}); // ends after the blocks that the wallet has already
    void stop();
    const timer = setInterval(() => {
      if (step !== running) return clearInterval(timer);
      void stop(); // still running: the node is slow or gone, so do not wait for it
      running.asking.abort();
      for (const cancel of waiting()) cancel("interrupted");
    }, PATIENCE);
  }
  return alone(() => impatiently(work));
}

function pause(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(done, ms);
    wake = done;
    function done() {
      clearTimeout(timer);
      wake = undefined;
      resolve();
    }
  });
}

// ------------------------------------------------------------------------------------------- the page's picture

function tell(change: Partial<State>): void {
  Object.assign(state, change);
  scope.postMessage({ state: change });
}

function entry(tx: MoneroTxWallet, height: number, notes: Map<number, string>, own: Set<string>): Entry {
  const incoming = (tx.getIncomingAmount() as bigint | undefined) ?? 0n;
  const outgoing = (tx.getOutgoingAmount() as bigint | undefined) ?? null; // these two are unknown if the wallet does
  const fee = (tx.getFee() as bigint | undefined) ?? null; // not know all the coins that the transaction spent
  const sent = tx.getIsOutgoing() === true,
    received = tx.getIsIncoming() === true;
  const mined = tx.getIsConfirmed() ? Number(tx.getHeight()) : 0;
  const lock = mined ? Number(tx.getUnlockTime() ?? 0n) : 0; // a block, or seconds since 1970
  const unlocks = mined && Math.max(mined + SPENDABLE_AGE, lock < MAX_BLOCK_NUMBER ? lock : 0);
  const to = sent ? (tx.getOutgoingTransfer()?.getDestinations() ?? []) : [];
  // to the account that paid it, a payment is change for wallet2: without destinations, it paid nothing
  const itself = received || (to.length ? to.every((one) => own.has(one.getAddress())) : outgoing === 0n);
  return {
    hash: tx.getHash(),
    kind: sent ? (itself ? "self" : "sent") : !tx.getIsMinerTx() ? "received" : mined === 1 ? "claim" : "mined",
    amount: sent ? outgoing : incoming,
    fee: sent ? fee : 0n,
    height: mined,
    time: Number((mined ? tx.getBlock()?.getTimestamp() : tx.getReceivedTimestamp()) ?? 0),
    unlocks: unlocks > height ? unlocks : 0,
    until: lock >= MAX_BLOCK_NUMBER && lock * 1000 > Date.now() ? lock : 0,
    failed: tx.getIsFailed() === true,
    notes: received
      ? ([
          ...new Set((tx.getIncomingTransfers() ?? []).map((one: any) => notes.get(one.getSubaddressIndex()) ?? "")),
        ].filter(Boolean) as string[])
      : [],
    to: to.map((one) => ({ address: one.getAddress(), amount: one.getAmount() })),
  };
}

/** The transactions of the wallet's first account. The library asks the node for its pool before it lists the payments
 *  that wait there. Without the node, the list is what the wallet itself knows, with the payments that it sent. */
async function transactions(asking: boolean): Promise<MoneroTxWallet[]> {
  const first = { accountIndex: 0 };
  if (asking) return wallet!.getTxs({ transferQuery: first } as any);
  return [...(await wallet!.getTxs({ transferQuery: first, inTxPool: false } as any)), ...(await sentInPool())];
}

/** The transactions of the wallet's first account that pay out and wait in the pool, as far as the wallet knows. */
async function sentInPool(): Promise<MoneroTxWallet[]> {
  const query = { accountIndex: 0, isIncoming: false, txQuery: { inTxPool: true } };
  return (await wallet!.getTransfers(query as any)).map((transfer) => transfer.getTx());
}

/** Whether the pool has a payment of this wallet's coins that the page does not show yet: one whose answer got lost, or
 *  one from another wallet with the same words. The library's listener does not tell of those. */
async function unshown(): Promise<boolean> {
  const shown = new Set(state.history.map((one) => one.hash));
  return (await sentInPool()).some((tx) => !shown.has(tx.getHash()));
}

/** Sends the page what the wallet holds: amounts, addresses and transactions of its first account. Only a step of the
 *  scan may ask the node for something on the way: nobody can wait for a slow node in the middle of a call. */
async function describe(asking = false): Promise<void> {
  mute = !asking; // wallet2 wants to know the time if a coin is locked until some; unanswered, it takes this computer's
  try {
    await tellAll(asking);
  } finally {
    mute = false;
  }
}

async function tellAll(asking: boolean): Promise<void> {
  const w = wallet!;
  const [balance, unlocked, all, height] = [
    await w.getBalance(0),
    await w.getUnlockedBalance(0),
    await w.getBalance(),
    await w.getHeight(),
  ];
  const addresses = (await w.getSubaddresses(0)).map((one) => ({
    index: one.getIndex(),
    address: one.getAddress(),
    label: one.getLabel() ?? "",
  }));
  const notes = new Map(addresses.filter((one) => one.index).map((one) => [one.index, one.label])); // 0 has none of its own
  const own = new Set(addresses.map((one) => one.address));
  const history = (await transactions(asking)).map((tx) => entry(tx, height, notes, own));
  if (!asking) {
    // keep the payments that waited in the pool at the last step
    const listed = new Set(history.map((one) => one.hash));
    history.push(...state.history.filter((one) => !one.height && one.kind === "received" && !listed.has(one.hash)));
  }
  history.sort(
    (a, b) => (b.height || Infinity) - (a.height || Infinity) || b.time - a.time || (a.hash < b.hash ? -1 : 1),
  );
  tell({ balance, unlocked, others: all - balance, addresses, history, height });
}

let stored = 0; // when the wallet was stored last, ms since 1970
let changed = false; // money or addresses changed since then
let removed = false; // from this browser, for good: nothing may store it again

async function store(): Promise<void> {
  if (removed) return;
  const [keys, cache] = (await wallet!.getData()).map((data) => new Uint8Array(data as unknown as Uint8Array));
  try {
    info = { ...info, saved: Date.now() };
    await writeWallet(info, { keys, cache });
    stored = Date.now();
    changed = false;
    if (state.trouble) tell({ trouble: "" });
  } catch (error) {
    tell({
      trouble: `This browser did not store the wallet (${message(error)}). Export its files before you close this page.`,
    });
  }
}

// ------------------------------------------------------------------------------------------- nodes

let current = 0; // the node in use, in setup.nodes
let connected = false; // the wallet has a node that answered
let failures = 0; // steps of the scan that failed one after the other

const host = (node: string) => new URL(node).host;

async function ask(node: string, path: string, body: unknown, signal: AbortSignal): Promise<any> {
  const answer = await fetch(node + path, {
    method: "POST",
    body: JSON.stringify(body),
    signal,
    credentials: "omit",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
  });
  if (!answer.ok) throw new Error(`error ${answer.status}`);
  return answer.json();
}

/** Finds a node that can be used, starting with the one in use, and returns its height. */
async function findNode(stop: AbortSignal): Promise<number> {
  const problems: string[] = [];
  for (let i = 0; i < setup.nodes.length; i++) {
    const at = (current + i) % setup.nodes.length,
      node = setup.nodes[at];
    let about: any;
    try {
      about = (
        await ask(
          node,
          "/json_rpc",
          { jsonrpc: "2.0", id: "0", method: "get_info" },
          AbortSignal.any([stop, AbortSignal.timeout(ANSWER)]),
        )
      ).result;
    } catch (error) {
      if (stop.aborted) throw error;
      problems.push(`${host(node)} does not answer.`);
      continue;
    }
    if (about?.nettype === setup.network) {
      current = at;
      return Number(about.height);
    }
    problems.push(`${host(node)} is not a node of Ombre's ${setup.network}.`);
  }
  throw new Told(problems.join(" "));
}

/** Gives the wallet a node that can be used, and returns the node's height. */
async function connect(stop: AbortSignal): Promise<number> {
  const height = await findNode(stop);
  await wallet!.setDaemonConnection(node(), false);
  connected = true;
  tell({ node: host(setup.nodes[current]) });
  return height;
}

/** Hands a signed transaction to the node.
 *  The node can take the transaction and its answer get lost. So without an answer, a node gets the same transaction
 *  once more: one that has it already says so, and nothing is paid twice. Asking the node whether it has it would not
 *  do: a public node does not show a transaction before it has spread it, which can take a minute. */
async function send(tx: MoneroTxWallet): Promise<Pick<Sent, "problem" | "unsure">> {
  for (const again of [false, true]) {
    try {
      if (again) {
        current = (current + 1) % setup.nodes.length; // the next node, if there is one
        await connect(never());
      }
      await wallet!.relayTxs([tx]);
      return { problem: "", unsure: false };
    } catch (error) {
      // only what the first answer says is certain: whatever comes after a lost one, the first node may have the
      // transaction and spread it
      if (!again && /refused the transaction|daemon is busy/i.test(message(error)))
        return { problem: explain(error).message, unsure: false };
    }
  }
  const problem =
    "The node's answer got lost, so it is not certain whether the payment went out. Wait ten minutes and look at the history before you send it again.";
  return { problem, unsure: true };
}

// ------------------------------------------------------------------------------------------- following the chain

let following = false;

class Listener extends MoneroWalletListener {
  private told = 0;

  async onSyncProgress(height: number, _start: number, end: number): Promise<void> {
    const now = Date.now();
    if (now - this.told < 250 || (state.phase === "ready" && end - height < NEAR)) return;
    this.told = now;
    tell({ phase: "scanning", problem: "", height, target: Math.max(end, height) });
  }
  async onOutputReceived(): Promise<void> {
    changed = true;
  }
  async onOutputSpent(): Promise<void> {
    changed = true;
  }
}

/** One step of the scan. Returns how long to wait before the next one, in ms. */
async function advance(): Promise<number> {
  const w = wallet!;
  const running = (step = { interrupted: false, asking: new AbortController() });
  const before = state.height;
  try {
    if (!connected) {
      if (state.phase !== "offline") tell({ phase: "connecting" });
      const target = await connect(running.asking.signal);
      tell({ phase: "scanning", problem: "", target: Math.max(target, before) });
      if (running.interrupted) return 0;
    }
    const slice = setTimeout(() => {
      if (step === running) w.stopSyncing().catch(() => {});
    }, SLICE);
    try {
      await w.sync();
    } finally {
      clearTimeout(slice);
    }
    const height = await w.getHeight();
    const target = Math.max(await w.getDaemonHeight(), height);
    failures = 0;
    const news = changed || height !== before || state.phase !== "ready" || (await unshown());
    const behind = target - height; // a block can come at any moment, so a wallet that was at the end stays "ready"
    if (behind >= NEAR || (behind > 0 && state.phase !== "ready")) {
      // scan on at once, unless the node itself is behind its network and gives no blocks yet
      const still = height === before && !running.interrupted;
      const stuck = still && behind >= NEAR;
      tell(
        stuck
          ? { phase: "waiting", problem: "The node is still catching up with the network.", height, target }
          : { phase: "scanning", problem: "", height, target },
      );
      if (changed) await describe(true);
      if (height !== before && Date.now() - stored > SLICE / 2) await store();
      return stuck ? RETRY : still ? 1_000 : 0;
    }
    if (news) await describe(true);
    tell({ phase: "ready", problem: "", height, target, checked: Date.now() });
    if (changed || stored === 0 || before < target - 2 || Date.now() - stored > STORE) await store();
    return behind > 0 ? 1_000 : LOOK;
  } catch (error) {
    if (running.interrupted) return 0;
    connected = false;
    if (error instanceof Told) {
      tell({ phase: "offline", problem: error.message });
      return RETRY;
    }
    // the node stopped answering, or answers something wrong: look for one again at once, the next one first, and
    // slow down when that does not help
    const failed = host(setup.nodes[current]);
    current = (current + 1) % setup.nodes.length;
    if (++failures <= setup.nodes.length) {
      tell({ phase: "connecting" });
      return 0;
    }
    tell({ phase: "offline", problem: `${failed}: ${explain(error).message}` });
    return RETRY;
  } finally {
    step = undefined;
  }
}

async function follow(): Promise<void> {
  following = true;
  while (following) {
    hurry = false;
    const wait = await alone(async () => {
      if (!following) return 0;
      // at the chain's end the answers are small, and a node that owes one for long is given up; a scan may have to wait
      // for large ones
      return state.phase === "ready" ? impatiently(advance) : advance();
    });
    if (following && wait && !hurry) await pause(wait);
  }
}

// ------------------------------------------------------------------------------------------- the page's calls

const network = () => MoneroNetworkType.parse(setup.network);
const node = () => new MoneroRpcConnection({ uri: setup.nodes[current] });
const never = () => new AbortController().signal;

/** Does `work`, which makes or opens `wallet`. If something goes wrong, nothing of the wallet stays: it is closed, and
 *  other tabs can open it. */
async function opening<T>(work: () => Promise<T>): Promise<T> {
  try {
    return await work();
  } catch (error) {
    await wallet?.close().catch(() => {});
    wallet = undefined;
    release?.();
    release = undefined;
    throw error;
  }
}

/** Takes the wallet that the library made or opened. */
async function adopt(about: Info, password: string): Promise<void> {
  if (await wallet!.isViewOnly())
    throw new Told("These files hold a view-only wallet, which cannot send. This page opens whole wallets only.");
  if ((await wallet!.getMultisigInfo()).getIsMultisig())
    throw new Told("These files hold a multisig wallet, which this page cannot use.");
  info = about;
  secret = password;
  state = {
    name: about.name,
    phase: "connecting",
    problem: "",
    trouble: "",
    node: "",
    height: 0,
    target: 0,
    checked: 0,
    balance: 0n,
    unlocked: 0n,
    others: 0n,
    addresses: [],
    history: [],
  };
  tell(state);
  await wallet!.addListener(new Listener());
}

const fresh = (name: string): Info => ({
  id: crypto.randomUUID(),
  name,
  network: setup.network,
  created: Date.now(),
  saved: 0,
});

async function hold(id: string): Promise<void> {
  release = await holdWallet(id);
  if (!release) throw new Told("This wallet is open in another tab of this browser. Lock it there first.");
}

/** Shows what the wallet knows already, stores it if it is new, and follows the chain from here on. */
async function begin(): Promise<void> {
  await describe();
  if (!info.saved) await store();
  void follow();
}

const calls: { [K in keyof Calls]: (...given: Parameters<Calls[K]>) => Promise<ReturnType<Calls[K]>> } = {
  async start(given) {
    setup = given;
    await LibraryUtils.loadWasmModule();
  },

  async create(name, password) {
    const height = Math.max(0, (await findNode(never())) - SPENDABLE_AGE);
    return opening(async () => {
      wallet = await MoneroWalletFull.createWallet(
        new MoneroWalletConfig({ networkType: network(), password, server: node(), proxyToWorker: false }),
      );
      await wallet.setRestoreHeight(height); // no payment to a wallet is older than the wallet
      await adopt(fresh(name), password);
      return { words: await wallet.getSeed(), height };
    });
  },

  async keep() {
    if (!release) await hold(info.id);
    await begin();
  },

  async look() {
    hurry = true;
    wake?.();
  },

  async restore(name, password, words, from) {
    const seed = words.trim().split(/\s+/).join(" "); // the wallet takes them in capitals or small letters
    const count = seed === "" ? 0 : seed.split(" ").length;
    if (count !== 25) throw new Told(`A wallet has 25 words. These are ${count}.`);
    if (from.kind === "height") {
      const height = await findNode(never());
      if (from.height >= height) throw new Told(`The chain has ${height} blocks. Choose a block below that.`);
    }
    await opening(async () => {
      wallet = await MoneroWalletFull.createWallet(
        new MoneroWalletConfig({
          networkType: network(),
          password,
          seed,
          restoreHeight: from.kind === "height" ? from.height : 0,
          proxyToWorker: false,
        }),
      );
      if (from.kind === "date") {
        await findNode(never());
        await wallet.setDaemonConnection(node(), false);
        const height = await impatiently(() => wallet!.getHeightByDate(from.year, from.month, from.day));
        await wallet.setRestoreHeight(Math.max(0, height - BLOCKS_A_DAY)); // whatever the time zone
      }
      await adopt(fresh(name), password);
      await hold(info.id);
      await begin();
    });
  },

  async openFiles(name, password, keys, cache, stronger) {
    await opening(async () => {
      wallet = await openFrom(password, keys, cache ?? new Uint8Array(0));
      if (stronger) await wallet.changePassword(password, stronger);
      await adopt(fresh(name), stronger || password);
      await hold(info.id);
      await begin();
    });
  },

  async open(id, password) {
    await opening(async () => {
      await hold(id);
      const found = await readWallet(id);
      if (!found) throw new Told("This browser no longer has this wallet.");
      wallet = await openFrom(password, found.files.keys, found.files.cache);
      await adopt(found.info, password);
      await begin();
    });
  },

  prepare(address, amount) {
    return between(async () => {
      prepared = [];
      if (state.phase !== "ready")
        throw new Told("The wallet has not reached the end of the chain yet. Send when it has.");
      try {
        await MoneroUtils.validateAddress(address, network());
      } catch {
        throw new Told(
          `This is not an address of ${setup.network === "mainnet" ? "Ombre" : `Ombre's ${setup.network}`}. Copy the whole address again.`,
          "address",
        );
      }
      const order = { accountIndex: 0, address, relay: false };
      const txs = await (amount === null
        ? wallet!.sweepUnlocked(order)
        : wallet!.createTxs({ ...order, amount, canSplit: true }));
      if (!txs.length) throw new Told("Nothing in this wallet can be spent right now.");
      let total = 0n,
        fee = 0n;
      for (const tx of txs) {
        total += tx.getOutgoingAmount() as bigint;
        fee += tx.getFee() as bigint;
      }
      if (amount !== null && total !== amount) throw new Error(`the transaction pays ${total}, not ${amount}`);
      prepared = txs;
      return { address, amount: total, fee, count: txs.length };
    });
  },

  commit() {
    return between(async () => {
      const txs = prepared,
        hashes: string[] = [];
      prepared = [];
      if (!txs.length) throw new Told("There is no payment to send. Start it again.");
      let last = { problem: "", unsure: false };
      for (const tx of txs) {
        last = await send(tx);
        if (last.problem) break;
        hashes.push(tx.getHash());
      }
      changed = hurry = true;
      wake?.();
      try {
        await describe();
        await store();
      } catch {
        // what became of the payment is the answer, whatever else goes wrong; the next step of the scan does both again
      }
      return { hashes, ...last };
    });
  },

  async discard() {
    prepared = [];
  },

  newAddress(label) {
    return between(async () => {
      await wallet!.createSubaddress(0, label);
      await describe();
      await store();
    });
  },

  words(password) {
    return between(async () => {
      if (password !== secret) throw new Told("This is not the wallet's password.");
      return { words: await wallet!.getSeed(), height: await wallet!.getRestoreHeight() };
    });
  },

  files() {
    return between(async () => {
      const [keys, cache] = (await wallet!.getData()).map((data) => new Uint8Array(data as unknown as Uint8Array));
      return { keys, cache };
    });
  },

  remove() {
    return between(async () => {
      await removeWallet(info.id);
      removed = true;
      following = false;
    });
  },

  close() {
    following = false;
    return between(store);
  },
};

function openFrom(password: string, keysData: Uint8Array, cacheData: Uint8Array): Promise<MoneroWalletFull> {
  return MoneroWalletFull.openWallet(
    new MoneroWalletConfig({ networkType: network(), password, keysData, cacheData, proxyToWorker: false }),
  );
}

// ------------------------------------------------------------------------------------------- errors, for people

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** The messages of the library and of Ombre's wallet code that people can meet, in words for them. */
const KNOWN: [RegExp, string, About?][] = [
  [/invalid password/i, "This password does not open the wallet."],
  [/invalid mnemonic/i, "These are not the words of a wallet. Compare each one, and their order, with your paper."],
  [
    /not enough unlocked money/i,
    "The wallet holds that much, but not all of it can be spent yet. Wait, or send less.",
    "amount",
  ],
  [/not enough money|tx not possible/i, "The wallet does not hold that much, counting the fee.", "amount"],
  [
    /refused the transaction: double spend/i,
    "The node refused the payment, because its coins are spent already. Another wallet with the same 25 words may have spent them.",
  ],
  [/does not correspond to/i, "These two files do not belong to the same wallet."],
  [/deserialize keys|must load keys|input stream error/i, "These are not the files of a wallet, or they are damaged."],
  [/date is in the future/i, "The chain has no block from that day yet. Choose an earlier one."],
  [
    /reorg exceeds/i,
    "This node's chain differs from the one that the wallet has scanned, by more than 100 blocks. If that lasts, remove the wallet from this browser and restore it from its 25 words.",
  ],
  [/no unlocked balance/i, "Nothing in this wallet can be spent right now."],
  [
    /not enough outputs to use/i,
    "The chain is too young: it does not have enough coins to hide this payment among. Try again when it has grown.",
  ],
  [
    /no connection to daemon|not connected to daemon|daemon is busy|failed to get/i,
    "The node does not answer as it should.",
  ],
];

function explain(error: unknown): Told {
  if (error instanceof Told) return error;
  const text = message(error);
  const known = KNOWN.find(([pattern]) => pattern.test(text));
  return known ? new Told(known[1], known[2]) : new Told(text);
}

scope.onmessage = async ({ data: { id, call, args } }) => {
  try {
    const answer = await (calls[call] as (...given: unknown[]) => Promise<unknown>)(...args);
    scope.postMessage({ id, answer });
  } catch (error) {
    const told = explain(error);
    scope.postMessage({ id, problem: told.message, about: told.about });
  }
};
