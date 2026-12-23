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
 *
 * The site has this program twice, under two names with different headers (bin/make_site.mjs): as a rule it may ask the
 * site's own nodes only. The other one may ask any node, and runs when the person has added nodes of their own.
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
import type { About, Account, Calls, Entry, FromPage, FromWorker, Sent, Setup, State } from "./protocol";
import { RECEIVERS, SPEEDS, SPENDABLE_AGE } from "./protocol";
import { Files, holdWallet, Info, readWallet, removeWallet, writeWallet } from "./store";

const SLICE = 30_000; // ms that one step of a long scan may take; the wallet is stored after each
const LOOK = 20_000; // ms between two looks at the chain's end; a block takes a minute
const RETRY = 15_000; // ms before the next try when no node can be used
const STORE = 600_000; // ms after which even an uneventful wallet is stored again
const PATIENCE = 2_000; // ms that a call of the page leaves the node for the answer that a step waits for
const ANSWER = 20_000; // ms that a node has to answer the question whether it can be used
const HANGING = 30_000; // ms between two looks for requests that get no answer: the second one ends the silent ones
const ANOTHER_TIME = 30 * 86_400_000; // ms after which the page reminds of a backup file again
const NEAR = 10; // blocks that a wallet at the chain's end may be behind for a moment, and still counts as up to date
const MAX_BLOCK_NUMBER = 500_000_000; // CRYPTONOTE_MAX_BLOCK_NUMBER: a lock time from here on is one of the clock
const BLOCKS_A_DAY = 1440;
const PAID = "web-wallet/paid"; // an attribute of the wallet, which is stored with it: see keepPaid()

/** Block 0 of each network. Nodes of other coins say that they are on "mainnet" too, but theirs differs. */
const GENESIS = {
  mainnet: "2332d5cb4390d0b05b54181b2ee43784092ec963cb417d5c291df69e68832a26",
  testnet: "d482cf7fd283590e41da304e6b5c539be31449a59e1c8dcdbf44287eb87f0a1b",
  stagenet: "2c6413edda8886b2d0ee333c9bd5ea126d29686421a0725edc82299831973044",
};

