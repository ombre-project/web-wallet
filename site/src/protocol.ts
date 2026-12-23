/**
 * What the page and its wallet worker say to each other. The page asks for the functions of `Calls` by name; the worker
 * answers each one, and sends the parts of `State` that changed whenever they change.
 */

export type Network = "mainnet" | "testnet" | "stagenet";

/** What a problem is about, if it is something that the person typed. */
export type About = "address" | "amount" | "";

/** The site's settings that the worker needs: the network, and the nodes that it may use, in order. */
export interface Setup {
  network: Network;
  nodes: string[];
}

/** Where a restored wallet starts to scan the chain. */
export type From =
  { kind: "start" } | { kind: "height"; height: number } | { kind: "date"; year: number; month: number; day: number };

export interface Words {
  words: string;
  height: number; // where a wallet restored from the words can start to scan
}

/** Transactions that are signed and wait for the person's word before they go to the node. */
export interface Prepared {
  address: string;
  amount: bigint;
  fee: bigint;
  count: number; // of transactions; large amounts in small pieces need several
}

export interface Sent {
  hashes: string[]; // the transactions that the node has
  problem: string; // why the next one did not go, or ""
  unsure: boolean; // no node said whether it has the next one, so it may have gone
}

export interface Calls {
  start(setup: Setup): void;
  create(name: string, password: string): Words;
  keep(): void;
  look(): void; // whether there is something new, now
  restore(name: string, password: string, words: string, from: From): void;
  openFiles(name: string, password: string, keys: Uint8Array, cache: Uint8Array | null, stronger: string): void; // a new password, or ""
  open(id: string, password: string): void;
  prepare(address: string, amount: bigint | null): Prepared; // null: everything that is unlocked
  commit(): Sent;
  discard(): void;
  newAddress(label: string): void;
  words(password: string): Words;
  files(): { keys: Uint8Array; cache: Uint8Array };
  remove(): void;
  close(): void;
}

export interface Address {
  index: number; // 0 is the wallet's main address
  address: string;
  label: string;
}

export interface Entry {
  hash: string;
  kind: "received" | "mined" | "claim" | "sent" | "self";
  amount: bigint | null; // without the fee; null if the wallet does not know all the coins that it spent
  fee: bigint | null; // of what the wallet sent, else 0
  height: number; // 0 while it waits in the node's pool
  time: number; // seconds since 1970, 0 if unknown
  unlocks: number; // the height at which it can be spent, 0 if the chain is that high
  until: number; // the time before which it cannot be spent either, in seconds since 1970, 0 if there is none
  failed: boolean;
  notes: string[]; // of the wallet's addresses that it was paid to
  to: { address: string; amount: bigint }[]; // known only to the wallet that sent it
}

/** connecting: no answer from a node yet. scanning: behind the chain. ready: at its end. waiting: the node itself is
 *  behind the network. offline: no node can be used. */
export type Phase = "connecting" | "scanning" | "ready" | "waiting" | "offline";

export interface State {
  name: string;
  phase: Phase;
  problem: string; // why the phase is waiting or offline, for people
  trouble: string; // why this browser does not store the wallet, or ""
  node: string; // the host of the node in use
  height: number; // the blocks that the wallet has scanned
  target: number; // the node's height
  checked: number; // when the wallet last saw the chain's end, in ms since 1970
  balance: bigint;
  unlocked: bigint;
  others: bigint; // in the wallet's other accounts, which the page does not show
  addresses: Address[];
  history: Entry[]; // newest first
}

export type FromPage = { id: number; call: keyof Calls; args: unknown[] };
export type FromWorker =
  { id: number; answer: unknown } | { id: number; problem: string; about: About } | { state: Partial<State> };
