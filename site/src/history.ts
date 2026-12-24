/** The history of the open wallet's account: its transactions, notes on them, search and export. */
import type { App, Panel } from "./app";
import { site } from "./config";
import { historyTable } from "./csv";
import { Child, h, put, write } from "./dom";
import {
  aside,
  button,
  choice,
  code,
  copyButton,
  count,
  field,
  fileName,
  fold,
  fromText,
  money,
  named,
  number,
  ownText,
  saveFile,
  timeText,
} from "./parts";
import { provingPart } from "./proofs";
import type { Entry } from "./protocol";

const PAGE = 50; // entries shown at first, and with every "Show more"

const KINDS: Record<Entry["kind"], string> = {
  received: "Received",
  mined: "Mined",
  claim: "Moved over from the old chain",
  sent: "Sent",
  self: "Sent to this wallet",
};

const SIGNS = { received: "+", mined: "+", claim: "+", sent: "−", self: "" } as const; // to itself, it lost only the fee

const FILTERS: Record<string, (entry: Entry) => boolean> = {
  all: () => true,
  received: ({ kind }) => kind !== "sent" && kind !== "self",
  sent: ({ kind }) => kind === "sent" || kind === "self",
  waiting: ({ height, failed }) => !height && !failed,
};

/** What still has to happen to a transaction, or "". */
export function stage(entry: Entry, height: number): string {
  if (entry.failed) return "It did not go through; the coins are still in the wallet.";
  if (!entry.height) return "Waits for a block.";
  const blocks = Math.max(0, entry.unlocks - height);
  const when =
    entry.until * 1000 > Date.now() + blocks * 60_000 // whichever takes longer
      ? fromText(entry.until * 1000)
      : blocks
        ? `in ${count(blocks, "block")}`
        : "";
  return when && `${entry.kind === "sent" ? "The receiver can spend it" : "Can be spent"} ${when}.`;
}

/** One transaction in the list. What changes is written anew; the note that somebody writes stays under their hands. */
class Row {
  readonly element: HTMLElement;
  private drawn = "";
  private known = ""; // the note as the wallet has it
  private readonly summary = h("summary");
  private readonly facts = h("dl");
  private readonly note = field(
    "Note",
    h("textarea", { rows: 2, maxLength: 1000, dir: "auto", class: "note" }),
    "Only you see it. The wallet keeps it, encrypted.",
  );
  private readonly proofs: ReturnType<typeof provingPart>;

  constructor(app: App, hash: string) {
    const stamp = () => {
      const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60_000).toISOString();
      const { input } = this.note;
      input.setRangeText(`${now.slice(0, 10)} ${now.slice(11, 16)} `, input.selectionStart, input.selectionEnd, "end");
      input.focus();
    };
    const keep = aside(
      [this.note.row],
      "Save the note",
      "Saving the note…",
      () => {
        this.note.input.value = this.note.input.value.trim();
        return app.session.call("writeNote", hash, this.note.input.value);
      },
      button("Insert date and time", stamp),
    );
    this.proofs = provingPart(app, hash);
    this.element = h("li", {}, h("details", {}, this.summary, this.facts, keep, this.proofs.element));
  }

  /** Puts away what was made here. */
  leave(): void {
    this.proofs.leave();
  }

  /** `accounts` is how many the wallet has, and `watching` whether it can only watch. */
  update(entry: Entry, height: number, accounts: number, watching: boolean): void {
    const now = stage(entry, height),
      drawn = [
        now,
        accounts,
        ...Object.values(entry).map((value) => (Array.isArray(value) ? JSON.stringify(value, text) : value)),
      ].join("\n");
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    this.element.className = entry.failed ? "failed" : "";
    this.proofs.element.hidden = watching || entry.failed || !FILTERS.sent(entry);
    put(
      this.summary,
      h(
        "span",
        { class: "what" },
        KINDS[entry.kind],
        entry.labels.length ? ` for ${entry.labels.map(named).join(", ")}` : "",
        entry.paymentId ? ` with payment ID ${entry.paymentId}` : "",
        entry.from ? ` from ${named(entry.from)}` : "",
        entry.to.some((one) => one.account) && entry.kind === "sent" ? ` to ${names(entry)}` : "",
        h(
          "span",
          { class: "hint" },
          entry.time ? timeText(entry.time * 1000) : "",
          now ? h("em", {}, ` ${now}`) : null,
        ),
        entry.note ? h("span", { class: "written", dir: "auto" }, entry.note) : null,
      ),
      entry.amount === null
        ? h("span", { class: "hint" }, "amount not known")
        : entry.failed
          ? h("s", {}, money(entry.amount))
          : money(entry.amount, SIGNS[entry.kind]),
    );
    put(this.facts, ...facts(entry, accounts));
    if (this.note.input.value === this.known) this.note.input.value = entry.note;
    this.known = entry.note;
  }
}

const text = (_: string, value: unknown) => (typeof value === "bigint" ? String(value) : value);