/** Something to tell the person in these words. Any other error goes through explain(). */
class Told extends Error {
  constructor(
    text: string,
    readonly about: About = "",
    readonly receiver = 0, // which one of a payment it is about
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
let gone = ""; // the node that left a question without an answer: the wallet asks nothing more before it has another one
let arrived = 0; // how many pieces of answers came in so far
let lost = ""; // why the wallet's last request got no answer that it can use, or ""
const request = HttpClient.request.bind(HttpClient);
HttpClient.request = async (question) => {
  if (mute || gone) throw new Error("no connection to daemon");
  lost = "no connection to daemon";
  const answer = await request({ ...question, onProgress: () => arrived++ });
  if (answer.statusCode === 200) lost = "";
  return answer;
};
// the library ends a request after three minutes, however well its answer comes in; impatiently() does that better
Object.assign(HttpClient, { CONNECT_TIMEOUT: 0, READ_TIMEOUT: 0 });

let setup: Setup;
let wallet: MoneroWalletFull | undefined;
let info: Info; // of the wallet in the store
let secret = ""; // the wallet's password, to check it before the words are shown
let release: (() => void) | undefined; // lets another tab open the wallet
let prepared: MoneroTxWallet[] = [];
let paid: Record<string, [address: string, amount: string][]> = {}; // by transaction: see keepPaid()
let account = 0; // the one that the page shows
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

/** Does `work`, and ends the requests in it that a node leaves without an answer: those that waited at the last look
 *  already, if nothing has arrived since. An answer that comes in slowly may take its time. */
async function impatiently<T>(work: () => Promise<T>): Promise<T> {
  let seen: unknown[] = [],
    before = arrived;
  const timer = setInterval(() => {
    const now = waiting();
    const silent = arrived === before ? now.filter((cancel) => seen.includes(cancel)) : [];
    if (silent.length) {
      gone = setup.nodes[current]; // wallet2 would ask it three times more
      connected = false;
      hurry = true; // the next step of the scan finds another node: let it come at once
      wake?.();
    }
    for (const cancel of silent) cancel("no answer");
    seen = now;
    before = arrived;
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

/** What the page calls an account. wallet2 has names of its own for the first one and for those that it finds. */
const accountName = (index: number, label = "") =>
  label && label !== "Primary account" && label !== "Untitled account"
    ? label
    : index
      ? `Account ${index}`
      : "Main account";

/** Where an address of the wallet belongs. */
interface Place {
  account: Account;
  index: number;
  label: string;
}
let own = new Map<string, Place>(); // all addresses of the wallet
const inside = new Map<string, string>(); // by address with a payment ID: the plain one in it

/** Where an address of the wallet belongs, with a payment ID in it or without; undefined for one of somebody else. */
const placeOf = (address: string) => own.get(inside.get(address) ?? address);

/** Looks for the plain address in one that has a payment ID; placeOf() knows it then. */
async function lookInside(address: string): Promise<void> {
  if (inside.has(address) || address.length <= state.accounts[0].address.length) return;
  const found = await wallet!.decodeIntegratedAddress(address).catch(() => undefined);
  inside.set(address, found?.getStandardAddress() ?? address);
}

/** Whom a transaction paid, as wallet2 knows it, or as keepPaid() wrote it down. */
function receivers(tx: MoneroTxWallet): [address: string, amount: bigint][] {
  const known = tx.getOutgoingTransfer()?.getDestinations() ?? [];
  return known.length
    ? known.map((one) => [one.getAddress(), one.getAmount() as bigint])
    : (paid[tx.getHash()] ?? []).map(([address, amount]) => [address, BigInt(amount)]);
}

/** A transaction as the page's account sees it: money that it pays to another account of the wallet has left it. */
function entry(tx: MoneroTxWallet, height: number): Entry {
  const transfer = tx.getIsOutgoing() ? tx.getOutgoingTransfer() : undefined;
  const sent = transfer?.getAccountIndex() === account;
  const incoming = (tx.getIncomingTransfers() ?? []).filter((one) => one.getAccountIndex() === account);
  const received = incoming.reduce((sum, one) => sum + (one.getAmount() as bigint), 0n);
  const outgoing = (transfer?.getAmount() as bigint | undefined) ?? null; // these two are unknown if the wallet does
  const fee = (tx.getFee() as bigint | undefined) ?? null; // not know all the coins that the transaction spent
  const to = (sent ? receivers(tx) : []).map(([address, amount]) => {
    const place = placeOf(address);
    return { address, amount, account: place?.account.name ?? "", here: place?.account.index === account };
  });
  const sum = (parts: typeof to) => parts.reduce((all, one) => all + one.amount, 0n);
  const amount = !sent ? received : to.length ? sum(to) : outgoing;
  // to the account that paid it, a payment is change for wallet2: without destinations, it paid nothing
  const itself = to.length ? to.every((one) => one.here) : outgoing === 0n;
  const failed = tx.getIsFailed() === true;
  const left = amount === null || fee === null ? null : amount - sum(to.filter((one) => one.here)) + fee;
  const mined = tx.getIsConfirmed() ? Number(tx.getHeight()) : 0;
  const lock = mined ? Number(tx.getUnlockTime() ?? 0n) : 0; // a block, or seconds since 1970
  const unlocks = mined && Math.max(mined + SPENDABLE_AGE, lock < MAX_BLOCK_NUMBER ? lock : 0);
  const labels = incoming.map((one: any) => one.getSubaddressIndex() as number).filter(Boolean); // 0 has none of its own
  return {
    hash: tx.getHash(),
    kind: sent ? (itself ? "self" : "sent") : !tx.getIsMinerTx() ? "received" : mined === 1 ? "claim" : "mined",
    amount,
    fee: sent ? fee : 0n,
    change: failed ? 0n : sent ? left && -left : received,
    height: mined,
    time: Number((mined ? tx.getBlock()?.getTimestamp() : tx.getReceivedTimestamp()) ?? 0),
    unlocks: unlocks > height ? unlocks : 0,
    until: lock >= MAX_BLOCK_NUMBER && lock * 1000 > Date.now() ? lock : 0,
    failed,
    labels: [...new Set(labels.map((index) => state.addresses[index]?.label ?? ""))].filter(Boolean),
    paymentId: sent ? "" : (tx.getPaymentId() ?? ""),
    from: !sent && transfer ? (state.accounts[transfer.getAccountIndex()]?.name ?? "") : "",
    to: to.map(({ address, amount, account }) => ({ address, amount, account })),
    note: tx.getNote() ?? "",
  };
}

/** The transactions of the page's account. The library asks the node for its pool before it lists the payments that
 *  wait there. Without the node, the list is what the wallet itself knows, with the payments that it sent. */
async function transactions(asking: boolean): Promise<MoneroTxWallet[]> {
  const here = { accountIndex: account };
  if (asking) return wallet!.getTxs({ transferQuery: here } as any);
  const waiting = (await sentInPool()).filter((tx) => tx.getOutgoingTransfer().getAccountIndex() === account);
  return [...(await wallet!.getTxs({ transferQuery: here, inTxPool: false } as any)), ...waiting];
}

/** The transactions of all accounts that pay out and wait in the pool, as far as the wallet knows. */
async function sentInPool(): Promise<MoneroTxWallet[]> {
  const query = { isIncoming: false, txQuery: { inTxPool: true } };
  return (await wallet!.getTransfers(query as any)).map((transfer) => transfer.getTx());
}

let pooled = new Set<string>(); // the transactions of sentInPool() when the page was told last
let stale = false; // the page was told something without the node, which may know more

/** Whether the pool has a payment of this wallet's coins that the page does not know of yet: one whose answer got lost,
 *  or one from another wallet with the same words. The library's listener does not tell of those. */
async function unshown(): Promise<boolean> {
  return (await sentInPool()).some((tx) => !pooled.has(tx.getHash()));
}

/** Sends the page what the wallet holds: its accounts, and the addresses and transactions of the one that the page shows.
 *  Only a step of the scan may ask the node for something on the way: nobody can wait for a slow node in the middle of a
 *  call. */
async function describe(asking = false): Promise<void> {
  mute = !asking; // wallet2 wants to know the time if a coin is locked until some; unanswered, it takes this computer's
  try {
    await tellAll(asking);
    stale = !asking;
  } finally {
    mute = false;
  }
}

async function tellAll(asking: boolean): Promise<void> {
  const w = wallet!;
  own = new Map();
  const accounts = (await w.getAccounts(true)).map((one): Account => {
    const places = one.getSubaddresses() ?? [],
      index = one.getIndex();
    const about = {
      index,
      name: accountName(index, places[0]?.getLabel()),
      address: places[0]?.getAddress() ?? "",
      balance: one.getBalance() as bigint,
      unlocked: one.getUnlockedBalance() as bigint,
    };
    for (const place of places)
      own.set(place.getAddress(), { account: about, index: place.getIndex(), label: place.getLabel() ?? "" });
    return about;
  });
  if (!accounts[account]) account = 0; // no wallet loses an account; but one that did could not be shown at all
  const { balance, unlocked } = accounts[account];
  const addresses = [...own]
    .filter(([, place]) => place.account.index === account)
    .map(([address, { index, label }]) => ({ index, address, label: index ? label : "" })); // 0 has its account's name
  const earlier = state.history;
  Object.assign(state, { accounts, addresses }); // entry() looks names up there
  const height = await w.getHeight();
  const all = await transactions(asking);
  for (const tx of all) for (const [address] of receivers(tx)) await lookInside(address);
  const history = all.map((tx) => entry(tx, height));
  if (!asking) {
    // keep the payments that waited in the pool at the last step
    const listed = new Set(history.map((one) => one.hash));
    history.push(...earlier.filter((one) => !one.height && one.kind === "received" && !listed.has(one.hash)));
  }
  pooled = new Set((await sentInPool()).map((tx) => tx.getHash()));
  tell({ accounts, account, balance, unlocked, addresses, history: newestFirst(history), height });
}

/** What waits for a block comes first, then block by block. A payment that failed is in no block: it goes by its time. */
function newestFirst(entries: Entry[]): Entry[] {
  const sorted = entries
    .filter((one) => !one.failed)
    .sort((a, b) => (b.height || Infinity) - (a.height || Infinity) || b.time - a.time || (a.hash < b.hash ? -1 : 1));
  for (const one of entries.filter((entry) => entry.failed)) {
    const older = sorted.findIndex((other) => other.height > 0 && other.time <= one.time);
    sorted.splice(older < 0 ? sorted.length : older, 0, one);
  }
  return sorted;
}

let stored = 0; // when the wallet was stored last, ms since 1970
let changed = false; // money or addresses changed since then
let removed = false; // from this browser, for good: nothing may store it again

async function files(): Promise<Files> {
  const [keys, cache] = (await wallet!.getData()).map((data) => new Uint8Array(data as unknown as Uint8Array));
  return { keys, cache };
}

async function store(): Promise<void> {
  if (removed) return;
  const now = await files();
  try {
    info = { ...info, saved: Date.now() };
    await writeWallet(info, now);
    stored = Date.now();
    changed = false;
    if (state.trouble) tell({ trouble: "" });
  } catch (error) {
    tell({
      trouble: `This browser did not store the wallet (${message(error)}). Save a backup file under Settings before you close this page.`,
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

/** Asks a node how far it is. If it cannot be used, the error says why, in words for people. */
async function inspect(node: string, stop: AbortSignal): Promise<{ height: number; behind: boolean }> {
  const signal = AbortSignal.any([stop, AbortSignal.timeout(ANSWER)]);
  const rpc = async (method: string, params?: unknown) =>
    (await ask(node, "/json_rpc", { jsonrpc: "2.0", id: "0", method, params }, signal)).result;
  let about: any, genesis: unknown;
  try {
    about = await rpc("get_info");
    genesis = await rpc("on_get_block_hash", [0]);
  } catch (error) {
    if (stop.aborted) throw error;
    throw new Told(`${host(node)} does not answer.`);
  }
  if (about?.nettype !== setup.network || genesis !== GENESIS[setup.network])
    throw new Told(`${host(node)} is not a node of Ombre's ${setup.network}.`);
  // the library looks at the same two; "synchronized" would be false for a node that has no peers yet
  return { height: Number(about.height), behind: Number(about.target_height ?? 0) > Number(about.height) };
}

/** Finds a node that can be used, starting with the one in use, and returns its height. One that is still catching up
 *  with the network is taken only if there is no other. */
async function findNode(stop: AbortSignal): Promise<number> {
  if (setup.nodes[current] === gone) current = (current + 1) % setup.nodes.length;
  const problems: string[] = [];
  let spare: { at: number; height: number } | undefined;
  for (let i = 0; i < setup.nodes.length; i++) {
    const at = (current + i) % setup.nodes.length;
    try {
      const { height, behind } = await inspect(setup.nodes[at], stop);
      if (!behind) {
        current = at;
        gone = "";
        return height;
      }
      spare ??= { at, height };
    } catch (error) {
      if (stop.aborted) throw error;
      problems.push(message(error));
    }
  }
  if (!spare) throw new Told(problems.join(" "));
  current = spare.at;
  gone = "";
  return spare.height;
}

/** Gives the wallet a node that can be used, and returns the node's height. */
async function connect(stop: AbortSignal): Promise<number> {
  const height = await findNode(stop);
  await wallet!.setDaemonConnection(node(), false);
  connected = true;
  tell({ node: setup.nodes[current] });
  return height;
}

/** Makes the scan go on with another node at once. */
function switchTo(at: number): void {
  current = at;
  gone = ""; // whoever wants it, gets it
  connected = false;
  hurry = true;
  wake?.();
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
      const quiet = state.phase === "waiting"; // for a node that is behind: it is looked at again and again
      if (!quiet && state.phase !== "offline") tell({ phase: "connecting" });
      const target = await connect(running.asking.signal);
      if (!quiet) tell({ phase: "scanning", problem: "", target: Math.max(target, before) });
      if (running.interrupted) return 0;
    }
    lost = "";
    const slice = setTimeout(() => {
      if (step === running) w.stopSyncing().catch(() => {});
    }, SLICE);
    try {
      await w.sync();
    } finally {
      clearTimeout(slice);
    }
    const height = await w.getHeight();
    if (height !== before) failures = 0;
    // wallet2 keeps quiet about a request that fails after stopSyncing(): there are just no more blocks
    if (lost && !running.interrupted) throw new Error(lost);
    const target = Math.max(await w.getDaemonHeight(), height);
    const synced = await w.isDaemonSynced();
    failures = 0;
    // while a payment waits in the pool, the wallet looks after it: wallet2 finds out only so that it got lost
    const waits = pooled.size > 0;
    const news = changed || stale || waits || height !== before || state.phase !== "ready" || (await unshown());
    const behind = target - height; // a block can come at any moment, so a wallet that was at the end stays "ready"
    if (!synced || behind >= NEAR || (behind > 0 && state.phase !== "ready")) {
      // scan on at once, unless the node itself is behind its network and gives no blocks yet
      const still = height === before && !running.interrupted;
      const stuck = !synced || (still && behind >= NEAR);
      tell(
        stuck
          ? { phase: "waiting", problem: "The node is still catching up with the network.", height, target }
          : { phase: "scanning", problem: "", height, target },
      );
      if (changed || stale) await describe(true);
      if (height !== before && Date.now() - stored > SLICE / 2) await store();
      if (!stuck) return still ? 1_000 : 0;
      current = (current + 1) % setup.nodes.length; // another one may have what this one lacks
      connected = false;
      return RETRY;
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
    const wait = await alone(async () => (following ? impatiently(advance) : 0));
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
    return await impatiently(work);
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
  paid = readPaid(await wallet!.getAttribute(PAID));
  state = {
    id: about.id,
    name: about.name,
    created: about.created,
    phase: "connecting",
    problem: "",
    trouble: "",
    node: "",
    height: 0,
    target: 0,
    checked: 0,
    restored: await wallet!.getRestoreHeight(),
    ...backups(),
    accounts: [],
    account,
    balance: 0n,
    unlocked: 0n,
    addresses: [],
    history: [],
  };
  tell(state);
  await wallet!.addListener(new Listener());
}

const fresh = (name: string, backup = 0): Info => ({
  id: crypto.randomUUID(),
  name,
  network: setup.network,
  created: Date.now(),
  saved: 0,
  backup,
});

const backups = () => ({
  backup: info.backup ?? 0,
  remind: !info.backup && Date.now() - (info.unreminded ?? 0) > ANOTHER_TIME,
});

/** Whom the wallet paid, as keepPaid() wrote it. */
function readPaid(text: string | null): typeof paid {
  try {
    const all: [string, (typeof paid)[string]][] = Object.entries(JSON.parse(text ?? "{}"));
    return Object.fromEntries(
      all.map(([hash, parts]) => [hash, parts.map(([address, amount]) => [String(address), String(BigInt(amount))])]),
    );
  } catch {
    return {}; // not what this page writes
  }
}

/** Writes down whom the wallet paid. The chain does not tell, so wallet2 forgets it when it scans the chain again. */
async function keepPaid(): Promise<void> {
  for (const tx of [...(await wallet!.getTxs({ isConfirmed: true } as any)), ...(await sentInPool())]) {
    const parts = tx.getOutgoingTransfer()?.getDestinations() ?? [];
    if (parts.length) paid[tx.getHash()] = parts.map((one) => [one.getAddress(), String(one.getAmount())]);
  }
  await wallet!.setAttribute(PAID, JSON.stringify(paid));
}

function check(password: string): void {
  if (password !== secret) throw new Told("This is not the wallet's password.");
}

const notHere = () =>
  `This is not an address of ${setup.network === "mainnet" ? "Ombre" : `Ombre's ${setup.network}`}. Copy the whole address again.`;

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

  async openFiles(name, password, keys, cache, stronger, saved) {
    await opening(async () => {
      wallet = await openFrom(password, keys, cache ?? new Uint8Array(0));
      if (stronger) await wallet.changePassword(password, stronger);
      await adopt(fresh(name, saved), stronger || password);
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

  prepare(parts, speed) {
    return between(async () => {
      prepared = [];
      if (state.phase !== "ready")
        throw new Told("The wallet has not reached the end of the chain yet. Send when it has.");
      if (parts.length > RECEIVERS) throw new Told(`One payment can have ${RECEIVERS} receivers at most.`);
      for (const [at, { address }] of parts.entries()) {
        try {
          await MoneroUtils.validateAddress(address, network());
        } catch {
          throw new Told(notHere(), "address", at);
        }
      }
      const order = { accountIndex: account, priority: SPEEDS.indexOf(speed), relay: false } as any;
      const all = parts[0].amount === null;
      const txs = await (all
        ? wallet!.sweepUnlocked({ ...order, address: parts[0].address })
        : wallet!.createTxs({ ...order, destinations: parts, canSplit: true }));
      if (!txs.length) throw new Told("Nothing in this account can be spent right now.");
      // what the signed transactions pay is what the person is asked about, so it must be what they typed
      const sums = new Map<string, bigint>();
      const add = (address: string, amount: bigint) => sums.set(address, (sums.get(address) ?? 0n) + amount);
      let amount = 0n,
        fee = 0n;
      for (const tx of txs) {
        for (const one of tx.getOutgoingTransfer().getDestinations()) add(one.getAddress(), one.getAmount() as bigint);
        amount += tx.getOutgoingAmount() as bigint;
        fee += tx.getFee() as bigint;
      }
      if (all) add(parts[0].address, -amount);
      else for (const part of parts) add(part.address, -part.amount!);
      if ([...sums.values()].some(Boolean)) throw new Error("the signed transactions pay something else");
      prepared = txs;
      for (const { address } of parts) await lookInside(address);
      return {
        to: parts.map((part) => ({
          address: part.address,
          amount: part.amount ?? amount,
          account: placeOf(part.address)?.account.name ?? "",
        })),
        amount,
        fee,
        count: txs.length,
      };
    });
  },

  commit(note = "") {
    return between(async () => {
      const txs = prepared,
        hashes: string[] = [];
      prepared = [];
      if (!txs.length) throw new Told("There is no payment to send. Start it again.");
      let last = { problem: "", unsure: false };
      for (const tx of txs) {
        last = await send(tx);
        if (note && (!last.problem || last.unsure)) await wallet!.setTxNote(tx.getHash(), note).catch(() => {});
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
    return changing(() => wallet!.createSubaddress(account, label));
  },

  nameAddress(index, label) {
    return changing(() => wallet!.setSubaddressLabel(account, index, label));
  },

  withPaymentId(id) {
    return between(async () => {
      const wanted = id.trim().toLowerCase();
      if (wanted && (!/^[0-9a-f]{16}$/.test(wanted) || /^0+$/.test(wanted)))
        throw new Told("A payment ID has 16 characters, each one of 0 to 9 and a to f, and not only zeros.");
      const made = await wallet!.getIntegratedAddress(undefined, wanted || undefined);
      return { address: made.getIntegratedAddress(), id: made.getPaymentId() };
    });
  },

  newAccount(label) {
    return changing(() => wallet!.createAccount(label));
  },

  nameAccount(index, label) {
    return changing(() => wallet!.setAccountLabel(index, label));
  },

  chooseAccount(index) {
    return between(async () => {
      if (index === account) return;
      prepared = []; // it was to be paid by the other one
      account = index;
      state.history = []; // the other one's
      await describe();
      hurry = true;
      wake?.();
    });
  },

  writeNote(hash, note) {
    return changing(() => wallet!.setTxNote(hash, note));
  },

  words(password) {
    return between(async () => {
      check(password);
      return { words: await wallet!.getSeed(), height: await wallet!.getRestoreHeight() };
    });
  },

  keys(password) {
    return between(async () => {
      check(password);
      const w = wallet!;
      return {
        address: await w.getPrimaryAddress(),
        privateView: await w.getPrivateViewKey(),
        publicView: await w.getPublicViewKey(),
        publicSpend: await w.getPublicSpendKey(),
        height: await w.getRestoreHeight(),
      };
    });
  },

  changePassword(old, next) {
    return between(async () => {
      check(old);
      await wallet!.changePassword(old, next);
      await store();
      if (state.trouble) {
        await wallet!.changePassword(next, old);
        throw new Told("This browser did not store the wallet with the new password, so the old one stays.");
      }
      secret = next;
    });
  },

  rename(name) {
    return between(async () => {
      info = { ...info, name };
      tell({ name });
      await store();
    });
  },

  files() {
    return between(files);
  },

  noteBackup(saved) {
    return between(async () => {
      info = { ...info, [saved ? "backup" : "unreminded"]: Date.now() };
      tell(backups());
      await store();
    });
  },

  useNodes(nodes) {
    return between(async () => {
      const used = setup.nodes[current];
      setup.nodes = nodes;
      current = 0;
      if (nodes[0] !== used) switchTo(0);
    });
  },

  nextNode() {
    return between(async () => switchTo((current + 1) % setup.nodes.length));
  },

  async survey(url) {
    try {
      const { height, behind } = await inspect(url, never());
      return { height, problem: behind ? `${host(url)} is still catching up with the network.` : "" };
    } catch (error) {
      return { height: 0, problem: message(error) };
    }
  },

  rescanSpent() {
    return between(async () => {
      // wallet2 would count the coins of such a payment, and its change as well
      if ((await sentInPool()).length)
        throw new Told(
          "A payment is still on its way. Wait until it is in a block; if it got lost, the wallet frees its coins by itself within ten minutes.",
        );
      if (!connected) await connect(never());
      const w = wallet!,
        before = await w.getBalance();
      await w.setDaemonConnection(node(), true); // wallet2 wants a node that is trusted: the page has asked the person
      try {
        await w.rescanSpent();
      } finally {
        await w.setDaemonConnection(node(), false);
      }
      await describe();
      await store();
      return (await w.getBalance()) - before;
    });
  },

  rescanChain(from) {
    return between(async () => {
      if (!connected) await connect(never());
      const w = wallet!,
        before = await w.getRestoreHeight(),
        end = await w.getDaemonHeight();
      if (!(await w.isDaemonSynced()))
        throw new Told("The node is still catching up with the network. Wait until it has.");
      if (from >= end) throw new Told(`The chain has ${end} blocks. Choose a block below that.`);
      await keepPaid();
      await w.setRestoreHeight(from);
      // the library would scan to the chain's end in one go: let it begin, and leave the rest to the steps of the scan
      const stop = setInterval(() => void w.stopSyncing().catch(() => {}), 50);
      try {
        await w.rescanBlockchain();
      } catch (error) {
        await w.setRestoreHeight(before);
        throw error;
      } finally {
        clearInterval(stop);
      }
      prepared = [];
      changed = hurry = true;
      tell({ phase: "scanning", problem: "", target: end, restored: from });
      await describe();
      wake?.();
      await store(); // so that the scan goes on also when the page is closed now, or loaded again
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

/** Changes something in the wallet that only the wallet knows, such as a name, tells the page and stores it. */
function changing(work: () => Promise<unknown>): Promise<void> {
  return between(async () => {
    await work();
    await describe();
    await store();
  });
}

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
    "This node's chain differs from the one that the wallet has scanned, by more than 100 blocks. If that lasts, scan the chain again (Settings, Missing coins), or remove the wallet from this browser and restore it from its 25 words.",
  ],
  [/no unlocked balance/i, "Nothing in this account can be spent right now."],
  [
    /single payment id/i,
    "Two of these addresses have a payment ID in them, and one payment can have only one. Pay them one after the other.",
  ],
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
    scope.postMessage({ id, problem: told.message, about: told.about, receiver: told.receiver });
  }
};
