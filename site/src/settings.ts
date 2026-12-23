/** The settings of the open wallet, with those of the page after them. Each part is folded away until it is wanted. */
import { amountText } from "./amount";
import type { App, Panel } from "./app";
import { writeBackup } from "./backup";
import { site } from "./config";
import { h, put } from "./dom";
import { nodesPart, preferencesPart } from "./pagesettings";
import {
  aside,
  button,
  buttons,
  code,
  copyButton,
  dayText,
  field,
  fileName,
  fold,
  form,
  forPasswordManagers,
  money,
  named,
  newPasswordFields,
  number,
  saveFile,
  Wrong,
} from "./parts";
import type { State } from "./protocol";
import { Problem } from "./session";

/** The settings; show() opens one of the parts. */
export function settingsPanel(app: App): Panel & { show(title: string): void } {
  const parts: Panel[] = [
    wordsPart(app),
    backupPart(app),
    accountsPart(app),
    namePart(app),
    keysPart(app),
    missingPart(app),
    nodesPart(app),
    preferencesPart(app),
    removePart(app),
  ];
  // what somebody was shown there is not for whoever opens a part later
  for (const { element, leave } of parts)
    element.addEventListener("toggle", (event) => {
      if (event.target === element && !(element as HTMLDetailsElement).open) leave?.();
    });
  return {
    element: h("div", {}, ...parts.map((part) => part.element)),
    update: (change: Partial<State>) => parts.forEach((part) => part.update?.(change)),
    leave: () => parts.forEach((part) => part.leave?.()),
    show(title) {
      for (const { element } of parts) {
        if (element.querySelector("summary")!.firstChild!.textContent !== title) continue;
        (element as HTMLDetailsElement).open = true;
        element.scrollIntoView();
        element.querySelector("summary")!.focus({ preventScroll: true });
      }
    },
  };
}

const passwordField = (label = "Password") =>
  field(label, h("input", { type: "password", autocomplete: "current-password" }));

/** An update() that keeps the name beside a password what the wallet is called now. */
const following = (name: HTMLInputElement) => (change: Partial<State>) => {
  if (change.name !== undefined) name.value = change.name;
};

function wordsPart(app: App): Panel {
  const place = h("div"),
    name = forPasswordManagers(app.state!.name),
    password = passwordField();
  const ask = aside([name, password.row], "Show the 25 words", "Opening them…", async () => {
    const { words, height } = await app.session.call("words", password.input.value);
    password.input.value = "";
    if (!ask.isConnected) return; // somebody went to another part of the wallet meanwhile
    put(
      place,
      h(
        "p",
        {},
        "Whoever has these words can take the coins. Look around before you go on, and write them on paper only.",
      ),
      h("ol", { class: "words", translate: false }, ...words.split(" ").map((word) => h("li", {}, word))),
      h("p", {}, "A restored wallet can start to scan at ", h("strong", {}, `block ${number(height)}`), "."),
      buttons(button("Hide them", () => put(place, ask))),
    );
  });
  put(place, ask);
  return {
    element: fold(
      "The 25 words",
      "They bring this wallet back on any computer.",
      h("p", {}, "This browser can lose its copy of the wallet, for example when its data are cleared."),
      place,
    ),
    update: following(name),
    leave() {
      password.input.value = "";
      put(place, ask); // nobody should find the words here later
    },
  };
}

