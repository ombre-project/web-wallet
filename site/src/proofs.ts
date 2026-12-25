/** Proofs and signatures: those that this wallet makes, for a payment or in the settings, and the check of any that
 *  somebody was given. evidence.ts says what they are. */
import { AmountError, amountText, parseAmount } from "./amount";
import type { App, Panel } from "./app";
import { Child, h, put, write } from "./dom";
import { Evidence, isForgeable, needs, readEvidence, Sort, sortOf, writeEvidence } from "./evidence";
import {
  answers,
  aside,
  choice,
  copiedField,
  count,
  Field,
  field,
  fold,
  named,
  number,
  toHandOn,
  Wrong,
} from "./parts";
import type { Finding } from "./protocol";
import { Problem } from "./session";

const messageField = (label: string, hint: string) =>
  field(label, h("textarea", { rows: 2, class: "note", dir: "auto", autocomplete: "off" }), hint);

const askedField = () =>
  messageField(
    "Message (you can leave this out)",
    "A text that the other side has chosen. It shows them that the proof was made for them.",
  );

/** Under a payment in the history: what shows that this wallet made it. */
export function provingPart(app: App, hash: string): { element: HTMLElement; leave(): void } {
  const asked = askedField(),
    made = h("div");
  const make = aside([asked.row], "Make the proofs", "Making the proofs…", async () => {
    put(made);
    const message = asked.input.value.trim();
    const { payments, toItself, key, spend } = await app.session.call("prove", hash, message);
    if (!make.isConnected) return; // somebody went to another part of the wallet meanwhile
    const several = payments.length > 1;
    put(
      made,
      ...payments.map(({ address, proof }) =>
        toHandOn(
          several ? `Proof of the payment to ${address.slice(0, 6)}…${address.slice(-6)}` : "Proof of the payment",
          "Shows what this address got in this transaction.",
          writeEvidence({ transaction: hash, address, proof, message }),
        ),
      ),
      payments.length
        ? null
        : h(
            "p",
            {},
            toItself
              ? "This payment went to the wallet itself, so there is nobody to prove it to."
              : "This wallet does not know whom the transaction paid, because it was restored after that. It can still prove that the transaction is its own.",
          ),
      key
        ? toHandOn(
            "Transaction key",
            "Shows everybody who has it what the transaction paid to any address that they know. The proof tells less.",
            writeEvidence({ transaction: hash, address: several ? "" : payments[0]?.address, proof: key }),
          )
        : null,
      toHandOn(
        "Proof that you made it",
        "Shows that the transaction is yours, but not whom it paid, or how much.",
        writeEvidence({ transaction: hash, proof: spend, message }),
      ),
    );
  });
  return {
    element: fold("Prove this payment", "To a receiver who does not find it, or to show that it was you.", make, made),
    leave() {
      asked.input.value = "";
      put(made);
    },
  };
}

/** The settings about proofs and signatures. */
export function proofsPart(app: App): Panel {
  const watching = app.state!.kind === "watching"; // it can only check what others made
  const parts = [checkPart(app), ...(watching ? [] : [signPart(app), holdingsPart(app)])];
  return {
    element: fold(
      "Proofs and signatures",
      watching
        ? "Check what somebody has sent you."
        : "Check what somebody has sent you, sign a message, or prove what you have.",
      ...parts.map((part) => part.element),
    ),
    update: (change) => parts.forEach((part) => part.update?.(change)),
    leave: () => parts.forEach((part) => part.leave?.()),
  };
}

// --------------------------------------------------------------------------------------- checking

const WHAT: Record<Sort, [what: string, address: string]> = {
  payment: ["This is a proof that a transaction paid an address.", "The one that was paid."],
  key: ["This is a transaction's key. It shows what the transaction paid to an address.", "The one that was paid."],
  spend: ["This is a proof of who made a transaction.", ""],
  reserve: ["This is a proof of what a wallet has.", "The main address of that wallet."],
  signature: ["This is a signature under a message.", "The one that is said to have signed."],
};

