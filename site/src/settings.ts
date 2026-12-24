/** The settings of the open wallet, with those of the page after them. Each part is folded away until it is wanted. */
import { amountText } from "./amount";
import type { App, Panel } from "./app";
import { writeBackup } from "./backup";
import { site } from "./config";
import { h, put } from "./dom";
import { imagesPart, sourcePart, watchPart } from "./keys";
import { nodesPart, preferencesPart } from "./pagesettings";
import {
  answers,
  aside,
  button,
  buttons,
  dayText,
  field,
  fileName,
  fold,
  following,
  form,
  forPasswordManagers,
  money,
  named,
  newPasswordFields,
  passwordField,
  saveFile,
  SOURCES,
  Wrong,
} from "./parts";
import { proofsPart } from "./proofs";
import type { State } from "./protocol";
import { Problem } from "./session";

/** The settings; show() opens one of the parts. */
export function settingsPanel(app: App): Panel & { show(title: string): void } {
  const parts: Panel[] = [
    app.state!.kind === "watching" ? imagesPart(app) : sourcePart(app),
    backupPart(app),
    accountsPart(app),
    namePart(app),
    watchPart(app),
    proofsPart(app),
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

function backupPart(app: App): Panel {
  const last = h("p"),
    files = h("div");
  const watching = app.state!.kind === "watching";
  const content = answers("Put into the file", [
    { value: "full", label: "everything", hint: "Opens at once, with your notes, names and history." },
    {
      value: "keys",
      label: "only the keys",
      hint: `A small file that brings the ${watching ? "wallet" : "coins"} back, also in years. The wallet scans the chain again, and your notes, the names of accounts and addresses, and ${watching ? "the key images" : "whom you paid"} are not in it.`,
    },
  ]);
  const save = aside([content.row], "Save a backup file", "Making the backup…", async () => {
    const { name, created } = app.state!;
    const about = {
      network: site.network,
      name,
      created: new Date(created).toISOString(),
      exported: new Date().toISOString(),
      kind: content.chosen(),
    };
    saveFile(`${fileName(name)}.ombre`, await writeBackup(about, await app.session.call("files")));
    await app.session.call("noteBackup", true);
  });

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
      `Keep money apart in one wallet, under one password and the same ${app.state!.kind === "words" ? "25 words" : "keys"}.`,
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
      h(
        "p",
        {},
        `The ${SOURCES[app.state!.kind]} stay the same. Backup files that you made before keep the password that they have.`,
      ),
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

function missingPart(app: App): Panel {
  const watching = app.state!.kind === "watching"; // it does not know its spent coins by the key images that a node has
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
      watching
        ? null
        : h(
            "p",
            {},
            "Do coins count as spent that are not, or the other way round? A node can tell. From the question, it learns which payments on the chain are yours, and can recognise those that you make later with the coins that you have now.",
          ),
      watching ? null : spent,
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
  const { kind } = app.state!;
  const sure = h("input", { type: "checkbox" });
  const remove = form(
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
      h(
        "p",
        {},
        kind === "watching"
          ? "Its files here are deleted. The wallet that can spend the coins is not touched."
          : `Its files here are deleted. Only the ${SOURCES[kind]} or a backup file can reach the coins then.`,
      ),
      remove,
    ),
  };
}
