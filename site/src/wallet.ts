/** The open wallet: what it holds, sending, receiving, its history and its settings. */
import { AmountError, amountText, COIN, parseAmount } from "./amount";
import { App, LOCK_CHOICES, Screen } from "./app";
import { site } from "./config";
import { Child, h, put, write } from "./dom";
import {
  button,
  code,
  copyButton,
  count,
  field,
  forPasswordManagers,
  form,
  fromText,
  money,
  number,
  span,
  timeText,
  Wrong,
} from "./parts";
import type { Entry, Prepared, Sent, State } from "./protocol";
import { Problem } from "./session";

/** One of the parts under the balance. */
interface Panel {
  element: HTMLElement;
  update?(change: Partial<State>): void;
  leave?(): void; // another part takes its place
}

const SPENDABLE_AGE = 10; // blocks
const USUAL_FEE = COIN / 2n; // more than the largest transaction costs in ordinary times

export function walletScreen(app: App): Screen {
  const balance = h("p", { class: "balance" }),
    free = h("p"),
    others = h("p", { class: "hint" });
  const status = h("p", { class: "status" }),
    trouble = h("p", { class: "problem", role: "alert" });
  const spoken = h("p", { class: "unseen", role: "status" }); // only what a screen reader should say aloud
  const panels: Record<string, Panel> = {
    Send: sendPanel(app),
    Receive: receivePanel(app),
    History: historyPanel(app),
    Settings: settingsPanel(app),
  };
  const place = h("section");
  const tabs = Object.keys(panels).map((name) => button(name, () => open(name)));
  let current = "";
  const open = (name: string) => {
    if (current) panels[current].leave?.();
    current = name;
    tabs.forEach((tab) =>
      tab.textContent === name ? tab.setAttribute("aria-current", "page") : tab.removeAttribute("aria-current"),
    );
    place.setAttribute("aria-label", name);
    put(place, panels[name].element);
    panels[name].update?.(app.state!);
  };
  const speed = new Speed();

  const update = (change: Partial<State>) => {
    const state = app.state!;
    if (
      change.balance !== undefined ||
      change.unlocked !== undefined ||
      change.history ||
      change.height !== undefined
    ) {
      if (change.balance !== undefined) put(balance, money(state.balance));
      write(free, freeText(state));
      write(
        others,
        state.others > 0n
          ? `Other accounts of this wallet hold ${amountText(state.others)} OMB. This page works with the first account only; ombre-wallet-cli shows them all.`
          : "",
      );
    }
    speed.see(state);
    write(status, statusText(state, speed));
    if (change.phase) write(spoken, state.phase === "scanning" ? "Scanning the chain." : statusText(state, speed));
    write(trouble, state.trouble);
    if (current) panels[current].update?.(change);
  };
  update(app.state!);
  open("Receive");
  const clock = setInterval(() => {
    if (status.isConnected) write(status, statusText(app.state!, speed));
    else clearInterval(clock);
  }, 10_000);
  return {
    element: h(
      "main",
      {},
      h("h1", { tabIndex: -1, class: "name" }, app.state!.name),
      balance,
      free,
      others,
      status,
      spoken,
      trouble,
      h("nav", { aria: { label: "Wallet" } }, ...tabs),
      place,
    ),
    update,
  };
}

// --------------------------------------------------------------------------------------- where the wallet stands

/** How fast a scan goes, from the last minute and a half of it. */
class Speed {
  private seen: { at: number; height: number }[] = [];

  see(state: State): void {
    if (state.phase === "ready") this.seen = [];
    if (state.phase !== "scanning") return;
    const last = this.seen.at(-1);
    if (!last || state.height > last.height) this.seen.push({ at: Date.now(), height: state.height });
    while (this.seen.length > 1 && this.seen[1].at < Date.now() - 90_000) this.seen.shift();
  }

  /** The time that the rest of the scan takes, in ms, once there is enough to tell. Blocks come in large pieces. */
  left(state: State): number | undefined {
    const [first, last] = [this.seen[0], this.seen.at(-1)];
    if (!first || !last || Date.now() - first.at < 10_000 || last.height <= first.height) return undefined;
    return ((state.target - last.height) * (Date.now() - first.at)) / (last.height - first.height);
  }
}

