/**
 * What a person has chosen for this page, in this browser: its colours, when it locks, and the nodes of their own. It is
 * about no wallet in particular, and nothing in it is secret.
 */
import { site } from "./config";
import { Speed, SPEEDS } from "./protocol";
import { Problem } from "./session";

export const THEMES = ["system", "light", "dark"] as const;
export const LOCK_CHOICES = [5, 10, 30, 120]; // minutes

export interface Preferences {
  theme: (typeof THEMES)[number];
  lockAfter: number;
  speed: Speed; // of a new payment
  nodes: { url: string; on: boolean }[]; // the person's own; the site's are always there
  first: string; // the node to try first, or ""
}

export const DEFAULTS: Preferences = { theme: "system", lockAfter: 10, speed: "default", nodes: [], first: "" };

/** The address of a node as browsers write it, from what somebody typed. */
export function nodeAddress(typed: string): string {
  const text = typed.trim();
  let url: URL;
  try {
    const local = /^(127\.0\.0\.1|localhost)(:|\/|$)/i.test(text);
    url = new URL(/^\w+:\/\//.test(text) ? text : `${local ? "http" : "https"}://${text}`);
  } catch {
    throw new Problem("This is not an address of a node. One looks like https://node.example.org:19749.");
  }
  if (url.username || url.password || url.pathname !== "/" || url.search || url.hash)
    throw new Problem("Enter the node's address only, without a path, a name or a password.");
  if (url.protocol !== "https:" && !(url.protocol === "http:" && ["127.0.0.1", "localhost"].includes(url.hostname)))
    throw new Problem(
      "Browsers let this page ask only nodes with https://, or http://127.0.0.1 for one on this computer.",
    );
  return url.origin;
}

/** The preferences in what JSON.parse() returned, whoever wrote it; what is missing is as at the beginning. */
export function readPreferences(found: unknown): Preferences {
  const wrong = (what: string) => new Problem(`These settings cannot be used: ${what}.`);
  if (typeof found !== "object" || !found || Array.isArray(found)) throw wrong("they are not a list of settings");
  const given: Record<string, unknown> = { ...DEFAULTS, ...found };
  const { theme, lockAfter, speed, nodes, first } = given as unknown as Preferences;
  if (!THEMES.includes(theme)) throw wrong("the colours must be system, light or dark");
  if (!LOCK_CHOICES.includes(lockAfter)) throw wrong(`the wallet locks after ${LOCK_CHOICES.join(", ")} minutes`);
  if (!SPEEDS.includes(speed)) throw wrong(`the fee must be ${SPEEDS.join(", ")}`);
  if (!Array.isArray(nodes) || nodes.length > 50) throw wrong("the nodes must be a list");
  const own = nodes.map((node) => {
    if (typeof node?.url !== "string" || typeof node.on !== "boolean")
      throw wrong("a node must have an address and be on or off");
    return { url: nodeAddress(node.url), on: node.on };
  });
  const urls = own.map((node) => node.url).filter((url) => !site.nodes.includes(url)); // the site's own stay as they are
  return {
    theme,
    lockAfter,
    speed,
    nodes: own.filter((node, i) => urls.includes(node.url) && own.findIndex((one) => one.url === node.url) === i),
    first: [...urls, ...site.nodes].includes(first) ? first : "",
  };
}

const KEY = "ombre-preferences"; // in localStorage

export function loadPreferences(): Preferences {
  try {
    return readPreferences(JSON.parse(localStorage.getItem(KEY) ?? "{}"));
  } catch {
    return DEFAULTS; // this browser keeps none, or not what this page wrote
  }
}

export function storePreferences(preferences: Preferences): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(preferences));
  } catch {
    /* this browser keeps no settings: they last as long as the page */
  }
}

/** Calls `changed` when another tab of this browser has stored other preferences. */
export function watchPreferences(changed: (now: Preferences) => void): void {
  addEventListener("storage", (event) => {
    if (event.key === KEY || event.key === null) changed(loadPreferences());
  });
}

/** Whether the wallet program must be the one that may ask any node. */
export const wantsOwnNodes = ({ nodes }: Preferences) => nodes.some((node) => node.on);

/** The nodes that the wallet may ask, in the order in which it tries them: the chosen one, then the person's own, then the
 *  site's. Without `free`, the site's only. */
export function nodeOrder({ nodes, first }: Preferences, free: boolean): string[] {
  const own = free ? nodes.filter((node) => node.on).map((node) => node.url) : [];
  const all = [...own, ...site.nodes];
  return all.includes(first) ? [first, ...all.filter((url) => url !== first)] : all;
}

const NAME = "ombre-web-wallet-settings";

/** The preferences as a file to keep or to take to another browser. It holds no keys, words or passwords. */
export function preferencesFile(preferences: Preferences): string {
  const about = { format: 1, app: NAME, exported: new Date().toISOString(), settings: preferences };
  return JSON.stringify(about, null, 2) + "\n";
}

export function readPreferencesFile(text: string): Preferences {
  let found: { format?: unknown; app?: unknown; settings?: unknown } | null;
  try {
    found = JSON.parse(text);
  } catch {
    found = null;
  }
  if (found?.app !== NAME) throw new Problem("This is not a file with the settings of this page.");
  if (found.format !== 1) throw new Problem("A newer version of this page has made this file.");
  return readPreferences(found.settings);
}
