/**
 * Payment links, as Ombre's wallets write and read them (wallet2::make_uri and parse_uri_impl):
 * ombre:<address>?tx_amount=12.5&recipient_name=...&tx_description=...
 */
import { AmountError, amountText, parseAmount } from "./amount";
import { Problem } from "./session";

const SCHEME = "ombre:";

export interface Link {
  address: string;
  amount: bigint | null; // null if the link leaves it open
  about: string; // what it says about the receiver and the payment
}

export const linkText = (address: string, amount: bigint | null = null) =>
  SCHEME + address + (amount ? `?tx_amount=${amountText(amount)}` : "");

export const isLink = (text: string) => text.trim().slice(0, SCHEME.length).toLowerCase() === SCHEME;

/** What a payment link asks for. */
export function readLink(text: string): Link {
  const damaged = (why: string) => new Problem(`This payment link is damaged: ${why}.`);
  const [, address, query] = /^([^?]*)\??(.*)$/s.exec(text.trim().slice(SCHEME.length))!;
  if (!/^[1-9A-HJ-NP-Za-km-z]{90,120}$/.test(address)) throw damaged("its address is not complete");
  const found = new Map<string, string>();
  for (const part of query.split("&").filter(Boolean)) {
    const [, name, value] = /^([^=]*)=(.*)$/s.exec(part) ?? [];
    if (!name || found.has(name)) throw damaged(`“${part}” cannot be read`);
    try {
      found.set(name, decodeURIComponent(value));
    } catch {
      throw damaged(`“${part}” cannot be read`);
    }
  }
  if (found.has("tx_payment_id"))
    throw new Problem("This link has a separate payment ID, which Ombre no longer has. Ask for an integrated address.");
  let amount: bigint | null = null;
  try {
    if (found.has("tx_amount")) amount = parseAmount(found.get("tx_amount")!);
  } catch (error) {
    throw error instanceof AmountError ? damaged(`its amount is “${found.get("tx_amount")}”`) : error;
  }
  const about = [found.get("recipient_name"), found.get("tx_description")].filter(Boolean).join(": ");
  return { address, amount, about };
}