function checkPart(app: App): Panel {
  const whose = h("span"),
    what = h("p", { class: "hint", role: "status" }),
    result = h("div", { role: "status" });
  const proof = copiedField(
    "What you were given",
    4,
    "A proof, a signature or a transaction's key. If other lines came with it, paste them, too.",
  );
  const parts: Record<Exclude<keyof Evidence, "proof">, Field<HTMLTextAreaElement>> = {
    transaction: copiedField("Transaction", 2, "Its number, 64 characters."),
    address: copiedField("Address", 3, whose),
    message: messageField(
      "Message",
      "Every letter counts. Leave it empty if the proof was made without one.",
    ) as Field<HTMLTextAreaElement>,
  };
  const names = Object.keys(parts) as (keyof typeof parts)[];
  const see = () => {
    const sort = sortOf(proof.input.value);
    for (const name of names) parts[name].row.hidden = !sort || !needs(sort, name);
    write(what, sort ? WHAT[sort][0] : "");
    write(whose, sort ? WHAT[sort][1] : "");
  };
  /** Takes a text apart that has more than a proof in it. */
  const take = () => {
    const text = readEvidence(proof.input.value);
    if (text) {
      proof.input.value = text.proof!;
      if (names.some((name) => text[name] !== undefined))
        for (const name of names) parts[name].input.value = text[name] ?? "";
    }
    see();
  };
  proof.input.addEventListener("input", (event) => {
    // one that is typed letter by letter is finished when its check begins. Some keyboards of phones paste as if they
    // typed
    const { inputType = "", data } = event as InputEvent;
    if (inputType.startsWith("insertFrom") || (data?.length ?? 0) >= 64) take();
    else see();
  });
  see();
  const check = aside(
    [proof.row, what, ...names.map((name) => parts[name].row)],
    "Check it",
    "Asking the node…",
    async () => {
      take();
      const given = proof.input.value.replace(/\s/g, ""),
        sort = sortOf(given);
      if (!given) throw new Wrong(proof, "Paste what you were given.");
      if (isForgeable(given))
        throw new Wrong(
          proof,
          "This proof is of an old kind that can be forged. Ask for one that a current wallet has made.",
        );
      if (!sort)
        throw new Wrong(
          proof,
          "This is no proof, signature or key of Ombre's wallets. Proofs begin with OutProof, InProof, SpendProof or ReserveProof, signatures with Sig, and a key has 64 characters or a multiple of that.",
        );
      const bare = (name: keyof typeof parts) => parts[name].input.value.replace(/\s/g, "");
      if (needs(sort, "transaction") && !bare("transaction"))
        throw new Wrong(parts.transaction, "Enter the number of the transaction.");
      if (needs(sort, "address") && !bare("address")) throw new Wrong(parts.address, "Enter the address.");
      try {
        const evidence = { proof: given, transaction: bare("transaction"), address: bare("address") };
        const message = needs(sort, "message") ? parts.message.input.value : "";
        put(result, ...verdict(await app.session.call("check", { ...evidence, message }), given));
      } catch (error) {
        if (error instanceof Problem && (error.about === "transaction" || error.about === "address"))
          throw new Wrong(parts[error.about], error.message);
        throw error;
      }
    },
  );
  check.addEventListener("input", () => put(result)); // it was about something else
  return {
    element: fold(
      "Check a proof or a signature",
      "",
      check,
      result,
      h(
        "p",
        { class: "hint" },
        "For a proof, the wallet asks its node for the transactions in it, so the node learns that somebody is interested in them.",
      ),
    ),
    leave() {
      for (const one of [proof, ...names.map((name) => parts[name])]) {
        one.input.value = "";
        one.complain("");
      }
      put(result);
      see();
    },
  };
}

/** What a check has shown, in words. */
function verdict(finding: Finding, proof: string): Child[] {
  const say = (good: boolean, short: string, more = "") => [
    h("p", { class: good ? "lead" : "problem" }, short),
    more ? h("p", {}, more) : null,
  ];
  if (!finding.right)
    return say(false, "Wrong: it does not fit what you entered. Something was copied wrongly, or it is false.");
  switch (finding.sort) {
    case "payment":
    case "key": {
      const { amount, blocks } = finding;
      if (!amount)
        return finding.sort === "key"
          ? say(
              false,
              "This key shows no payment to this address. It may belong to another transaction, or the payment went to another address.",
            )
          : say(
              false,
              "This proof shows no payment to this address. A part of it may be damaged, or the payment went to another address.",
            );
      const chain = blocks
        ? `It has been in the chain for ${count(blocks, "block")}.`
        : "It is not in a block yet, so it can still get lost.";
      const maker = proof.startsWith("InProof") ? " The receiver has made this proof." : "";
      return say(true, `Right: this transaction paid ${amountText(amount)} OMB to this address.`, `${chain}${maker}`);
    }
    case "spend":
      return say(true, "Right: whoever made this proof has also made the transaction.");
    case "reserve": {
      const { amount, spent } = finding;
      return say(
        true,
        `Right: the wallet of this address has at least ${amountText(amount - spent)} OMB.`,
        spent
          ? `It had ${amountText(amount)} OMB when it made this proof, and has spent ${amountText(spent)} OMB of that since.`
          : "",
      );
    }
    case "signature":
      return finding.watcher
        ? say(
            true,
            "Right: the private view key of this address has signed this message.",
            "That does not show that the signer can spend: people give this key to those who may watch their wallet.",
          )
        : say(
            true,
            "Right: whoever signed this message can spend from this address.",
            finding.old ? "The signature is of an old kind, which does not name the address that it was made for." : "",
          );
  }
}

