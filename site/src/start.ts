/** The screens before a wallet is open: the wallets of this browser, a new one, one from its 25 words, its keys or files. */
import type { App, Screen } from "./app";
import { readBackup } from "./backup";
import { site } from "./config";
import { h, put } from "./dom";
import {
  answers,
  button,
  copiedField,
  dayText,
  Field,
  field,
  fold,
  form,
  forPasswordManagers,
  isShort,
  named,
  newPasswordFields,
  newWalletFields,
  number,
  SOURCES,
  Wrong,
} from "./parts";
import type { From, Kind, Words } from "./protocol";
import { Problem } from "./session";
import { holdWallet, Info, listWallets, removeWallet } from "./store";

const screen = (...children: (Node | string | null)[]): Screen => ({ element: h("main", {}, ...children) });
const title = (text: string) => h("h1", { tabIndex: -1 }, text);

export async function startScreen(app: App): Promise<Screen> {
  let wallets: Info[] = [],
    problem = "";
  try {
    wallets = await listWallets(site.network);
  } catch (error) {
    problem = `This browser does not let the page store wallets (${(error as Error).message}). In a private window, or with site data blocked, a wallet is gone when the page closes.`;
  }
  app.wallets = wallets;
  const rows = wallets.map((wallet) =>
    h(
      "li",
      {},
      h(
        "div",
        {},
        h("strong", {}, wallet.name),
        h(
          "span",
          { class: "hint" },
          `${wallet.kind === "watching" ? "Watch-only. " : ""}Last used on ${dayText(wallet.saved)}`,
        ),
      ),
      button("Open", () => app.show(unlockScreen(app, wallet)), "main"),
    ),
  );
  return screen(
    title(wallets.length ? "Open your wallet" : "A wallet for Ombre, in this browser"),
    problem ? h("p", { class: "problem" }, problem) : null,
    wallets.length
      ? h("ul", { class: "wallets" }, ...rows)
      : h(
          "p",
          { class: "lead" },
          "Its keys are made here and stay here, locked with your password. The page only asks a node for blocks and hands it the payments that you sign.",
        ),
    h(
      "div",
      { class: "ways" },
      button("Create a new wallet", () => app.show(createScreen(app)), wallets.length ? "" : "main"),
      button("Restore a wallet from its 25 words", () => app.show(restoreScreen(app))),
      button("Open a backup or wallet files", () => app.show(filesScreen(app))),
    ),
    fold(
      "More ways",
      "",
      h(
        "div",
        { class: "ways" },
        button("Restore a wallet from its keys", () => app.show(keysScreen(app, "keys"))),
        button("Watch a wallet that this device cannot spend from", () => app.show(keysScreen(app, "watching"))),
      ),
    ),
    h(
      "details",
      {},
      h("summary", {}, "What this page can protect, and what it cannot"),
      h(
        "p",
        {},
        "The wallet scans the chain in this browser, so the node does not learn your addresses or how much you have. It does see your internet address, which blocks you ask for, and when you pay.",
      ),
      h(
        "p",
        {},
        "Anyone who can change this site, or an extension that can read your pages, could read an open wallet. Keep savings in Ombre's own programs, and use this page for the money that you carry around.",
      ),
      h(
        "p",
        {},
        "This browser can lose the wallet: when you clear its data, or when a browser removes the data of sites that you have not visited for a while. The 25 words or a backup file bring it back.",
      ),
    ),
  );
}

export function createScreen(app: App): Screen {
  const about = newWalletFields(app.freeName());
  return screen(
    title("Create a wallet"),
    form(
      about.rows,
      "Create wallet",
      "Creating the wallet…",
      async (say) => {
        const { name, password } = about.read();
        await app.program(say);
        app.show(wordsScreen(app, await app.session.call("create", name, password)));
      },
      button("Back", () => app.home()),
    ),
  );
}

