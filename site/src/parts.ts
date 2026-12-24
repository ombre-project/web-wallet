/** Pieces of the page that its screens share. */
import { splitAmount } from "./amount";
import { Child, h, write } from "./dom";
import type { Kind, State } from "./protocol";
import { Problem } from "./session";

// --------------------------------------------------------------------------------------- amounts, addresses, time

/** An amount with all 9 decimals: the digits in groups of three (spaced, so a copy holds only digits and the point),
 *  the zeros at the end in a lighter ink. */
export function money(units: bigint, sign: "" | "+" | "−" = ""): HTMLElement {
  const { whole, decimals } = splitAmount(units);
  const groups = whole.match(/^\d{1,3}(?=(?:\d{3})*$)|\d{3}/g)!.map((group) => h("span", { class: "group" }, group));
  const kept = decimals.replace(/0+$/, "");
  return h(
    "span",
    { class: "money" },
    sign,
    ...groups,
    h(
      "span",
      { class: "rest" },
      h("span", { class: kept ? "" : "zeros" }, "."),
      kept,
      h("span", { class: "zeros" }, decimals.slice(kept.length)),
    ),
    h("span", { class: "unit" }, "\u00a0OMB"),
  );
}

/** An address or a transaction's number, its two ends stressed: they are what people compare. */
export function code(text: string): HTMLElement {
  return h("code", {}, h("b", {}, text.slice(0, 6)), text.slice(6, -6), h("b", {}, text.slice(-6)));
}

/** A name that somebody has chosen, for the middle of a sentence. One in letters that run from right to left would take
 *  what stands beside it along, such as an amount: two characters that nobody sees keep it apart. */
