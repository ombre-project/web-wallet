/** The settings of the page, which hold for every wallet in this browser: preferences and nodes. */
import type { App, Panel, Screen } from "./app";
import { site } from "./config";
import { Child, h, put, write } from "./dom";
import { aside, button, buttons, choice, count, field, fold, number, saveFile, Wrong } from "./parts";
import {
  DEFAULTS,
  LOCK_CHOICES,
  nodeAddress,
  nodeOrder,
  Preferences,
  preferencesFile,
  readPreferencesFile,
  THEMES,
} from "./preferences";
import type { Report, Speed } from "./protocol";
import { SPEED_TEXTS } from "./send";
import { Problem } from "./session";

const THEME_TEXTS = { system: "As on this device", light: "Light", dark: "Dark" };

export function preferencesPart(app: App): Panel {
  const choices = h("div"),
    said = h("p", { role: "status" }),
    reset = h("div");
  let drawn: Preferences | undefined;
  const draw = () => {
    const now = (drawn = app.preferences);
    const theme = field(
      "Colours",
      choice(
        THEMES.map((one) => [one, THEME_TEXTS[one]]),
        now.theme,
      ),
    );
    const lock = field(
      "Lock the wallet when it was not used for",
      choice(
        LOCK_CHOICES.map((one) => [String(one), one < 60 ? count(one, "minute") : count(one / 60, "hour")]),
        String(now.lockAfter),
      ),
    );
    const speed = field("Fee of a new payment", choice(SPEED_TEXTS, now.speed), "Each payment can still have another.");
    const choose = (change: Partial<Preferences>) => {
      drawn = undefined; // the list that somebody has at hand stays as it is
      app.prefer(change);
      drawn = app.preferences;
    };
    theme.input.addEventListener("change", () => choose({ theme: theme.input.value as Preferences["theme"] }));
    lock.input.addEventListener("change", () => choose({ lockAfter: Number(lock.input.value) }));
    speed.input.addEventListener("change", () => choose({ speed: speed.input.value as Speed }));
    put(choices, theme.row, lock.row, speed.row);
  };
  draw();

  const file = field(
    "Open a settings file",
    h("input", { type: "file", accept: ".json" }),
    "Its settings take the place of the ones here.",
  );
  file.input.addEventListener("change", async () => {
    const [chosen] = file.input.files ?? [];
    if (!chosen) return;
    try {
      app.prefer(readPreferencesFile(await chosen.text()));
      write(said, "The settings of the file are in use now.");
    } catch (error) {
      write(said, "");
      file.complain((error as Error).message);
    }
    file.input.value = "";
  });
  const ask = button("Reset the settings", () =>
    put(
      reset,
      h(
        "p",
        {},
        "Colours, locking, fee and the nodes that you added go back to what they were at first. Your wallets, keys and coins are not touched.",
      ),
      buttons(
        button("Reset them", () => {
          app.prefer(DEFAULTS);
          put(reset, ask);
          write(said, "The settings are as they were at first.");
        }),
        button("Keep them", () => put(reset, ask)),
      ),
    ),
  );
  put(reset, ask);
  return {
    element: fold(
      "Preferences",
      "Colours, automatic lock, fee, and these settings as a file.",
      choices,
      h(
        "p",
        {},
        "The settings, and the nodes that you added, fit into a small file for another browser. It holds no keys, words or passwords.",
      ),
      buttons(
        button("Save the settings", () =>
          saveFile("ombre-settings.json", preferencesFile(app.preferences), "application/json"),
        ),
      ),
      file.row,
      reset,
      said,
    ),
    update() {
      if (drawn && drawn !== app.preferences) draw(); // reset, from a file, or from another tab
    },
  };
}

const LOCAL_PORT = { mainnet: 19749, testnet: 29749, stagenet: 39749 }[site.network]; // ombred's restricted RPC

