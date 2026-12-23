/** The history as a table for a spreadsheet or a bookkeeping program (RFC 4180). */
import { amountText } from "./amount";
import type { Entry } from "./protocol";

const COLUMNS = [
  "Date (UTC)",
  "Status",
  "Direction",
  "Kind",
  "Amount (OMB)",
  "Fee (OMB)",
  "Balance change (OMB)",
  "Block",
  "Transaction",
  "Address label",
  "Payment ID",
  "Paid to",
  "Account",
  "Note",
];

/** A text that others may have written: a spreadsheet program would run it as a formula if it began like one. */
const plain = (text: string) => (/^[=+\-@\t\r]/.test(text) ? `'${text}` : text);
/** Characters that a spreadsheet program would take for a number, and shorten. */
const exact = (text: string) => (/^\d+(e\d+)?$/.test(text) ? `'${text}` : text);
const cell = (text: string) => (/[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text);

/** An amount in digits, exact, for programs to add up; "" if the wallet does not know it. */
const digits = (units: bigint | null) =>
  units === null ? "" : units < 0n ? `-${amountText(-units)}` : amountText(units);

/** A block's time is what its miner wrote there, so it can be one that no calendar has. */
const date = (seconds: number) => (seconds && seconds <= 8.64e12 ? new Date(seconds * 1000).toISOString() : "");

export function historyTable(entries: Entry[], account: string): string {
  const lines = entries.map((entry) => [
    date(entry.time),
    entry.failed ? "failed" : entry.height ? "confirmed" : "waiting",
    { sent: "out", self: "self", received: "in", mined: "in", claim: "in" }[entry.kind],
    entry.kind,
    digits(entry.amount),
    digits(entry.fee),
    digits(entry.change),
    entry.height ? String(entry.height) : "",
    entry.hash,
    plain(entry.labels.join(", ")),
    exact(entry.paymentId),
    entry.to.map((one) => (entry.to.length > 1 ? `${one.address} ${amountText(one.amount)}` : one.address)).join("; "),
    plain(account),
    plain(entry.note),
  ]);
  const text = [COLUMNS, ...lines].map((line) => line.map(cell).join(",") + "\r\n").join("");
  return "\uFEFF" + text; // the mark by which spreadsheet programs know UTF-8
}
