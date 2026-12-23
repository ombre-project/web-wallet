/**
 * Backup files, <name>.ombre: one JSON file around the wallet's own files, which wallet2 has encrypted with the wallet's
 * password. This page adds no encryption of its own, so the files in it open in Ombre's other wallets; bin/unpack_backup.py
 * takes them out. What stands around them is not secret:
 *
 *   format    1
 *   app       "ombre-web-wallet"
 *   network   mainnet, testnet or stagenet
 *   name      of the wallet
 *   created   when this browser got the wallet, and
 *   exported  when this file was made, both as 2026-12-31T23:59:59.000Z
 *   kind      "keys" for the keys alone, "full" with the wallet's cache
 *   sha256    against damage, not against forgery: the hash of the seven values above and the lengths of the two files,
 *             in this order, each followed by a line feed, and then the two files
 *   keys      <name>.keys, in base64
 *   cache     <name>, in base64; "" if the kind is "keys"
 */
import { Problem } from "./session";
import type { Files } from "./store";

// base64 and hex are in every browser of 2026, but not yet in TypeScript 5.2's libraries
declare global {
  interface Uint8Array {
    toBase64(): string;
    toHex(): string;
  }
  interface Uint8ArrayConstructor {
    fromBase64(text: string): Uint8Array;
  }
}

const APP = "ombre-web-wallet";
const KINDS = ["keys", "full"] as const;

export interface About {
  network: string;
  name: string;
  created: string;
  exported: string;
  kind: (typeof KINDS)[number];
}

async function digest({ network, name, created, exported, kind }: About, { keys, cache }: Files): Promise<string> {
  const lines = [1, APP, network, name, created, exported, kind, keys.length, cache.length];
  const all = new Blob([...lines.map((line) => `${line}\n`), keys as BlobPart, cache as BlobPart]);
  return new Uint8Array(await crypto.subtle.digest("SHA-256", await all.arrayBuffer())).toHex();
}

export async function writeBackup(about: About, files: Files): Promise<string> {
  const { network, name, created, exported, kind } = about;
  const kept = kind === "full" ? files : { keys: files.keys, cache: new Uint8Array(0) };
  const sha256 = await digest(about, kept);
  const [keys, cache] = [kept.keys.toBase64(), kept.cache.toBase64()];
  return (
    JSON.stringify({ format: 1, app: APP, network, name, created, exported, kind, sha256, keys, cache }, null, 1) + "\n"
  );
}

/** What is in a backup file; undefined if the file is none, such as a .keys file. */
export async function readBackup(file: Uint8Array): Promise<(About & Files) | undefined> {
  let found: Record<string, unknown>;
  try {
    found = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(file));
  } catch {
    return undefined;
  }
  if (found?.app !== APP) return undefined;
  if (typeof found.format === "number" && found.format > 1)
    throw new Problem("A newer version of this page has made this backup.");
  const damaged = new Problem(
    "This backup is damaged: what it holds does not fit its checksum. Use another copy of it.",
  );
  const texts = ["network", "name", "created", "exported", "kind", "sha256", "keys", "cache"];
  if (found.format !== 1 || texts.some((part) => typeof found[part] !== "string")) throw damaged;
  const about = found as unknown as About & { keys: string; cache: string; sha256: string };
  let files: Files;
  try {
    files = { keys: Uint8Array.fromBase64(about.keys), cache: Uint8Array.fromBase64(about.cache) };
  } catch {
    throw damaged;
  }
  if (!KINDS.includes(about.kind) || (await digest(about, files)) !== about.sha256) throw damaged;
  const { network, name, created, exported, kind } = about;
  return { network, name, created, exported, kind, ...files };
}