export const named = (name: string) =>
  /[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/.test(name) ? `\u2068${name}\u2069` : name;

/** Whose an address is that the wallet has itself; `account` is its account there, and `of` how many the wallet has. */
export const ownText = (account: string, of: number) =>
  of > 1 ? `Your own account “${named(account)}”.` : "An address of this wallet.";

/** What brings a wallet back, by what it is made of. */
export const SOURCES: Record<Kind, string> = {
  words: "25 words",
  keys: "keys",
  watching: "address and view key",
};

export const count = (n: number, one: string, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;
export const number = (n: number) => n.toLocaleString("en-US");

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric" });
const minute = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "long",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const YEAR = 365.25 * 24 * 3600; // seconds
export const dayText = (ms: number) => day.format(ms);
/** A moment, or "" for one that no calendar has: the times of blocks and payments are what others wrote there. */
export const timeText = (ms: number) => (Math.abs(ms) <= 8.64e15 ? minute.format(ms) : "");
/** When something can happen that has to wait until `ms`. */
export const fromText = (ms: number) =>
  ms - Date.now() < 100 * YEAR * 1000 ? `from ${timeText(ms)} on` : "in more than a hundred years";

/** A stretch of time in words, rounded: "about 3 minutes". */
export function span(ms: number): string {
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return "less than a minute";
  if (seconds < 90 * 60) return `about ${count(Math.round(seconds / 60), "minute")}`;
  if (seconds < 48 * 3600) return `about ${count(Math.round(seconds / 3600), "hour")}`;
  if (seconds < 2 * YEAR) return `about ${count(Math.round(seconds / 86_400), "day")}`;
  return `about ${count(Math.round(seconds / YEAR), "year")}`;
}

// --------------------------------------------------------------------------------------- buttons

export function button(label: string, act: () => void, kind = ""): HTMLButtonElement {
  return h("button", { type: "button", class: kind, onclick: act }, label);
}

export const buttons = (...inside: Child[]) => h("div", { class: "buttons" }, ...inside);

/** A button that copies a text and says so. */
export function copyButton(label: string, text: () => string, kind = ""): HTMLButtonElement {
  const copy = button(
    label,
    async () => {
      try {
        await navigator.clipboard.writeText(text());
        copy.textContent = "Copied";
      } catch {
        copy.textContent = "Select it and copy it by hand";
      }
      setTimeout(() => {
        copy.textContent = label;
      }, 2500);
    },
    kind,
  );
  copy.setAttribute("aria-live", "polite");
  return copy;
}

// --------------------------------------------------------------------------------------- files

/** Hands a file to the browser, which saves it where it saves downloads. */
export function saveFile(name: string, data: BlobPart, type = "application/octet-stream"): void {
  const address = URL.createObjectURL(new Blob([data], { type }));
  const link = h("a", { href: address, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(address), 60_000);
}

/** A wallet's name as part of a file's name: letters and digits, of any language. */
export const fileName = (name: string) =>
  name
    .normalize("NFC")
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, "-")
    .replace(/^-|-$/g, "") || "ombre-wallet";

// --------------------------------------------------------------------------------------- forms

type Input = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

export interface Field<I extends Input = HTMLInputElement> {
  row: HTMLElement;
  input: I;
  complain(problem: string): void;
}

let fields = 0;

/** A labelled input with an explanation under it and a place for what is wrong with it. */
export function field<I extends Input>(label: string, input: I, hint: Child = null): Field<I> {
  const id = `field-${++fields}`;
  const explanation = hint ? h("p", { class: "hint", id: `${id}-hint` }, hint) : null;
  const problem = h("p", { class: "problem", id: `${id}-problem` });
  input.id = id;
  input.setAttribute("aria-describedby", `${hint ? `${id}-hint ` : ""}${id}-problem`);
  const complain = (text: string) => {
    write(problem, text);
    if (text) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
  };
  input.addEventListener("input", () => complain(""));
  return {
    row: h("div", { class: "field" }, h("label", { htmlFor: id }, label), explanation, input, problem),
    input,
    complain,
  };
}

/** A field for what people copy and do not write: an address, a key, a proof. */
export function copiedField(label: string, rows: number, hint: Child = null): Field<HTMLTextAreaElement> {
  const one = field(
    label,
    h("textarea", {
      ...{ rows, class: "address", translate: false },
      ...{ autocomplete: "off", autocapitalize: "none", spellcheck: false },
    }),
    hint,
  );
  one.input.setAttribute("data-gramm", "false"); // a writing assistant would send it to its server
  return one;
}

/** A question with a few answers to choose from, the first one at the start. An answer can bring a field along, which
 *  shows while it is the chosen one. */
export function answers<T extends string>(
  question: string,
  all: { value: T; label: string; hint: string; more?: Field<any> }[],
): { row: HTMLElement; chosen(): T } {
  const name = `answer-${++fields}`;
  const rows = all.map(({ value, label, hint, more }, i) => {
    const radio = h("input", { type: "radio", name, value, checked: i === 0 });
    const text = h("label", {}, radio, h("span", {}, label, h("span", { class: "hint" }, hint)));
    return { value, radio, row: h("div", { class: "choice" }, text, more?.row) };
  });
  const follow = () => rows.forEach(({ radio, row }) => row.classList.toggle("chosen", radio.checked));
  rows.forEach(({ radio }) => radio.addEventListener("change", follow));
  follow();
  return {
    row: h("fieldset", { class: "choices" }, h("legend", {}, question), ...rows.map(({ row }) => row)),
    chosen: () => rows.find(({ radio }) => radio.checked)!.value,
  };
}

/** A list to choose one of: `options` are pairs of a value and what people read. */
export function choice(options: [value: string, text: string][], chosen: string): HTMLSelectElement {
  return h("select", {}, ...options.map(([value, text]) => h("option", { value, selected: value === chosen }, text)));
}

/** What is wrong with one field of a form. */
export class Wrong extends Problem {
  constructor(
    readonly at: Field<any>,
    text: string,
  ) {
    super(text);
  }
}

/** A form that does one thing. While it runs, the form waits and its button says what is going on (`say` changes that);
 *  a problem is said at its field, or above the button. style.css knows two classes for forms that are not a screen's
 *  main purpose, "aside" (see aside()) and "danger". */
export function form(
  rows: Child[],
  send: string,
  busy: string,
  act: (say: (what: string) => void) => Promise<void>,
  ...others: Child[]
): HTMLFormElement {
  const problem = h("p", { class: "problem", role: "alert" });
  const go = h("button", { type: "submit", class: "main" }, send);
  const all = h("fieldset", {}, ...rows, problem, h("div", { class: "buttons" }, go, ...others));
  const whole = h("form", { noValidate: true, autocomplete: "off" }, all);
  whole.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (all.disabled) return;
    write(problem, "");
    all.disabled = true;
    go.textContent = busy;
    try {
      await act((what) => {
        go.textContent = what;
      });
    } catch (error) {
      all.disabled = false;
      if (error instanceof Wrong) {
        error.at.complain(error.message);
        error.at.input.focus();
      } else {
        write(problem, error instanceof Error ? error.message : String(error));
      }
    } finally {
      all.disabled = false;
      go.textContent = send;
    }
  });
  return whole;
}