function statusText(state: State, speed: Speed): string {
  switch (state.phase) {
    case "connecting":
      return "Looking for a node…";
    case "scanning": {
      const left = speed.left(state);
      return `Scanning the chain: block ${number(state.height)} of ${number(state.target)}${left === undefined ? "" : `, ${span(left)} left`}.`;
    }
    case "waiting":
      return `${state.problem} It is at block ${number(state.target)}, and the wallet goes on when it gets further.`;
    case "offline": {
      const elsewhere =
        location.origin === site.origin
          ? ""
          : ` This page was made for ${site.origin}, and its nodes answer pages of that address only.`;
      return `${state.problem}${elsewhere} The wallet keeps trying.`;
    }
    case "ready": {
      const age = Date.now() - state.checked; // it looks every 20 seconds
      return age < 90_000
        ? `Up to date at block ${number(state.height)}, through ${state.node}.`
        : `At block ${number(state.height)}, as ${state.node} said ${span(age)} ago.`;
    }
  }
}

/** How much can be spent now and when the rest can be; "" when everything can. */
function freeText(state: State): string {
  if (state.balance <= state.unlocked) return "";
  const last = (of: (entry: Entry) => number) => state.history.reduce((most, entry) => Math.max(most, of(entry)), 0);
  const blocks = Math.max(0, last((entry) => entry.unlocks) - state.height);
  const waits = state.history.some((entry) => !entry.height && !entry.failed);
  const until = last((entry) => entry.until) * 1000;
  const when =
    until > Date.now() + (waits ? SPENDABLE_AGE + 1 : blocks) * 60_000
      ? fromText(until)
      : waits
        ? `${SPENDABLE_AGE} blocks after its payment is in a block`
        : blocks > 0
          ? `within ${count(blocks, "block")}, ${span(blocks * 60_000)}`
          : "in a moment";
  return state.unlocked > 0n
    ? `${amountText(state.unlocked)} OMB can be spent now, the rest ${when}.`
    : `It can be spent ${when}.`;
}

// --------------------------------------------------------------------------------------- sending