function wordsScreen(app: App, made: Words): Screen {
  const words = made.words.split(" ");
  app.unfinished = "The wallet is not stored yet. If you leave now, it is gone.";
  return screen(
    title("Write down these 25 words"),
    h(
      "p",
      { class: "lead" },
      "Write them on paper, in this order. They bring the wallet back on any computer, without this browser and without the password.",
    ),
    h("ol", { class: "words", translate: false }, ...words.map((word) => h("li", {}, word))),
    h(
      "p",
      {},
      "Add this number to your paper: ",
      h("strong", {}, `block ${number(made.height)}`),
      ". A restored wallet can start to scan there, which saves time.",
    ),
    h(
      "p",
      {},
      "Whoever has the words can take the coins. Do not photograph them, and do not put them in a file, a message or a cloud.",
    ),
    h(
      "div",
      { class: "buttons" },
      button("I have written them down", () => app.show(checkScreen(app, made)), "main"),
      button("Back", () => app.home()),
    ),
  );
}

/** Three different places in the list of words, in order. */
function threePlaces(of: number): number[] {
  const places = new Set<number>();
  while (places.size < 3) places.add(crypto.getRandomValues(new Uint32Array(1))[0] % of);
  return [...places].sort((a, b) => a - b);
}

function checkScreen(app: App, made: Words): Screen {
  const words = made.words.split(" ");
  const asked = threePlaces(words.length).map((place) => ({
    word: words[place],
    at: field(
      `Word ${place + 1}`,
      h("input", { type: "text", autocomplete: "off", autocapitalize: "none", spellcheck: false, translate: false }),
    ),
  }));
  return screen(
    title("Check your paper"),
    h("p", { class: "lead" }, "Type these three words from your paper."),
    form(
      asked.map(({ at }) => at.row),
      "Finish",
      "Storing the wallet…",
      async () => {
        for (const { word, at } of asked) {
          if (at.input.value.trim().toLowerCase() !== word) throw new Wrong(at, "This is not the word at this place.");
        }
        await app.session.call("keep");
        app.unfinished = "";
        app.opened();
      },
      button("Show the words again", () => app.show(wordsScreen(app, made))),
    ),
  );
}

/** Where a wallet that existed before starts to scan the chain; `source` says where people find the number of a block. */
function scanFrom(source: string): { row: HTMLElement; read(): From } {
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
  const date = field("Day", h("input", { type: "date", max: today }));
  const block = field("Block", h("input", { type: "text", inputMode: "numeric", autocomplete: "off" }));
  const from = answers("Scan the chain from", [
    {
      value: "start",
      label: "the first block",
      hint: "Finds every coin, also those that moved over from the old chain. Takes longest.",
    },
    { value: "date", label: "a day", hint: "One before the wallet got its first coin.", more: date },
    { value: "height", label: "a block", hint: source, more: block },
  ]);
  return {
    row: from.row,
    read() {
      if (from.chosen() === "date") {
        const [year, month, day] = date.input.value.split("-").map(Number);
        if (!year || !month || !day) throw new Wrong(date, "Choose a day.");
        if (date.input.value > today) throw new Wrong(date, "This day has not come yet.");
        return { kind: "date", year, month, day };
      }
      if (from.chosen() === "height") {
        const typed = block.input.value.replace(/[\s,]/g, "");
        if (!/^\d{1,9}$/.test(typed)) throw new Wrong(block, "Enter the number of a block, such as 12000.");
        return { kind: "height", height: Number(typed) };
      }
      return { kind: "start" };
    },
  };
}

export function restoreScreen(app: App): Screen {
  const words = copiedField("The 25 words", 4, "In their order, with spaces between them.");
  words.input.className = "seed";
  const from = scanFrom("The number that you wrote down with the words."),
    about = newWalletFields(app.freeName());
  return screen(
    title("Restore a wallet"),
    form(
      [words.row, from.row, ...about.rows],
      "Restore wallet",
      "Restoring the wallet…",
      async (say) => {
        if (!words.input.value.trim()) throw new Wrong(words, "Enter the 25 words.");
        const start = from.read(),
          { name, password } = about.read();
        await app.program(say);
        await app.session.call("restore", name, password, words.input.value, start);
        app.opened();
      },
      button("Back", () => app.home()),
    ),
  );
}