// --------------------------------------------------------------------------------------- signing, and proving what one has

function signPart(app: App): Panel {
  const from = field("Address that signs", h("select")),
    text = messageField("Text to sign", "Such as one that the other side has chosen."),
    made = h("div");
  const sign = aside([from.row, text.row], "Sign it", "Signing…", async () => {
    put(made);
    const message = text.input.value.trim(),
      index = Number(from.input.value);
    if (!message) throw new Wrong(text, "Enter the text.");
    const { account, addresses } = app.state!; // of the account that the person sees now, whatever they click next
    const { address } = addresses.find((one) => one.index === index)!;
    const proof = await app.session.call("sign", account, index, message);
    if (!sign.isConnected) return;
    put(
      made,
      toHandOn(
        "Signed message",
        "This page and ombre-wallet-cli can check it.",
        writeEvidence({ address, proof, message }),
      ),
    );
  });
  let drawn = "";
  return {
    element: fold(
      "Sign a message",
      "",
      h("p", {}, "A signature shows that you can spend from an address, without paying anything."),
      sign,
      made,
    ),
    update(change) {
      if (!change.addresses) return;
      const names = change.addresses.map(({ index, label }) =>
        index ? named(label || `Address ${number(index)}`) : "The main address",
      );
      from.row.hidden = names.length < 2;
      const now = [change.addresses[0].address, ...names].join("\n");
      if (now === drawn) return;
      // the same account with another address, or a new name, leaves the choice as it is
      const chosen = drawn.split("\n")[0] === change.addresses[0].address ? from.input.value : "0";
      drawn = now;
      put(
        from.input,
        ...choice(
          names.map((name, i) => [String(change.addresses![i].index), name]),
          chosen,
        ).children,
      );
    },
    leave() {
      text.input.value = "";
      text.complain("");
      put(made);
    },
  };
}

function holdingsPart(app: App): Panel {
  const amount = field(
    "Amount in OMB",
    h("input", { type: "text", inputMode: "decimal", autocomplete: "off", class: "amount" }),
  );
  const which = answers("The proof is about", [
    {
      value: "all",
      label: "everything in this wallet",
      hint: "All its accounts, to the last coin. Only the coins of a payment that is not in a block yet are left out.",
    },
    {
      value: "some",
      label: "at least an amount",
      hint: "From the account that you see now, with as few of its coins as it takes.",
      more: amount,
    },
  ]);
  const asked = askedField(),
    made = h("div");
  const make = aside([which.row, asked.row], "Make the proof", "Making the proof…", async () => {
    put(made);
    const message = asked.input.value.trim();
    let least: bigint | null = null;
    try {
      if (which.chosen() === "some") least = parseAmount(amount.input.value);
    } catch (error) {
      throw error instanceof AmountError ? new Wrong(amount, error.message) : error;
    }
    let proof: string;
    try {
      proof = await app.session.call("proveHoldings", least, message);
    } catch (error) {
      throw error instanceof Problem && error.about === "amount" ? new Wrong(amount, error.message) : error;
    }
    if (!make.isConnected) return;
    const { address } = app.state!.accounts[0]; // the proof is by the wallet, whichever account has the coins
    put(
      made,
      toHandOn(
        "Proof of what you have",
        "It holds until you spend these coins.",
        writeEvidence({ address, proof, message }),
      ),
    );
  });
  return {
    element: fold(
      "Prove what you have",
      "",
      h(
        "p",
        {},
        "Whoever gets this proof learns which coins on the chain are yours, how much each one is, and later, when you spend them.",
      ),
      make,
      made,
    ),
    leave() {
      for (const one of [amount, asked]) {
        one.input.value = "";
        one.complain("");
      }
      put(made);
    },
  };
}