export function nodesPart(app: App): Panel {
  const list = h("ul", { class: "nodes" }),
    waits = h("div"),
    tools = h("div");
  const reports = new Map<string, Report>(),
    hints = new Map<string, HTMLElement>(); // the lines with what about() says of each node
  const host = (node: string) => new URL(node).host;
  const own = () => app.preferences.nodes;
  let editing = "", // the node whose address is being changed
    used = "", // the node in use, as drawn
    drawn = ""; // the person's own nodes and the first one, as drawn
  const wanted = () => JSON.stringify([own(), app.preferences.first]);

  /** Takes a new list of the person's own nodes; update() draws it then. */
  const take = (nodes: Preferences["nodes"], first = app.preferences.first) => {
    editing = drawn = "";
    app.prefer({ nodes, first: [...nodes.map((one) => one.url), ...site.nodes].includes(first) ? first : "" });
  };

  /** The address in a field, once it is one that can be added. */
  const read = (at: ReturnType<typeof field<HTMLInputElement>>, before = "") => {
    try {
      const url = nodeAddress(at.input.value);
      if (url !== before && [...site.nodes, ...own().map((one) => one.url)].includes(url))
        throw new Problem("This node is in the list already.");
      return url;
    } catch (error) {
      throw new Wrong(at, (error as Error).message);
    }
  };

  /** Draws the list, and asks each node how it is. */
  const ask = () => {
    reports.clear();
    draw();
    const { session } = app;
    for (const url of app.nodes)
      void session.call("survey", url).then(
        (report) => {
          if (session !== app.session) return; // another one runs by now
          reports.set(url, report);
          const hint = hints.get(url);
          if (hint) write(hint, about(url));
        },
        () => {},
      );
  };

  /** What there is to say about a node. */
  const about = (url: string) => {
    const mine = own().find((one) => one.url === url);
    const whose = mine ? "Added by you." : "Belongs to this page.";
    if (mine && !mine.on) return `${whose} Switched off.`;
    if (!app.nodes.includes(url)) return `${whose} Waits until the wallet is opened again.`;
    const report = reports.get(url);
    if (!report) return `${whose} Asking it…`;
    if (!report.problem) return `${whose} It is at block ${number(report.height)}.`;
    const problem = `${whose} ${report.problem.replace(host(url), "It")}`;
    return mine && problem.endsWith("answer.")
      ? `${problem} It may be off, or not allow this page (see below).`
      : problem;
  };

  const row = (url: string, order: string[]) => {
    const mine = own().find((one) => one.url === url);
    const change = (to: { url: string; on: boolean }) => own().map((one) => (one.url === url ? to : one));
    const edit = () => {
      const address = field(
        "Address of the node",
        h("input", { type: "text", value: url, spellcheck: false, autocapitalize: "none", autocomplete: "off" }),
      );
      return aside(
        [address.row],
        "Save the address",
        "Saving the address…",
        async () => {
          const next = read(address, url),
            { first } = app.preferences;
          take(change({ url: next, on: mine!.on }), first === url ? next : first);
        },
        button("Cancel", () => {
          editing = "";
          draw();
        }),
      );
    };
    // the open wallet has another one, because this one did not answer once
    const passed = used !== "" && url !== used && app.nodes.includes(url);
    const acts: Child[] = [
      order.includes(url) && (order[0] !== url || passed) ? button("Use it first", () => take(own(), url)) : null,
    ];
    if (mine)
      acts.push(
        button(mine.on ? "Switch off" : "Switch on", () => take(change({ url, on: !mine.on }))),
        button("Change", () => {
          editing = url;
          draw();
        }),
        button("Remove", () => take(own().filter((one) => one !== mine))),
      );
    const hint = h("span", { class: "hint" }, about(url));
    hints.set(url, hint);
    return h(
      "li",
      {},
      h("strong", {}, host(url), url === used ? h("em", {}, " in use") : null),
      hint,
      editing === url ? edit() : buttons(...acts),
    );
  };

  const draw = () => {
    used = app.state?.node ?? "";
    drawn = wanted();
    const order = nodeOrder(app.preferences, true);
    const off = own().filter((one) => !one.on);
    put(list, ...[...order, ...off.map((one) => one.url)].map((url) => row(url, order)));
    put(
      waits,
      ...(app.nodesWait
        ? [
            h(
              "p",
              {},
              "For safety, the open wallet can reach only the nodes that belong to this page. Lock it and open it again, and it can use yours.",
            ),
            buttons(button("Lock and open again", () => void app.lock("", true))),
          ]
        : []),
    );
    const again = button(app.state ? "Refresh now" : "Ask them again", () => {
      if (app.state) void app.session.call("look");
      ask();
    });
    const next = button("Try the next node", () => void app.session.call("nextNode").catch(() => {}));
    put(tools, buttons(again, app.state && app.nodes.length > 1 ? next : null));
  };

  const address = field(
    "Address of another node",
    h("input", { type: "text", spellcheck: false, autocapitalize: "none", autocomplete: "off" }),
    `An Ombre node with https://, or http://127.0.0.1:${LOCAL_PORT} on this computer. Its ombred must allow this page: --rpc-access-control-origins ${site.origin}`,
  );
  const add = aside([address.row], "Add this node", "Adding the node…", async () => {
    const url = read(address);
    address.input.value = "";
    take([...own(), { url, on: true }], url);
  });
  const element = fold(
    "Nodes",
    "Where the wallet gets its blocks and hands in its payments.",
    h(
      "p",
      {},
      "The wallet takes the first one that answers, from the top. A node sees your internet address and when you pay, but not your balance or your addresses.",
    ),
    list,
    waits,
    tools,
    add,
  );
  element.addEventListener("toggle", () => {
    if (element.open) ask();
  });
  return {
    element,
    update() {
      if (!element.open || editing) return;
      if (drawn !== wanted()) ask();
      else if (used !== (app.state?.node ?? "")) draw();
    },
    leave() {
      if (!editing) return;
      editing = ""; // as long as an address is being written, the list does not change under it
      draw();
    },
  };
}

/** The settings of the page, on their own while no wallet is open. */
export function pageSettingsScreen(app: App): Screen {
  const parts = [preferencesPart(app), nodesPart(app)];
  return {
    element: h(
      "main",
      {},
      h("h1", { tabIndex: -1 }, "Settings of this page"),
      ...parts.map((part) => part.element),
      buttons(button("Back", () => app.home())),
    ),
    update: (change) => parts.forEach((part) => part.update?.(change)),
  };
}