function backupPart(app: App): Panel {
  const last = h("p"),
    files = h("div");
  const way = (value: string, label: string, hint: string) => {
    const radio = h("input", { type: "radio", name: "backup", value, checked: value === "full" });
    const row = h(
      "div",
      { class: "choice" },
      h("label", {}, radio, h("span", {}, label, h("span", { class: "hint" }, hint))),
    );
    return { radio, row };
  };
  const full = way("full", "everything", "Opens at once, with your notes, names and history.");
  const keys = way(
    "keys",
    "only the keys",
    "A small file that brings the coins back, also in years. The wallet scans the chain again, and your notes, the names of accounts and addresses, and whom you paid are not in it.",
  );
  const save = aside(
    [h("fieldset", { class: "choices" }, h("legend", {}, "Put into the file"), full.row, keys.row)],
    "Save a backup file",
    "Making the backup…",
    async () => {
      const { name, created } = app.state!;
      const about = {
        network: site.network,
        name,
        created: new Date(created).toISOString(),
        exported: new Date().toISOString(),
        kind: full.radio.checked ? "full" : "keys",
      } as const;
      saveFile(`${fileName(name)}.ombre`, await writeBackup(about, await app.session.call("files")));
      await app.session.call("noteBackup", true);
    },
  );

  // the wallet's own two files, as Ombre's other wallets have them
  const raw = aside([], "Export the wallet files", "Preparing the files…", async () => {
    const now = await app.session.call("files");
    if (!raw.isConnected) return;
    const name = fileName(app.state!.name);
    put(
      files,
      h(
        "p",
        {},
        "The keys file is enough to open the wallet elsewhere. With the second one, it does not have to scan the chain again.",
      ),
      buttons(
        button(`Save ${name}.keys`, () => saveFile(`${name}.keys`, now.keys as BlobPart)),
        button(`Save ${name}`, () => saveFile(name, now.cache as BlobPart)),
        button("Done", () => put(files, raw)),
      ),
    );
  });
  put(files, raw);
  return {
    element: fold(
      "Backup file",
      "A copy of this wallet, locked with its password.",
      last,
      save,
      h(
        "p",
        {},
        "Keep it on another device. It opens with the password that the wallet has now, also if you change that later.",
      ),
      fold(
        "Files for ombre-wallet-cli",
        "",
        h("p", {}, "Ombre's other wallets can open these two, with the password that this wallet has now."),
        files,
      ),
    ),
    update(change) {
      if (change.backup !== undefined)
        put(
          last,
          change.backup
            ? `Last saved to a file on ${dayText(change.backup)}.`
            : "This wallet was never saved to a file.",
        );
    },
    leave: () => put(files, raw), // the next export has what the wallet holds then
  };
}

function accountsPart(app: App): Panel {
  const list = h("ul", { class: "codes" });
  let drawn = "",
    editing = -1;
  const draw = () => {
    const { accounts } = app.state!;
    put(
      list,
      ...accounts.map(({ index, name, balance }) => {
        const rename = () => {
          const label = field(
            "Name of this account",
            h("input", {
              ...{ type: "text", maxLength: 40, value: name, dir: "auto", autocomplete: "off", spellcheck: false },
            }),
          );
          return aside(
            [label.row],
            "Save the name",
            "Saving the name…",
            async () => {
              await app.session.call("nameAccount", index, label.input.value.trim());
              editing = -1;
              draw();
            },
            button("Cancel", () => {
              editing = -1;
              draw();
            }),
          );
        };
        return h(
          "li",
          {},
          h("span", {}, name),
          money(balance),
          editing === index
            ? rename()
            : buttons(
                button("Rename", () => {
                  editing = index;
                  draw();
                }),
              ),
        );
      }),
    );
  };
  const label = field(
    "Name of the new account",
    h("input", { type: "text", maxLength: 40, dir: "auto", autocomplete: "off", spellcheck: false }),
    "Such as savings, or shop.",
  );
  const add = aside([label.row], "Add an account", "Adding the account…", async () => {
    if (!label.input.value.trim()) throw new Wrong(label, "Give the account a name.");
    await app.session.call("newAccount", label.input.value.trim());
    label.input.value = "";
  });
  return {
    element: fold(
      "Accounts",
      "Keep money apart in one wallet, under one password and the same 25 words.",
      h(
        "p",
        {},
        "Every account has a balance, addresses and a history of its own. With more than one, you choose above the balance which one you see and pay from.",
      ),
      list,
      add,
    ),
    update(change) {
      if (!change.accounts || editing >= 0) return;
      const now = change.accounts.map((one) => `${one.name} ${one.balance}`).join("\n");
      if (now !== drawn) draw();
      drawn = now;
    },
    leave() {
      if (editing < 0) return;
      editing = -1; // as long as a name is being written, the list does not change under it
      if (app.state) draw(); // a wallet that was removed has none any more
    },
  };
}

