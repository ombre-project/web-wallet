/**
 * The wallets that this browser keeps, in IndexedDB. A wallet's two files are those of Ombre's other wallets,
 * <name>.keys and <name>: wallet2 encrypts both with the wallet's password before they get here. Its name and dates are
 * not secret.
 */
import type { Kind } from "./protocol";

// base64 and hex are in every browser of 2026, but not yet in TypeScript 5.2's libraries
declare global {
  interface Uint8Array {
    toBase64(): string;
    toHex(): string;
  }
  interface Uint8ArrayConstructor {
    fromBase64(text: string): Uint8Array;
    fromHex(text: string): Uint8Array;
  }
}

export interface Info {
  id: string;
  name: string;
  kind?: Kind; // missing if an earlier version of this page stored it, and nobody has opened it since
  network: string;
  created: number; // ms since 1970
  saved: number;
  backup?: number; // when it was last saved to a file, in ms since 1970
  unreminded?: number; // when the person wanted to hear of that another time, in ms since 1970
}

export interface Files {
  keys: Uint8Array;
  cache: Uint8Array;
}

const INFO = "wallets";
const FILES = "files";
const HANDOVER = 3_000; // ms; Chromium gives a busy worker 2 seconds to end after its tab was closed or reloaded

function done<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function open(): Promise<IDBDatabase> {
  const request = indexedDB.open("ombre-wallet", 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore(INFO, { keyPath: "id" });
    request.result.createObjectStore(FILES);
  };
  return done(request);
}

/** Runs `work` in one transaction of both stores; resolves once the browser has written it to its disk. */
async function transaction<T>(
  mode: IDBTransactionMode,
  work: (info: IDBObjectStore, files: IDBObjectStore) => Promise<T> | T,
): Promise<T> {
  const database = await open();
  try {
    const running = database.transaction([INFO, FILES], mode, { durability: "strict" });
    const ended = new Promise<void>((resolve, reject) => {
      running.oncomplete = () => resolve();
      running.onabort = () => reject(running.error ?? new Error("The browser refused to store the wallet."));
    });
    const [result] = await Promise.all([work(running.objectStore(INFO), running.objectStore(FILES)), ended]);
    return result;
  } finally {
    database.close();
  }
}

/** The stored wallets of a network, the last used first. */
export async function listWallets(network: string): Promise<Info[]> {
  const all: Info[] = await transaction("readonly", (info) => done(info.getAll()));
  return all.filter((wallet) => wallet.network === network).sort((a, b) => b.saved - a.saved);
}

export async function readWallet(id: string): Promise<{ info: Info; files: Files } | undefined> {
  return transaction("readonly", async (info, files) => {
    const [about, stored] = await Promise.all([done(info.get(id)), done(files.get(id))]);
    return about && stored ? { info: about, files: stored } : undefined;
  });
}

export async function writeWallet(about: Info, stored: Files): Promise<void> {
  await transaction("readwrite", async (info, files) => {
    await Promise.all([done(info.put(about)), done(files.put(stored, about.id))]);
  });
}

export async function removeWallet(id: string): Promise<void> {
  await transaction("readwrite", async (info, files) => {
    await Promise.all([done(info.delete(id)), done(files.delete(id))]);
  });
}

/** Keeps a stored wallet from being opened in other tabs, until the tab ends or calls the function that this returns.
 *  Undefined: another tab has it, and is not just letting go of it. */
export function holdWallet(id: string): Promise<(() => void) | undefined> {
  const signal = AbortSignal.timeout(HANDOVER);
  return new Promise((resolve, reject) => {
    navigator.locks
      .request(`ombre-wallet/${id}`, { signal }, () => new Promise<void>((release) => resolve(release)))
      .catch((error) => (signal.aborted ? resolve(undefined) : reject(error)));
  });
}
