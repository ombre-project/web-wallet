/** The open wallet: what it holds, where it stands, and its parts for sending, receiving, the history and settings. */
import { amountText } from "./amount";
import type { App, Panel, Screen } from "./app";
import { site } from "./config";
import { h, put, write } from "./dom";
import { historyPanel } from "./history";
import { button, count, fromText, money, named, number, span } from "./parts";
import { Account, Entry, SPENDABLE_AGE, State } from "./protocol";
import { receivePanel } from "./receive";
import { sendPanel } from "./send";
import { settingsPanel } from "./settings";

export function walletScreen(app: App): Screen {
  const name = h("h1", { tabIndex: -1, class: "name" }),
    balance = h("p", { class: "balance" }),
    free = h("p"),
    all = h("p", { class: "hint" });
  const status = h("p", { class: "status" }),
    trouble = h("p", { class: "problem", role: "alert" });
  const spoken = h("p", { class: "unseen", role: "status" }); // only what a screen reader should say aloud
  const watching = app.state!.kind === "watching";
  const settings = settingsPanel(app);
  const panels: Record<string, Panel> = {
    ...(watching ? {} : { Send: sendPanel(app) }),
    Receive: receivePanel(app),
    History: historyPanel(app),
    Settings: settings,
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
  const accounts = accountSwitch(app);
  const badge = h("p", { class: "badge", hidden: !watching }, "Watch-only (cannot send)");
  const unsure = h("span");
  const doubt = h(
    "p",
    { class: "doubt" },
    unsure,
    " ",
    button(
      "Read key images in",
      () => {
        open("Settings");
        settings.show("Key images");
      },
      "quiet",
    ),
  );
  const reminder = h(
    "p",
    { class: "reminder" },
    "There is no backup file of this wallet yet. ",
    button(
      "Make one",
      () => {
        open("Settings");
        settings.show("Backup file");
      },
      "quiet",
    ),
    " ",
    button("Not now", () => void app.session.call("noteBackup", false), "quiet"),
  );

  const update = (change: Partial<State>) => {
    const state = app.state!;
    if (change.name !== undefined) write(name, state.name);
    if (
      change.balance !== undefined ||
      change.unlocked !== undefined ||
      change.history ||
      change.height !== undefined
    ) {
      if (change.balance !== undefined) put(balance, money(state.balance));
      write(free, freeText(state));
    }
    if (change.accounts) {
      accounts.update(state);
      const sum = (of: (one: Account) => bigint) => state.accounts.reduce((all, one) => all + of(one), 0n);
      write(
        all,
        state.accounts.length > 1
          ? `All ${count(state.accounts.length, "account")} together hold ${amountText(sum((one) => one.balance))} OMB.`
          : "",
      );
      const blind = sum((one) => one.unsure);
      doubt.hidden = !blind;
      write(
        unsure,
        `${amountText(blind)} OMB ${state.accounts.length > 1 ? "in all accounts" : "of this"} may be spent already. This wallet sees what comes in; what is paid out, it sees only with key images.`,
      );
    }
    reminder.hidden = !state.remind || !state.history.length; // without a payment there is nothing to lose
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
      name,
      badge,
      accounts.element,
      balance,
      free,
      all,
      doubt,
      status,
      spoken,
      trouble,
      reminder,
      h("nav", { aria: { label: "Wallet" } }, ...tabs),
      place,
    ),
    update,
    leave: () => panels[current].leave?.(),
  };
}

/** The list to choose the account from; there is none in a wallet with one account. */
function accountSwitch(app: App): { element: HTMLElement; update(state: State): void } {
  const list = h("select", { id: "account" });
  const element = h("div", { class: "account" }, h("label", { htmlFor: "account" }, "Account"), list);
  let drawn = "";
  const update = ({ accounts, account }: State) => {
    element.hidden = accounts.length < 2;
    const texts = accounts.map((one) => `${named(one.name)}: ${amountText(one.balance)} OMB`);
    if (drawn !== texts.join("\n")) {
      drawn = texts.join("\n");
      put(list, ...texts.map((text, i) => h("option", { value: String(i) }, text)));
    }
    if (!list.disabled) list.value = String(account);
  };
  list.addEventListener("change", async () => {
    list.disabled = true;
    await app.session.call("chooseAccount", Number(list.value)).catch(() => {});
    list.disabled = false;
    if (app.state) update(app.state);
    list.focus();
  });
  return { element, update };
}

// --------------------------------------------------------------------------------------- where the wallet stands

/** How fast a scan goes, from the last minute and a half of it. */
class Speed {
  private seen: { at: number; height: number }[] = [];

  see(state: State): void {
    if (state.phase === "ready") this.seen = [];
    if (state.phase !== "scanning") return;
    const last = this.seen.at(-1);
    if (last && state.height < last.height) this.seen = []; // the wallet has begun again
    if (!last || state.height !== last.height) this.seen.push({ at: Date.now(), height: state.height });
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
  const node = state.node && new URL(state.node).host;
  switch (state.phase) {
    case "connecting":
      return "Looking for a node…";
    case "scanning": {
      const left = speed.left(state);
      return `Scanning the chain: block ${number(state.height)} of ${number(state.target)}${left === undefined ? "" : `, ${span(left)} left`}.`;
    }
    case "waiting":
      return `${state.problem} It is at block ${number(state.target)}, and the wallet waits for it.`;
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
        ? `Up to date at block ${number(state.height)}, through ${node}.`
        : `At block ${number(state.height)}, as ${node} said ${span(age)} ago.`;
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