function namePart(app: App): Panel {
  const name = field(
    "Name of the wallet",
    h("input", {
      ...{ type: "text", maxLength: 40, value: app.state!.name, dir: "auto", autocomplete: "off", spellcheck: false },
    }),
    "Only for you, in this browser.",
  );
  const rename = aside([name.row], "Save the name", "Saving the name…", async () => {
    const chosen = name.input.value.trim();
    if (!chosen) throw new Wrong(name, "Give the wallet a name.");
    await app.session.call("rename", chosen);
  });
  const who = forPasswordManagers(app.state!.name),
    old = passwordField("Password now"),
    next = newPasswordFields("New password"),
    said = h("p", { role: "status" });
  const change = aside([who, old.row, ...next.rows], "Change the password", "Changing the password…", async () => {
    put(said);
    if (!old.input.value) throw new Wrong(old, "Enter the password that the wallet has now.");
    const chosen = next.read();
    await app.finish("The password was being changed.", () =>
      app.session.call("changePassword", old.input.value, chosen),
    );
    clear();
    put(said, "The wallet has its new password.");
  });
  const clear = () => {
    for (const input of change.querySelectorAll<HTMLInputElement>('[type="password"]')) input.value = "";
  };
  return {
    element: fold(
      "Name and password",
      "Of this wallet, in this browser.",
      rename,
      h("h3", {}, "Password"),
      h("p", {}, "The 25 words stay the same. Backup files that you made before keep the password that they have."),
      change,
      said,
    ),
    update: following(who),
    leave() {
      clear();
      put(said);
    },
  };
}

function keysPart(app: App): Panel {
  const place = h("div"),
    name = forPasswordManagers(app.state!.name),
    password = passwordField();
  const line = (name: string, value: string) =>
    h(
      "div",
      {},
      h("dt", {}, name),
      h(
        "dd",
        {},
        code(value),
        copyButton("Copy", () => value),
      ),
    );
  const ask = aside([name, password.row], "Show the keys", "Opening them…", async () => {
    const keys = await app.session.call("keys", password.input.value);
    password.input.value = "";
    if (!ask.isConnected) return;
    put(
      place,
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
        h("div", {}, h("dt", {}, "Scan the chain from"), h("dd", {}, `block ${number(keys.height)}`)),
      ),
      buttons(button("Hide them", () => put(place, ask))),
    );
  });
  put(place, ask);
  return {
    element: fold(
      "Keys to watch the wallet with",
      "For another program that shows its payments and cannot spend them.",
      place,
    ),
    update: following(name),
    leave() {
      password.input.value = "";
      put(place, ask);
    },
  };
}

function missingPart(app: App): Panel {
  const said = h("p", { role: "status" });
  const spent = aside([], "Ask what is spent", "Asking the node…", async () => {
    put(said);
    const change = await app.session.call("rescanSpent");
    put(
      said,
      change === 0n
        ? "The wallet had it right: nothing changed."
        : `The wallet holds ${amountText(change < 0n ? -change : change)} OMB ${change < 0n ? "less" : "more"} than it thought.`,
    );
  });
  const from = field(
    "From block",
    h("input", { type: "text", inputMode: "numeric", autocomplete: "off" }),
    "Coins that came before this block are not found.",
  );
  const chain = aside([from.row], "Scan the chain again", "Starting the scan…", async () => {
    put(said);
    const typed = from.input.value.replace(/[\s,]/g, "");
    if (!/^\d{1,9}$/.test(typed)) throw new Wrong(from, "Enter the number of a block, such as 12000.");
    await app.session.call("rescanChain", Number(typed));
    put(said, "The wallet scans the chain again.");
  });
  return {
    element: fold(
      "Missing coins",
      "When the balance looks wrong.",
      h(
        "p",
        {},
        "Do coins count as spent that are not, or the other way round? A node can tell. From the question, it learns which payments on the chain are yours, and can recognise those that you make later with the coins that you have now.",
      ),
      spent,
      h(
        "p",
        {},
        "Is a payment missing? The wallet can scan the chain again, which takes as long as the first time. Your notes, names and accounts stay.",
      ),
      chain,
      said,
    ),
    update(change) {
      if (change.restored !== undefined && document.activeElement !== from.input)
        from.input.value = String(change.restored);
    },
    leave: () => put(said),
  };
}

function removePart(app: App): Panel {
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
      app.home(`${named(name)} was removed from this browser.`);
    },
  );
  remove.className = "danger";
  return {
    element: fold(
      "Remove this wallet from this browser",
      "Its coins stay on the chain.",
      h("p", {}, "Its files here are deleted. Only the 25 words or a backup file can reach the coins then."),
      remove,
    ),
  };
}