/** A whole wallet from its address and both private keys, or one that can only watch, from the address and the view key. */
export function keysScreen(app: App, kind: "keys" | "watching"): Screen {
  const watching = kind === "watching";
  const digits = "64 characters, each one of 0 to 9 and a to f.";
  const address = copiedField("Address", 3, "The main address of the wallet."),
    spend = copiedField("Private spend key", 2, `${digits} Whoever has it can take the coins.`),
    view = copiedField(
      "Private view key",
      2,
      watching ? `${digits} It shows what comes in, and cannot spend.` : digits,
    );
  const from = scanFrom("The number that the wallet shows beside its keys."),
    about = newWalletFields(app.freeName(watching ? "Watched wallet" : undefined));
  const at: Record<string, Field<HTMLTextAreaElement>> = { address, spend, view };
  return screen(
    title(watching ? "Watch a wallet" : "Restore a wallet from its keys"),
    h(
      "p",
      { class: "lead" },
      watching
        ? "See on this device what comes into a wallet that is somewhere else. This one cannot send, so nobody who gets hold of it can take the coins."
        : "For a wallet that has no 25 words, such as one of the old Ombre: legacy.py, among Ombre's sources, makes these keys of its words.",
    ),
    form(
      [address.row, watching ? null : spend.row, view.row, from.row, ...about.rows],
      watching ? "Watch wallet" : "Restore wallet",
      watching ? "Opening the wallet…" : "Restoring the wallet…",
      async (say) => {
        if (!address.input.value.trim()) throw new Wrong(address, "Enter the wallet's address.");
        if (!watching && !spend.input.value.trim()) throw new Wrong(spend, "Enter the private spend key.");
        if (!view.input.value.trim()) throw new Wrong(view, "Enter the private view key.");
        const start = from.read(),
          { name, password } = about.read();
        await app.program(say);
        const typed = [address, spend, view].map((one) => one.input.value) as [string, string, string];
        try {
          await app.session.call("restoreKeys", name, password, ...typed, start);
        } catch (error) {
          throw error instanceof Problem && at[error.about] ? new Wrong(at[error.about], error.message) : error;
        }
        app.opened();
      },
      button("Back", () => app.home()),
    ),
  );
}

/** The screen that makes a wallet of this kind again. */
const againScreen = (app: App, kind: Kind) => (kind === "words" ? restoreScreen(app) : keysScreen(app, kind));

export function filesScreen(app: App): Screen {
  const keys = field("Keys file or backup file", h("input", { type: "file" }), "Its name ends in .keys or .ombre.");
  const cache = field(
    "Wallet file (you can leave this out)",
    h("input", { type: "file" }),
    "The same name without .keys. It holds what the wallet knows of the chain; without it, the wallet scans the chain again.",
  );
  const name = field(
    "Name",
    h("input", {
      ...{
        type: "text",
        value: app.freeName(),
        maxLength: 40,
        dir: "auto",
        spellcheck: false,
        autocomplete: "username",
      },
    }),
  );
  const password = field(
    "Password",
    h("input", { type: "password", autocomplete: "current-password" }),
    "The one that the files have now.",
  );
  const longer = newPasswordFields("Longer password");
  const more = h("div", { hidden: true }, ...longer.rows);
  password.input.addEventListener("input", () => {
    if (!isShort(password.input.value)) more.hidden = true;
  });
  const read = async (file: File) => new Uint8Array(await file.arrayBuffer());

  // a backup file says what is in it
  const said = h("p", { role: "status" });
  const open = async () => {
    const [file] = keys.input.files ?? [];
    if (!file) throw new Wrong(keys, "Choose the keys file or the backup file.");
    const bytes = await read(file);
    try {
      const backup = await readBackup(bytes);
      if (!backup) return { keys: bytes, cache: undefined, saved: file.lastModified, backup };
      if (backup.network !== site.network)
        throw new Problem(
          `This backup is of a wallet of Ombre's ${backup.network}. This page is for the ${site.network}.`,
        );
      return { keys: backup.keys, cache: backup.cache, saved: Date.parse(backup.exported) || Date.now(), backup };
    } catch (error) {
      throw new Wrong(keys, (error as Error).message);
    }
  };
  keys.input.addEventListener("change", async () => {
    put(said);
    cache.row.hidden = false;
    if (!keys.input.files?.length) return;
    try {
      const { backup, saved } = await open();
      if (!backup) return;
      cache.row.hidden = true;
      name.input.value = app.freeName(backup.name);
      const kind = backup.kind === "full" ? "everything" : "only the keys: the wallet scans the chain again";
      put(said, `A backup of ${named(backup.name)}, saved on ${dayText(saved)}, with ${kind}.`);
    } catch (error) {
      keys.complain((error as Error).message);
    }
  });
  return screen(
    title("Open a backup or wallet files"),
    h("p", { class: "lead" }, "Files that this page or Ombre's other wallets made. They stay on this device."),
    form(
      [keys.row, said, cache.row, name.row, password.row, more],
      "Open wallet",
      "Opening the wallet…",
      async (say) => {
        const files = await open();
        const second = files.backup ? undefined : cache.input.files?.[0];
        if (!name.input.value.trim()) throw new Wrong(name, "Give the wallet a name.");
        if (isShort(password.input.value) && more.hidden) {
          more.hidden = false;
          throw new Problem(
            "The password of these files is too short to protect a wallet in a browser. Choose a longer one for the copy here; the files stay as they are.",
          );
        }
        const stronger = isShort(password.input.value) ? longer.read() : "";
        await app.program(say);
        await app.session.call(
          "openFiles",
          name.input.value.trim(),
          password.input.value,
          files.keys,
          second ? await read(second) : (files.cache ?? null),
          stronger,
          files.saved,
        );
        app.opened();
      },
      button("Back", () => app.home()),
    ),
  );
}

