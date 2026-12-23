/** What bin/make_site.mjs wrote into index.html for this site. */
import type { Network } from "./protocol";

const meta = (name: string) => document.querySelector<HTMLMetaElement>(`meta[name="ombre-${name}"]`)?.content ?? "";

export const site = {
  network: meta("network") as Network,
  nodes: meta("nodes").split(" "),
  origin: meta("site"), // where this site was made to be; its nodes answer no other
  explorer: meta("explorer"), // the block explorer's address, or ""
  version: meta("version"),
  worker: meta("worker"), // the wallet program. The header of this file lets it ask the site's own nodes only
  freeWorker: meta("free-worker"), // the same program; the header of this file lets it ask any node
  reader: meta("reader"), // the program that reads QR codes in the camera's pictures
};
