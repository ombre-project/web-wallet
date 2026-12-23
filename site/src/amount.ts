/**
 * Amounts of OMB. Everything is a bigint of atomic units, 10^9 to 1 OMB; a JavaScript number cannot hold every amount.
 */

export const COIN = 1_000_000_000n;
const DECIMALS = 9;
const SUPPLY = 1_000_000_000n * COIN; // MONEY_SUPPLY in Ombre's cryptonote_config.h: 10^18 atomic units

/** What is wrong with an amount that somebody typed, in words for them. */
export class AmountError extends Error {}

/** The atomic units of an amount as people type it: digits, and at most 9 decimals after a point. */
export function parseAmount(text: string): bigint {
  const typed = text.replace(/\s/g, "");
  if (typed === "") throw new AmountError("Enter an amount.");
  const parts = /^([0-9]*)(?:\.([0-9]*))?$/.exec(typed);
  if (!parts || !(parts[1] || parts[2])) {
    throw new AmountError("Write the amount with digits and a point for the decimals, such as 1250.5.");
  }
  const decimals = parts[2] ?? "";
  if (decimals.length > DECIMALS) throw new AmountError("An amount has at most 9 decimals.");
  const units = BigInt((parts[1] || "0") + decimals.padEnd(DECIMALS, "0"));
  if (units === 0n) throw new AmountError("The amount must be more than 0.");
  if (units > SUPPLY) throw new AmountError("That is more than all the OMB there will ever be.");
  return units;
}

/** The whole part and the 9 decimals of an amount, as strings of digits. */
export function splitAmount(units: bigint): { whole: string; decimals: string } {
  const digits = units.toString().padStart(DECIMALS + 1, "0");
  return { whole: digits.slice(0, -DECIMALS), decimals: digits.slice(-DECIMALS) };
}

/** An amount in a sentence, exact and without the zeros at its end: 1250.5 */
export function amountText(units: bigint): string {
  const { whole, decimals } = splitAmount(units);
  const shown = decimals.replace(/0+$/, "");
  return shown ? `${whole}.${shown}` : whole;
}