export function unlockScreen(app: App, wallet: Info): Screen {
  const { kind = "words" } = wallet;
  const password = field("Password", h("input", { type: "password", autocomplete: "current-password" }));
  const forgotten = h("div", {});
  put(
    forgotten,
    button(
      "I have lost the password",
      () =>
        put(
          forgotten,
          h(
            "p",
            {},
            `Nobody can read this copy without its password. Restore the wallet from its ${SOURCES[kind]}, with a new password, and then remove this copy.`,
          ),
          h(
            "div",
            { class: "buttons" },
            button(`Restore from the ${SOURCES[kind]}`, () => app.show(againScreen(app, kind))),
            button("Remove this copy", () => app.show(removeScreen(app, wallet)), "danger"),
          ),
        ),
      "quiet",
    ),
  );
  return screen(
    title(`Open ${named(wallet.name)}`),
    form(
      [forPasswordManagers(wallet.name), password.row],
      "Open",
      "Opening the wallet…",
      async (say) => {
        if (!password.input.value) throw new Wrong(password, "Enter the password.");
        await app.program(say);
        try {
          await app.session.call("open", wallet.id, password.input.value);
        } catch (error) {
          password.input.select();
          throw error;
        }
        app.opened();
      },
      button("Back", () => app.home()),
    ),
    forgotten,
  );
}

/** Removes a wallet that nobody can open any more. */
function removeScreen(app: App, wallet: Info): Screen {
  const { kind = "words" } = wallet;
  const sure = h("input", { type: "checkbox" });
  return screen(
    title(`Remove ${named(wallet.name)} from this browser`),
    h(
      "p",
      { class: "lead" },
      kind === "watching"
        ? "The wallet's files in this browser are deleted. Its coins are not touched: the wallet that can spend them is somewhere else."
        : `The wallet's files in this browser are deleted. Its coins stay on the chain, and only the ${SOURCES[kind]} or a backup file can reach them.`,
    ),
    form(
      [
        h(
          "label",
          { class: "check" },
          sure,
          h("span", {}, `I have the ${SOURCES[kind]} of this wallet, or I do not need it any more.`),
        ),
      ],
      "Remove wallet",
      "Removing the wallet…",
      async () => {
        if (!sure.checked) throw new Problem("Tick the box first.");
        const release = await holdWallet(wallet.id);
        if (!release) throw new Problem("This wallet is open in another tab of this browser. Lock it there first.");
        try {
          await removeWallet(wallet.id);
        } finally {
          release();
        }
        app.home();
      },
      button("Keep it", () => app.home()),
    ),
  );
}
