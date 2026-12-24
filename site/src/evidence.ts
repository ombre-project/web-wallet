/**
 * What people hand each other as evidence: proofs of payments and of money, a transaction's key, signed messages. They are
 * those of Ombre's other wallets (wallet2's get_tx_proof, get_spend_proof, get_reserve_proof, get_tx_key and sign). Each one
 * can be checked only with what it is about, so this page hands it on in a text that has all of it, and reads such a text:
 *
 *   Transaction: 9df45353f5…
 *   Address: FHxq1Dph4a…
 *   Proof: OutProofV2…
 *   Message: the rest of the text, over several lines if it has them
 *
 * "Signature" or "Transaction key" stands in the place of "Proof" if it is one.
 */

export interface Evidence {
  proof: string; // or the signature, or the key
  transaction: string;
  address: string;
  message: string; // that was signed, or that the other side wanted in the proof
}

export type Sort = "payment" | "key" | "spend" | "reserve" | "signature";

/** What each sort needs beside itself, and how it begins. */
const SORTS: Record<Sort, { needs: (keyof Evidence)[]; begins: RegExp; name: string }> = {
  payment: { needs: ["transaction", "address", "message"], begins: /^(Out|In)ProofV2/, name: "Proof" },
  key: { needs: ["transaction", "address"], begins: /^([0-9a-f]{64})+$/i, name: "Transaction key" },
  // without a signature in it, wallet2 finds one right for every mined transaction: there is no coin that was spent
  spend: { needs: ["transaction", "message"], begins: /^SpendProofV1./, name: "Proof" },
  reserve: { needs: ["address", "message"], begins: /^ReserveProofV2/, name: "Proof" },
  signature: { needs: ["address", "message"], begins: /^SigV[12]/, name: "Signature" },
};

/** The first version of these proofs leaves out of its hash some of what it is about, so that false ones can be made that
 *  fit. Monero closed that with the second version. wallet2 still takes both, but writes only the second. */
export const isForgeable = (proof: string) => /^\s*(Out|In|Reserve)ProofV1/.test(proof);

export const sortOf = (proof: string) =>
  (Object.keys(SORTS) as Sort[]).find((sort) => SORTS[sort].begins.test(proof.replace(/\s/g, "")));
export const needs = (sort: Sort, part: keyof Evidence) => SORTS[sort].needs.includes(part);

const LABELS: Record<string, keyof Evidence> = {
  transaction: "transaction",
  address: "address",
  proof: "proof",
  signature: "proof",
  "transaction key": "proof",
};
const LABEL = Object.keys(LABELS).sort().reverse().join("|"); // "transaction key" before "transaction"
const LINES = new RegExp(`^(${LABEL}):([^]*?)(?=^(?:${LABEL}):|$(?![^]))`, "gim");
const FIRST = new RegExp(`^(?:${LABEL}):`, "im");

/** The text to hand on. */
export function writeEvidence({ proof, transaction, address, message }: Partial<Evidence> & { proof: string }): string {
  const lines = [
    ["Transaction", transaction],
    ["Address", address],
    [SORTS[sortOf(proof)!].name, proof],
    ["Message", message], // the last one, because it can hold anything
  ];
  return lines.flatMap(([name, value]) => (value ? [`${name}: ${value}`] : [])).join("\n");
}

/** What such a text says; undefined if it is none. Mail programs break long lines, so only the message keeps its own.
 *  The proof may stand there without its label, as the first thing. */
export function readEvidence(text: string): Partial<Evidence> | undefined {
  const cut = text.search(/^message:/im),
    head = cut < 0 ? text : text.slice(0, cut);
  const found: Partial<Evidence> = cut < 0 ? {} : { message: text.slice(cut).replace(/^message:[ \t]?/i, "") };
  for (const [, label, value] of head.matchAll(LINES)) found[LABELS[label.toLowerCase()]] = value.replace(/\s/g, "");
  const [bare] = head.split(FIRST);
  if (!found.proof && Object.keys(found).length && sortOf(bare)) found.proof = bare.replace(/\s/g, "");
  return found.proof ? found : undefined;
}