function sendPanel(app: App): Panel {
  const early = h("p", { class: "hint" });
  const address = field(
    "To",
    h("textarea", { rows: 3, class: "address", autocomplete: "off", autocapitalize: "none", spellcheck: false }),
    "The receiver's whole address.",
  );
  const free = h("span");
  const amount = field(
    "Amount in OMB",
    h("input", { type: "text", inputMode: "decimal", autocomplete: "off", class: "amount" }),
    free,
  );
  const all = h("input", { type: "checkbox" });
  all.addEventListener("change", () => {
    amount.input.disabled = all.checked;
    amount.complain("");
  });
  const place = h("div");
  const element = h("div", {}, early, place);

  const write_ = form(
    [address.row, amount.row, h("label", { class: "check" }, all, h("span", {}, "Everything that can be spent now"))],
    "Check the payment",
    "Preparing the payment…",
    async () => {
      const to = address.input.value.replace(/\s/g, "");
      if (!to) throw new Wrong(address, "Enter the receiver's address.");
      let units: bigint | null = null;
      if (!all.checked) {
        try {
          units = parseAmount(amount.input.value);
        } catch (error) {
          throw error instanceof AmountError ? new Wrong(amount, error.message) : error;
        }
      }
      try {
        review(await app.session.call("prepare", to, units));
      } catch (error) {
        const about = error instanceof Problem ? error.about : "";
        throw about === "address"
          ? new Wrong(address, (error as Error).message)
          : about === "amount" && !all.checked
            ? new Wrong(amount, (error as Error).message)
            : error;
      }
    },
  );

  const start = () => {
    address.input.value = amount.input.value = "";
    all.checked = amount.input.disabled = false;
    put(place, write_);
  };

  const review = (payment: Prepared) => {
    const row = (name: string, ...what: Child[]) => h("div", {}, h("dt", {}, name), h("dd", {}, ...what));
    put(
      place,
      h("h2", {}, "Check the payment"),
      h(
        "dl",
        {},
        row(
          "To",
          code(payment.address),
          h("span", { class: "hint" }, "Compare it with the address that you were given."),
        ),
        row("Amount", money(payment.amount)),
        row("Fee", money(payment.fee)),
        row("Together", money(payment.amount + payment.fee)),
      ),
      payment.fee > BigInt(payment.count) * USUAL_FEE
        ? h(
            "p",
            { class: "problem" },
            "This fee is far higher than usual. The node suggests it, and it may be wrong or dishonest: do not send before you know why.",
          )
        : null,
      payment.count > 1
        ? h(
            "p",
            { class: "hint" },
            `It goes out as ${payment.count} transactions, because the coins came in many small pieces.`,
          )
        : null,
      form(
        [],
        `Send ${amountText(payment.amount)} OMB`,
        "Sending…",
        () =>
          app.finish("A payment was on its way: look at the history before you send it again.", async () =>
            sent(payment, await app.session.call("commit")),
          ),
        button("Change it", () => {
          void app.session.call("discard");
          put(place, write_);
        }),
      ),
    );
    place.querySelector<HTMLElement>("button")?.focus();
  };

  const sent = (payment: Prepared, { hashes, problem, unsure }: Sent) => {
    put(
      place,
      h(
        "h2",
        { tabIndex: -1 },
        !problem
          ? "Sent"
          : hashes.length
            ? `${hashes.length} of ${payment.count} transactions went out${unsure ? ", and one more may have" : ""}`
            : unsure
              ? "The payment may have gone out"
              : "The payment did not go through",
      ),
      h(
        "p",
        { class: problem ? "problem" : "lead" },
        problem ||
          `The payment of ${amountText(payment.amount)} OMB is on its way. The receiver sees it in a minute or two, and can spend it ${SPENDABLE_AGE} blocks later.`,
      ),
      hashes.length
        ? h(
            "ul",
            { class: "codes" },
            ...hashes.map((hash) =>
              h(
                "li",
                {},
                h("span", {}, "Transaction"),
                code(hash),
                copyButton("Copy", () => hash),
              ),
            ),
          )
        : null,
      h(
        "div",
        { class: "buttons" },
        hashes.length || unsure ? null : button("Back to the payment", () => put(place, write_)),
        button("Start a new payment", start),
      ),
    );
    place.querySelector<HTMLElement>("h2")?.focus();
  };

  start();
  return {
    element,
    update(change) {
      if (change.unlocked !== undefined)
        write(free, `${amountText(change.unlocked)} OMB can be spent now, the fee included.`);
      if (change.phase !== undefined)
        write(
          early,
          app.state!.phase === "ready" ? "" : "The wallet can send once it has scanned the chain to its end.",
        );
    },
  };
}

// --------------------------------------------------------------------------------------- receiving

function receivePanel(app: App): Panel {
  const main = h("div"),
    more = h("ul", { class: "codes" });
  const label = field(
    "What is the new address for?",
    h("input", { type: "text", maxLength: 60, autocomplete: "off" }),
    "Only you see this note.",
  );
  const make = form([label.row], "Make another address", "Making the address…", async () => {
    await app.session.call("newAddress", label.input.value.trim());
    label.input.value = "";
  });
  make.className = "aside";
  return {
    element: h(
      "div",
      {},
      main,
      h("h2", {}, "More addresses"),
      h(
        "p",
        {},
        "All of them belong to this wallet, and nobody can tell that they do. Give every payer a new one, and the note tells you who paid.",
      ),
      make,
      more,
    ),
    update(change) {
      if (!change.addresses) return;
      const [first, ...rest] = change.addresses;
      if (first)
        put(
          main,
          h("p", {}, "Give this address to whoever pays you:"),
          h("p", { class: "address" }, code(first.address)),
          copyButton("Copy the address", () => first.address, "main"),
        );
      put(
        more,
        ...rest.reverse().map((one) =>
          h(
            "li",
            {},
            h("span", {}, one.label || `Address ${one.index}`),
            code(one.address),
            copyButton("Copy", () => one.address),
          ),
        ),
      );
    },
  };
}

// --------------------------------------------------------------------------------------- history

const PAGE = 50; // entries shown at first, and with every "Show more"