/** A form that is not the main purpose of its screen. */
export function aside(...given: Parameters<typeof form>): HTMLFormElement {
  const one = form(...given);
  one.className = "aside";
  return one;
}

/** A part of a screen that is folded away until somebody opens it; `hint` says what it is for. */
export function fold(title: string, hint: string, ...inside: Child[]): HTMLDetailsElement {
  const about = hint ? h("span", { class: "hint" }, hint) : null;
  return h("details", { class: "fold" }, h("summary", {}, h("span", {}, title), about), h("div", {}, ...inside));
}

/** A text to hand on to somebody, shown as it is copied. */
export function toHandOn(title: string, hint: string, text: string): HTMLElement {
  const shown = field(
    title,
    h("textarea", { readOnly: true, rows: 3, class: "given", value: text, translate: false }),
    hint,
  );
  return h("div", {}, shown.row, buttons(copyButton("Copy", () => text)));
}

/** The wallet's name beside its password, for programs that keep passwords; people do not see it. */
export const forPasswordManagers = (name: string) =>
  h("input", {
    type: "text",
    autocomplete: "username",
    value: name,
    readOnly: true,
    hidden: true,
    aria: { label: "Name" },
  });

/** An update() that keeps the name beside a password what the wallet is called now. */
export const following = (name: HTMLInputElement) => (change: Partial<State>) => {
  if (change.name !== undefined) name.value = change.name;
};

export const passwordField = (label = "Password") =>
  field(label, h("input", { type: "password", autocomplete: "current-password" }));

const MIN_PASSWORD = 12;
export const isShort = (password: string) => [...password].length < MIN_PASSWORD;

/** Two fields for a password that is to protect a wallet in this browser, and what they hold once they are right. */
export function newPasswordFields(label: string): { rows: HTMLElement[]; read(): string } {
  const first = field(
    label,
    h("input", { type: "password", autocomplete: "new-password" }),
    `At least ${MIN_PASSWORD} characters. It locks the wallet in this browser, and nobody can reset it. A few unrelated words are easy to keep and hard to guess.`,
  );
  const second = field(`${label} again`, h("input", { type: "password", autocomplete: "new-password" }));
  return {
    rows: [first.row, second.row],
    read() {
      if (isShort(first.input.value))
        throw new Wrong(first, `This password is too short: it needs ${MIN_PASSWORD} characters.`);
      if (second.input.value !== first.input.value) throw new Wrong(second, "The two passwords differ.");
      return first.input.value;
    },
  };
}

/** The name and the password of a new wallet. */
export function newWalletFields(name: string): { rows: HTMLElement[]; read(): { name: string; password: string } } {
  const title = field(
    "Name",
    h("input", { type: "text", value: name, maxLength: 40, dir: "auto", autocomplete: "username", spellcheck: false }),
    "Only for you, to tell your wallets apart in this browser.",
  );
  const password = newPasswordFields("Password");
  return {
    rows: [title.row, ...password.rows],
    read() {
      const chosen = title.input.value.trim();
      if (!chosen) throw new Wrong(title, "Give the wallet a name.");
      return { name: chosen, password: password.read() };
    },
  };
}

// --------------------------------------------------------------------------------------- the band

const CELLS = 48;

/** The band at the top: a strip dyed from pale to dark. With a wallet open it is the chain, and the dyed part is what
 *  the wallet has scanned. */
export class Band {
  private readonly cells = Array.from({ length: CELLS }, (_, i) => {
    const cell = h("i", { class: "dyed" });
    cell.style.setProperty("--shade", String(i / (CELLS - 1)));
    return cell;
  });
  readonly element = h("div", { class: "band" }, ...this.cells);

  /** `part` from 0 to 1, or undefined for the whole strip when no wallet is open. */
  show(part?: number): void {
    const dyed = part === undefined ? CELLS : part >= 1 ? CELLS : Math.min(CELLS - 1, Math.floor(part * CELLS));
    this.cells.forEach((cell, i) => {
      cell.className = i < dyed ? "dyed" : "";
    });
    if (part === undefined) {
      for (const name of ["role", "aria-label", "aria-valuenow"]) this.element.removeAttribute(name);
    } else {
      this.element.setAttribute("role", "progressbar");
      this.element.setAttribute("aria-label", "Part of the chain that the wallet has scanned");
      this.element.setAttribute("aria-valuenow", String(Math.floor(part * 100)));
    }
  }
}