/** The own accounts that a payment went to, and how many others. */
function names(entry: Entry): string {
  const own = [...new Set(entry.to.map((one) => one.account).filter(Boolean))];
  const others = entry.to.filter((one) => !one.account).length;
  return [...own.map(named), ...(others ? [count(others, "other")] : [])].join(", ");
}

/** What an opened row tells; `accounts` is how many the wallet has. */
function facts(entry: Entry, accounts: number): Child[] {
  const line = (name: string, ...what: Child[]) => h("div", {}, h("dt", {}, name), h("dd", {}, ...what));
  const link = site.explorer
    ? h(
        "a",
        { href: `${site.explorer}/tx/${entry.hash}`, target: "_blank", rel: "noopener noreferrer" },
        "Show it in the explorer",
      )
    : null;
  return [
    line(
      "Transaction",
      code(entry.hash),
      copyButton("Copy", () => entry.hash),
      link,
    ),
    entry.height ? line("Block", number(entry.height)) : null,
    FILTERS.sent(entry) && entry.fee !== null ? line("Fee", money(entry.fee)) : null,
    entry.amount === null
      ? line("Amount", "Not known. It spent coins from before the block that this wallet was restored from.")
      : null,
    ...entry.to.map((one) =>
      line(
        "To",
        code(one.address),
        one.account ? h("span", { class: "hint" }, ownText(one.account, accounts)) : null,
        entry.to.length > 1 ? money(one.amount) : null,
      ),
    ),
  ];
}

export function historyPanel(app: App): Panel {
  const list = h("ol", { class: "history" }),
    foot = h("div", { class: "buttons" }),
    found = h("p", { class: "hint", role: "status" });
  const rows = new Map<string, Row>();
  let shown = PAGE,
    drawnFoot = "";

  const kind = field(
    "Show",
    choice(
      [
        ["all", "All payments"],
        ["received", "Received"],
        ["sent", "Sent"],
        ["waiting", "Waiting for a block"],
      ],
      "all",
    ),
  );
  const words = field(
    "Search",
    h("input", { type: "search", dir: "auto", autocomplete: "off", spellcheck: false }),
    "In notes, names, payment IDs, addresses that you paid, and transaction numbers.",
  );
  const matching = () => {
    const wanted = words.input.value.trim().toLowerCase();
    return app.state!.history.filter(FILTERS[kind.input.value]).filter((entry) => {
      const { hash, note, labels, paymentId, from, to } = entry;
      return [hash, note, paymentId, from, ...labels, ...to.flatMap((one) => [one.address, one.account])].some((one) =>
        one.toLowerCase().includes(wanted),
      );
    });
  };
  const save = button("Save them as a table (CSV)", () => {
    const { accounts, account, name } = app.state!;
    const day = new Date().toISOString().slice(0, 10);
    const table = historyTable(matching(), accounts[account].name);
    const file = [fileName(name), ...(accounts.length > 1 ? [fileName(accounts[account].name)] : []), day].join("-");
    saveFile(`${file}.csv`, table, "text/csv;charset=utf-8");
  });
  const tools = fold("Search and export", "", h("div", { class: "pair" }, kind.row, words.row), found, save);

  const draw = () => {
    const { history, height, accounts, kind } = app.state!,
      all = matching();
    const wanted = all.slice(0, shown).map((entry) => {
      const row = rows.get(entry.hash) ?? new Row(app, entry.hash);
      rows.set(entry.hash, row);
      row.update(entry, height, accounts.length, kind === "watching");
      return row.element;
    });
    // rows that stay are not touched, so that the one somebody reads keeps its place and its focus
    wanted.forEach((element, i) => {
      if (list.children[i] !== element) list.insertBefore(element, list.children[i] ?? null);
    });
    while (list.children.length > wanted.length) list.lastElementChild!.remove();
    tools.hidden = !history.length;
    write(
      found,
      `${count(all.length, "payment")}${all.length < history.length ? ` of ${number(history.length)}` : ""}.`,
    );
    save.disabled = !all.length;
    const rest = all.length - shown;
    if (drawnFoot === `${history.length} ${all.length} ${shown}`) return;
    drawnFoot = `${history.length} ${all.length} ${shown}`;
    put(
      foot,
      rest > 0
        ? button(`Show ${Math.min(PAGE, rest)} more, of ${number(all.length)}`, () => {
            shown += PAGE;
            draw();
          })
        : null,
      history.length ? null : h("p", {}, "Nothing yet. Payments appear here as soon as the node hears of them."),
      history.length && !all.length ? h("p", {}, "No payment fits.") : null,
    );
  };
  for (const [input, event] of [
    [kind.input, "change"],
    [words.input, "input"],
  ] as const)
    input.addEventListener(event, () => {
      shown = PAGE;
      draw();
    });
  return {
    element: h("div", {}, tools, list, foot),
    update: draw,
    leave: () => rows.forEach((row) => row.leave()),
  };
}