function historyPanel(app: App): Panel {
  const list = h("ol", { class: "history" }),
    foot = h("div", { class: "buttons" });
  const open = new Set<string>();
  const rows = new Map<string, { drawn: string; element: HTMLElement }>();
  let shown = PAGE,
    drawnFoot = "";
  const draw = () => {
    const { history, height } = app.state!;
    const wanted = history.slice(0, shown).map((entry) => {
      const drawn = Object.values({ ...entry, to: entry.to.length, now: stage(entry, height) }).join(),
        old = rows.get(entry.hash);
      if (old?.drawn === drawn) return old.element;
      const element = row(entry, height, open);
      old?.element.replaceWith(element);
      rows.set(entry.hash, { drawn, element });
      return element;
    });
    // rows that stay are not touched, so that the one somebody reads keeps its place and its focus
    wanted.forEach((element, i) => {
      if (list.children[i] !== element) list.insertBefore(element, list.children[i] ?? null);
    });
    while (list.children.length > wanted.length) list.lastElementChild!.remove();
    const rest = history.length - shown;
    if (drawnFoot === `${history.length} ${shown}`) return;
    drawnFoot = `${history.length} ${shown}`;
    put(
      foot,
      rest > 0
        ? button(`Show ${Math.min(PAGE, rest)} more, of ${number(history.length)}`, () => {
            shown += PAGE;
            draw();
          })
        : null,
      history.length ? null : h("p", {}, "Nothing yet. Payments appear here as soon as the node hears of them."),
    );
  };
  return { element: h("div", {}, list, foot), update: draw };
}

const KINDS: Record<Entry["kind"], string> = {
  received: "Received",
  mined: "Mined",
  claim: "Moved over from the old chain",
  sent: "Sent",
  self: "Sent to this wallet",
};

const SIGNS = { received: "+", mined: "+", claim: "+", sent: "−", self: "" } as const; // to itself, it lost only the fee

/** What still has to happen to a transaction, or "". */
function stage(entry: Entry, height: number): string {
  if (entry.failed) return "It did not go through; the coins are still in the wallet.";
  if (!entry.height) return "Waits for a block.";
  const when =
    entry.until * 1000 > Date.now()
      ? fromText(entry.until * 1000)
      : entry.unlocks > height
        ? `in ${count(entry.unlocks - height, "block")}`
        : "";
  return when && `${entry.kind === "sent" ? "The receiver can spend it" : "Can be spent"} ${when}.`;
}

function row(entry: Entry, height: number, open: Set<string>): HTMLElement {
  const out = entry.kind === "sent" || entry.kind === "self";
  const line = (name: string, ...what: Child[]) => h("div", {}, h("dt", {}, name), h("dd", {}, ...what));
  const link = site.explorer
    ? h(
        "a",
        { href: `${site.explorer}/tx/${entry.hash}`, target: "_blank", rel: "noopener noreferrer" },
        "Show it in the explorer",
      )
    : null;
  const details = h(
    "details",
    { open: open.has(entry.hash) },
    h(
      "summary",
      {},
      h(
        "span",
        { class: "what" },
        KINDS[entry.kind],
        entry.notes.length ? ` for ${entry.notes.join(", ")}` : "",
        h(
          "span",
          { class: "hint" },
          entry.time ? timeText(entry.time * 1000) : "",
          stage(entry, height) ? h("em", {}, ` ${stage(entry, height)}`) : null,
        ),
      ),
      entry.amount === null
        ? h("span", { class: "hint" }, "amount not known")
        : entry.failed
          ? h("s", {}, money(entry.amount))
          : money(entry.amount, SIGNS[entry.kind]),
    ),
    h(
      "dl",
      {},
      line(
        "Transaction",
        code(entry.hash),
        copyButton("Copy", () => entry.hash),
        link,
      ),
      entry.height ? line("Block", number(entry.height)) : null,
      out && entry.fee !== null ? line("Fee", money(entry.fee)) : null,
      entry.amount === null
        ? line("Amount", "Not known. It spent coins from before the block that this wallet was restored from.")
        : null,
      ...entry.to.map((one) => line("To", code(one.address), entry.to.length > 1 ? money(one.amount) : null)),
    ),
  );
  details.addEventListener("toggle", () => {
    if (details.open) open.add(entry.hash);
    else open.delete(entry.hash);
  });
  return h("li", { class: entry.failed ? "failed" : "" }, details);
}

