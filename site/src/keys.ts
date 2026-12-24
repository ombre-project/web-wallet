/** The settings about the wallet's keys: what brings it back, and what lets another wallet watch it. */
import type { App, Panel } from "./app";
import { writeBackup } from "./backup";
import { site } from "./config";
import { Child, h, put } from "./dom";
import {
  aside,
  button,
  buttons,
  code,
  copyButton,
  count,
  field,
  fileName,
  fold,
  following,
  forPasswordManagers,
  number,
  passwordField,
  saveFile,
  Wrong,
} from "./parts";

/** A part that shows secrets once the wallet's password was given, and puts them away when somebody leaves it. */
function lockedPart(
  app: App,
  [title, hint, about]: [title: string, hint: string, about: string],
  show: string,
  open: (password: string) => Promise<Child[]>,
  ...below: Child[]
): Panel {
  const place = h("div"),
    name = forPasswordManagers(app.state!.name),
    password = passwordField();
  const ask = aside([name, password.row], show, "Opening them…", async () => {
    const opened = await open(password.input.value);
    password.input.value = "";
    if (!ask.isConnected) return; // somebody went to another part of the wallet meanwhile
    put(place, ...opened, buttons(button("Hide them", () => put(place, ask))));
  });
  put(place, ask);
  return {
    element: fold(title, hint, about ? h("p", {}, about) : null, place, ...below),
    update: following(name),
    leave() {
      password.input.value = "";
      put(place, ask); // nobody should find them here later
    },
  };
}

const LOSE = "This browser can lose its copy of the wallet, for example when its data are cleared.";
const TAKE = "can take the coins. Look around before you go on, and write them on paper only.";

/** A key or an address in a list, with a button that copies it, unless it can spend: other programs can read the
 *  clipboard, and some systems hand it on to other devices. */
const line = (name: string, value: string, spends = false) =>
  h("div", {}, h("dt", {}, name), h("dd", {}, code(value), spends ? null : copyButton("Copy", () => value)));
const start = (height: number) =>
  h("div", {}, h("dt", {}, "Scan the chain from"), h("dd", {}, `block ${number(height)}`));

/** The 25 words, or the private keys of a wallet that has none. */
export function sourcePart(app: App): Panel {
  const { kind, single } = app.state!;
  if (kind === "keys")
    return lockedPart(
      app,
      ["The private keys", "They bring this wallet back on any computer.", `${LOSE} It has no 25 words.`],
      "Show the private keys",
      async (password) => {
        const { address, privateSpend, privateView, height } = await app.session.call("keys", password);
        return [
          h(
            "p",
            {},
            `${single ? "This wallet has a single key, which is both private keys. Whoever has it" : "Whoever has the private spend key"} ${TAKE}`,
          ),
          h(
            "dl",
            {},
            line("Address", address),
            line("Private spend key", privateSpend, true),
            line("Private view key", privateView, single),
            start(height),
          ),
        ];
      },
    );
  return lockedPart(
    app,
    ["The 25 words", "They bring this wallet back on any computer.", LOSE],
    "Show the 25 words",
    async (password) => {
      const { words, height } = await app.session.call("words", password);
      return [
        h("p", {}, `Whoever has these words ${TAKE}`),
        h("ol", { class: "words", translate: false }, ...words.split(" ").map((word) => h("li", {}, word))),
        h("p", {}, "A restored wallet can start to scan at ", h("strong", {}, `block ${number(height)}`), "."),
      ];
    },
  );
}

/** What another wallet needs to watch this one: the keys, or a file with them; and the key images. */
export function watchPart(app: App): Panel {
  const { kind, single } = app.state!;
  const title = "Keys to watch the wallet with",
    hint = "For another device or program that shows its payments and cannot spend them.";
  if (single)
    return {
      element: fold(
        title,
        hint,
        h(
          "p",
          {},
          "There are none. This wallet has a single key, as wallets of the old Ombre can have: whoever could watch it with that key could also spend its coins.",
        ),
      ),
    };
  const copy = aside([], "Save a watch-only copy", "Making the copy…", async () => {
    const { name, created } = app.state!;
    const about = {
      network: site.network,
      name: `${name} (watch-only)`,
      created: new Date(created).toISOString(),
      exported: new Date().toISOString(),
      kind: "keys",
    } as const;
    saveFile(`${fileName(name)}-watch-only.ombre`, await writeBackup(about, await app.session.call("watcher")));
  });
  const images = aside([], "Save the key images", "Preparing the file…", async () =>
    saveFile(`${fileName(app.state!.name)}-key-images`, (await app.session.call("keyImages")) as BlobPart),
  );
  return lockedPart(
    app,
    [title, hint, ""],
    "Show the keys",
    async (password) => {
      const keys = await app.session.call("keys", password);
      return [
        h(
          "p",
          {},
          "Whoever has the address and the private view key sees every payment that this wallet gets, for good.",
        ),
        h(
          "dl",
          {},
          line("Address", keys.address),
          line("Private view key", keys.privateView),
          line("Public view key", keys.publicView),
          line("Public spend key", keys.publicSpend),
          start(keys.height),
        ),
      ];
    },
    ...(kind === "watching"
      ? []
      : [
          h("h3", {}, "The same as a file"),
          h(
            "p",
            {},
            "For this page on another device: choose “Open a backup or wallet files” there. It opens with the password of this wallet.",
          ),
          copy,
          h("h3", {}, "Key images"),
          h(
            "p",
            {},
            "A wallet that only watches does not see what this one pays, until it reads this file (Settings, Key images). Save a new one after you have paid something.",
          ),
          images,
        ]),
  );
}

/** Where a wallet that can only watch learns what was paid. */
export function imagesPart(app: App): Panel {
  const said = h("p", { role: "status" });
  const file = field(
    "File with key images",
    h("input", { type: "file" }),
    "This page saves one under Settings, Keys to watch the wallet with. In ombre-wallet-cli: export_key_images all FILE",
  );
  const read = aside([file.row], "Read the key images in", "Reading them…", async () => {
    put(said);
    const [chosen] = file.input.files ?? [];
    if (!chosen) throw new Wrong(file, "Choose the file with the key images.");
    const found = await app.session.call("readKeyImages", new Uint8Array(await chosen.arrayBuffer()));
    file.input.value = "";
    put(
      said,
      found
        ? `Those of ${count(found, "coin")} were new. The wallet scans the chain again now, and finds what was paid with ${found === 1 ? "it" : "them"}.`
        : "There was nothing new in this file. ombre-wallet-cli puts all key images into it only with the word “all”.",
    );
  });
  const coins = aside([], "Save the list of coins", "Preparing the file…", async () =>
    saveFile(`${fileName(app.state!.name)}-coins`, (await app.session.call("coins")) as BlobPart),
  );
  return {
    element: fold(
      "Key images",
      "They tell this wallet what was paid out.",
      h(
        "p",
        {},
        "This wallet sees everything that comes in. To see what is paid out, it needs the key images of the wallet that can spend. Without them, spent coins count as if they were still there, and the change of a payment looks like a payment that came in, often with a payment ID that nobody gave.",
      ),
      read,
      said,
      fold(
        "The wallet that can spend is never online",
        "",
        h(
          "p",
          {},
          "Then it does not know its coins. Save them into a file here, and read that in there first: import_outputs FILE in ombre-wallet-cli.",
        ),
        coins,
      ),
    ),
    leave: () => put(said),
  };
}
