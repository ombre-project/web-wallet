/**
 * What the page and its wallet worker say to each other. The page asks for the functions of `Calls` by name; the worker
 * answers each one, and sends the parts of `State` that changed whenever they change.
 */
import type { Evidence } from "./evidence";
import type { Files } from "./store";

export type Network = "mainnet" | "testnet" | "stagenet";

/** What a problem is about, if it is something that the person typed. */
export type About = "address" | "amount" | "spend" | "view" | "transaction" | "";

/** What a wallet is made of, and what brings it back: its 25 words; its two private keys, if it has no words; or its
 *  address and its private view key, with which it can only watch: it sees what comes in, and cannot pay. */
export type Kind = "words" | "keys" | "watching";

/** How much fee a payment offers, in the order of the library's MoneroTxPriority. */
export const SPEEDS = ["default", "low", "normal", "fast"] as const;
export type Speed = (typeof SPEEDS)[number];

export const SPENDABLE_AGE = 10; // CRYPTONOTE_DEFAULT_TX_SPENDABLE_AGE: blocks before a payment can be spent
export const RECEIVERS = 15; // of one payment: wallet2 adds the change, and a transaction has at most 16 outputs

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

/** The wallet's keys. With the address and the private view key, others can watch it, but not spend from it. */
export interface Keys {
  address: string;
  privateSpend: string; // only if the wallet is made of its keys, else ""
  privateView: string;
  publicView: string;
  publicSpend: string;
  height: number;
}

/** What a node says of itself, or why it cannot be used. */
export interface Report {
  height: number;
  problem: string;
}

/** One receiver of a payment; an amount of null is everything that is unlocked, for a single receiver only. */
export interface Part {
  address: string;
  amount: bigint | null;
}

/** Transactions that are signed and wait for the person's word before they go to the node. */
export interface Prepared {
  to: { address: string; amount: bigint; account: string }[]; // account: the name of the wallet's own account there, or ""
  amount: bigint; // of all receivers together
  fee: bigint;
  count: number; // of transactions; large amounts in small pieces need several
}

export interface Sent {
  hashes: string[]; // the transactions that the node has
  problem: string; // why the next one did not go, or ""
  unsure: boolean; // no node said whether it has the next one, so it may have gone
}

/** What shows that this wallet paid somebody. */
export interface Proofs {
  payments: { address: string; proof: string }[]; // one for each address of others that it paid, if it knows them
  toItself: boolean; // it paid only addresses of this wallet
  key: string; // the transaction's, or "" if the wallet does not have it
  spend: string; // that the transaction is this wallet's
}

/** What a piece of evidence shows. */
export type Finding =
  | { right: false }
  | { right: true; sort: "payment" | "key"; amount: bigint; blocks: number } // blocks: 0 while it waits for one
  | { right: true; sort: "spend" }
  | { right: true; sort: "reserve"; amount: bigint; spent: bigint } // spent: of the amount, since the proof was made
  | { right: true; sort: "signature"; watcher: boolean; old: boolean }; // watcher: who only watches could sign so