// --------------------------------------------------------------------------------------- settings

function save(name: string, bytes: Uint8Array): void {
  const address = URL.createObjectURL(new Blob([bytes as BlobPart], { type: "application/octet-stream" }));
  const link = h("a", { href: address, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(address), 60_000);
}

function settingsPanel(app: App): Panel {
  const words = h("div"),
    files = h("div");
  const password = field("Password", h("input", { type: "password", autocomplete: "current-password" }));
  const ask = form(
    [forPasswordManagers(app.state!.name), password.row],
    "Show the 25 words",
    "Opening them…",
    async () => {
      const { words: list, height } = await app.session.call("words", password.input.value);
      password.input.value = "";
      if (!ask.isConnected) return; // somebody went to another part of the wallet meanwhile
      put(
        words,
        h(
          "p",
          {},
          "Whoever has these words can take the coins. Look around before you go on, and write them on paper only.",
        ),
        h("ol", { class: "words", translate: false }, ...list.split(" ").map((word) => h("li", {}, word))),
        h("p", {}, "A restored wallet can start to scan at ", h("strong", {}, `block ${number(height)}`), "."),
        h(
          "div",
          { class: "buttons" },
          button("Hide them", () => put(words, ask)),
        ),
      );
    },
  );
  ask.className = "aside";
  put(words, ask);
  const exportFiles = form([], "Export the wallet files", "Preparing the files…", async () => {
    const { keys, cache } = await app.session.call("files");
    if (!exportFiles.isConnected) return;
    const name =
      app
        .state!.name.normalize("NFKD")
        .replace(/[^A-Za-z0-9]+/g, "-")
        .replace(/^-|-$/g, "") || "ombre-wallet";
    put(
      files,
      h(
        "p",
        {},
        "The keys file is enough to open the wallet elsewhere. With the second one, it does not have to scan the chain again.",
      ),
      h(
        "div",
        { class: "buttons" },
        button(`Save ${name}.keys`, () => save(`${name}.keys`, keys)),
        button(`Save ${name}`, () => save(name, cache)),
        button("Done", () => put(files, exportFiles)),
      ),
    );
  });
  exportFiles.className = "aside";
  put(files, exportFiles);
  const minutes = h(
    "select",
    { id: "lock-after" },
    ...LOCK_CHOICES.map((choice) =>
      h(
        "option",
        { value: String(choice), selected: choice === app.lockAfter },
        choice < 60 ? count(choice, "minute") : count(choice / 60, "hour"),
      ),
    ),
  );
  minutes.addEventListener("change", () => {
    app.lockAfter = Number(minutes.value);
  });
  const sure = h("input", { type: "checkbox" });
  const remove = form(
    [
      h(
        "label",
        { class: "check" },
        sure,
        h("span", {}, "I have the 25 words of this wallet, or I do not need it any more."),
      ),
    ],
    "Remove wallet",
    "Removing the wallet…",
    async () => {
      if (!sure.checked) throw new Problem("Tick the box first.");
      const name = app.state!.name;
      await app.finish("The wallet was being removed.", () => app.session.call("remove"));
      app.home(`${name} was removed from this browser.`);
    },
  );
  remove.className = "danger";
  return {
    element: h(
      "div",
      {},
      h("h2", {}, "The 25 words"),
      h(
        "p",
        {},
        "They are the backup of this wallet. This browser can lose its copy, for example when its data are cleared.",
      ),
      words,
      h("h2", {}, "Wallet files"),
      h("p", {}, "Ombre's other wallets can open them, with the password that this wallet has now."),
      files,
      h("h2", {}, "Automatic lock"),
      h(
        "div",
        { class: "field" },
        h("label", { htmlFor: "lock-after" }, "Lock the wallet when it was not used for"),
        minutes,
      ),
      h("h2", {}, "Remove this wallet from this browser"),
      h(
        "p",
        {},
        "Its files here are deleted. The coins stay on the chain, and only the 25 words, or files that you exported, can reach them.",
      ),
      remove,
    ),
    leave() {
      put(words, ask); // nobody should find the words here later
      put(files, exportFiles); // and the next export has what the wallet holds then
    },
  };
}