export interface Calls {
  start(setup: Setup): void;
  create(name: string, password: string): Words;
  keep(): void;
  look(): void; // whether there is something new, now
  restore(name: string, password: string, words: string, from: From): void;
  // without the private spend key, a wallet that can only watch
  restoreKeys(name: string, password: string, address: string, spend: string, view: string, from: From): void;
  // a new password, or "", and when the files were saved, in ms since 1970
  openFiles(
    name: string,
    password: string,
    keys: Uint8Array,
    cache: Uint8Array | null,
    stronger: string,
    saved: number,
  ): void;
  open(id: string, password: string): void;
  prepare(parts: Part[], speed: Speed): Prepared;
  commit(note?: string): Sent; // the person's note on the payment
  discard(): void;
  newAddress(label: string): void;
  nameAddress(index: number, label: string): void;
  withPaymentId(id: string): { address: string; id: string }; // "" for a random one
  newAccount(label: string): void;
  nameAccount(index: number, label: string): void;
  chooseAccount(index: number): void;
  writeNote(hash: string, note: string): void;
  words(password: string): Words;
  keys(password: string): Keys;
  changePassword(old: string, next: string): void;
  rename(name: string): void;
  files(): Files;
  watcher(): Files; // of a copy of this wallet that can only watch
  keyImages(): Uint8Array; // for such a copy, as ombre-wallet-cli's export_key_images writes them
  readKeyImages(file: Uint8Array): number; // how many of them were new; if any, the wallet scans the chain again
  coins(): Uint8Array; // for a wallet that is never online, as ombre-wallet-cli's export_outputs writes them
  prove(hash: string, message: string): Proofs;
  proveHoldings(amount: bigint | null, message: string): string; // of the account, or null for all that the wallet has
  sign(account: number, index: number, message: string): string; // with the account's address of this number
  check(evidence: Evidence): Finding;
  noteBackup(saved: boolean): void; // saved to a file, or: remind the person of that another time
  useNodes(nodes: string[]): void;
  nextNode(): void;
  survey(node: string): Report;
  rescanSpent(): bigint; // by how much the balance changed
  rescanChain(from: number): void;
  remove(): void;
  close(): void;
}

export interface Account {
  index: number;
  name: string;
  address: string; // its main one
  balance: bigint;
  unlocked: bigint;
  unsure: bigint; // of the balance: coins that may be spent already, for all that a watching wallet knows
}

export interface Address {
  index: number; // 0 is the account's main address
  address: string;
  label: string;
}

/** A transaction, as the account sees it that the page shows. */
export interface Entry {
  hash: string;
  kind: "received" | "mined" | "claim" | "sent" | "self";
  amount: bigint | null; // without the fee; null if the wallet does not know all the coins that it spent
  fee: bigint | null; // of what the account sent, else 0
  change: bigint | null; // of the account's balance, fee and all
  height: number; // 0 while it waits in the node's pool
  time: number; // seconds since 1970, 0 if unknown
  unlocks: number; // the height at which it can be spent, 0 if the chain is that high
  until: number; // the time before which it cannot be spent either, in seconds since 1970, 0 if there is none
  failed: boolean;
  labels: string[]; // of the account's addresses that it was paid to
  paymentId: string; // that was in the address which somebody paid, or ""
  from: string; // the name of the wallet's own account that paid it, or ""
  to: { address: string; amount: bigint; account: string }[]; // known only to the wallet that sent it
  note: string; // the person's own
}

/** connecting: no answer from a node yet. scanning: behind the chain. ready: at its end. waiting: the node itself is
 *  behind the network. offline: no node can be used. */
export type Phase = "connecting" | "scanning" | "ready" | "waiting" | "offline";

export interface State {
  id: string; // of the wallet in this browser's store
  name: string;
  kind: Kind;
  single: boolean; // one key is both its private keys, as in the old Ombre's shortest addresses: who can watch, can spend
  created: number; // when this browser got it, in ms since 1970
  phase: Phase;
  problem: string; // why the phase is waiting or offline, for people
  trouble: string; // why this browser does not store the wallet, or ""
  node: string; // the address of the node in use
  height: number; // the blocks that the wallet has scanned
  target: number; // the node's height
  checked: number; // when the wallet last saw the chain's end, in ms since 1970
  restored: number; // the block that the wallet scans the chain from
  backup: number; // when the wallet was last saved to a file, in ms since 1970, 0 if never
  remind: boolean; // of making a backup file
  accounts: Account[];
  account: number; // the one that the rest is about
  balance: bigint;
  unlocked: bigint;
  addresses: Address[];
  history: Entry[]; // newest first
}

export type FromPage = { id: number; call: keyof Calls; args: unknown[] };
export type FromWorker =
  | { id: number; answer: unknown }
  | { id: number; problem: string; about: About; receiver: number } // which one of a payment it is about
  | { state: Partial<State> };
