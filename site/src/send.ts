/** Sending: to one receiver or several, from what somebody types, pastes or scans. */
import { AmountError, amountText, COIN, parseAmount } from "./amount";
import type { App, Panel } from "./app";
import { scanner } from "./camera";
import { Child, h, put, write } from "./dom";
import { isLink, readLink } from "./link";
import { button, choice, code, copyButton, Field, field, fold, form, money, named, ownText, Wrong } from "./parts";
import { Part, Prepared, RECEIVERS, Sent, SPENDABLE_AGE, Speed } from "./protocol";
import { Problem } from "./session";

const USUAL_FEE = COIN / 2n; // more than the largest transaction costs in ordinary times

export const SPEED_TEXTS: [Speed, string][] = [
  ["default", "Default: low, or normal while blocks are full"],
  ["low", "Low"],
  ["normal", "Normal: 4 times the low fee"],
  ["fast", "Fast: 16 times the low fee"],
];

/** The fields for one receiver. */
interface Receiver {
  row: HTMLElement;
  address: Field<HTMLTextAreaElement>;
  amount: Field;
  /** Puts an address or a payment link in the place of what the address field holds. */
  fill(text: string): void;
  /** Takes a payment link apart that stands in the address field. */
  take(): void;
  stop(): void;
}

export function sendPanel(app: App): Panel {
  const early = h("p", { class: "hint" }); // part of the sheet: above "Sent", it would sound as if nothing was sent
  const free = h("span");
  const place = h("div");
  const receivers: Receiver[] = [];
  const more = h("div"); // the receivers after the first one
  let reviewing = false,
    paying = 0; // the account that pays

  const note = field(
    "Note",
    h("input", { type: "text", maxLength: 200, dir: "auto", autocomplete: "off" }),
    "For you, about this payment. Only you see it, in the history.",
  );
  const speed = field(
    "Fee",
    choice(SPEED_TEXTS, app.preferences.speed),
    "When blocks are full, miners take higher fees first.",
  );
  const accounts = field("Pay into an account of yours", h("select"), "Fills in its address.");
  accounts.input.addEventListener("change", () => {
    const { value } = accounts.input;
    const empty = receivers.find((one) => !one.address.input.value.trim()) ?? receivers[0];
    if (value) empty.fill(value);
    accounts.input.value = "";
  });

  const receiver = (number: number): Receiver => {
    const first = number === 1;
    const address = field(
      first ? "To" : `To receiver ${number}`,
      h("textarea", { rows: 3, class: "address", autocomplete: "off", autocapitalize: "none", spellcheck: false }),
      "The receiver's whole address, or a payment link.",
    );
    const amount = field(
      first ? "Amount in OMB" : `Amount in OMB for receiver ${number}`,
      h("input", { type: "text", inputMode: "decimal", autocomplete: "off", class: "amount" }),
      first ? free : null,
    );
    const said = h("p", { class: "hint", role: "status" });
    let brought = { amount: "", note: "" }; // what a link in this field has filled in
    // another address comes: the camera need not look for one, and what the link brought is not meant for this one. What
    // the person typed stays
    const forget = () => {
      scan.stop();
      write(said, "");
      if (brought.amount && amount.input.value === brought.amount) amount.input.value = "";
      if (brought.note && note.input.value === brought.note) note.input.value = "";
      brought = { amount: "", note: "" };
    };
    const take = () => {
      if (!isLink(address.input.value)) return;
      const link = readLink(address.input.value);
      address.input.value = link.address;
      if (link.amount !== null) {
        amount.input.value = brought.amount = amountText(link.amount);
        amount.complain("");
        all.checked = amount.input.disabled = false;
      }
      if (link.about && !note.input.value) note.input.value = brought.note = link.about.slice(0, note.input.maxLength);
      write(
        said,
        `The link asks for ${link.amount === null ? "any amount" : `${amountText(link.amount)} OMB`}${link.about ? `: “${named(link.about)}”` : ""}.`,
      );
    };
    const tryTake = () => {
      try {
        take();
      } catch (error) {
        address.complain((error as Error).message);
      }
    };
    const fill = (text: string) => {
      address.complain("");
      forget();
      address.input.value = text;
      tryTake();
    };
    address.input.addEventListener("input", (event) => {
      forget();
      // a link that is typed letter by letter is not finished yet; check() takes it apart
      const { inputType = "", data } = event as InputEvent;
      if (inputType.startsWith("insertFrom") || (data?.length ?? 0) > 1) tryTake();
    });
    const scan = scanner((text) => {
      fill(text);
      amount.input.focus();
    });
    const drop = first
      ? null
      : button("Remove this receiver", () => {
          forget();
          receivers.splice(receivers.indexOf(one), 1);
          arrange();
        });
    const one = {
      row: h("div", { class: first ? "" : "receiver" }, address.row, said, scan.element, amount.row, drop),
      ...{ address, amount, fill, take, stop: scan.stop },
    };
    return one;
  };

  const all = h("input", { type: "checkbox" });
  const everything = h("label", { class: "check" }, all, h("span", {}, "Everything that can be spent now"));
  all.addEventListener("change", () => {
    receivers[0].amount.input.disabled = all.checked;
    receivers[0].amount.complain("");
  });
  let count = 0; // of all receivers so far, for their names
  const add = button("Add another receiver", () => {
    receivers.push(receiver(++count));
    arrange();
    receivers.at(-1)!.address.input.focus();
  });
  const arrange = () => {
    put(more, ...receivers.slice(1).map((one) => one.row));
    everything.hidden = receivers.length > 1;
    if (receivers.length > 1) all.checked = receivers[0].amount.input.disabled = false;
    add.disabled = receivers.length >= RECEIVERS;
  };
  const options = fold("More options", "", speed.row, note.row, accounts.row, h("div", { class: "buttons" }, add));

  const check = async () => {
    receivers.forEach((one) => one.stop());
    const parts = receivers.map((one): Part => {
      try {
        one.take();
      } catch (error) {
        throw new Wrong(one.address, (error as Error).message);
      }
      const address = one.address.input.value.replace(/\s/g, "");
      if (!address) throw new Wrong(one.address, "Enter the receiver's address.");
      if (all.checked) return { address, amount: null };
      try {
        return { address, amount: parseAmount(one.amount.input.value) };
      } catch (error) {
        throw error instanceof AmountError ? new Wrong(one.amount, error.message) : error;
      }
    });
    try {
      review(await app.session.call("prepare", parts, speed.input.value as Speed));
    } catch (error) {
      if (!(error instanceof Problem)) throw error;
      throw error.about === "address"
        ? new Wrong(receivers[error.receiver].address, error.message)
        : error.about === "amount" && !all.checked && parts.length === 1
          ? new Wrong(receivers[0].amount, error.message)
          : error;
    }
  };

  let sheet: HTMLFormElement; // to fill in
  const back = () => {
    reviewing = false;
    put(place, early, sheet);
  };
  const start = () => {
    receivers.forEach((one) => one.stop());
    receivers.splice(0, Infinity, receiver((count = 1)));
    note.input.value = "";
    speed.input.value = app.preferences.speed;
    all.checked = options.open = false;
    arrange();
    sheet = form([receivers[0].row, everything, more, options], "Check the payment", "Preparing the payment…", check);
    back();
  };

  const review = (payment: Prepared) => {
    reviewing = true;
    const state = app.state!;
    const row = (name: string, ...what: Child[]) => h("div", {}, h("dt", {}, name), h("dd", {}, ...what));
    const several = payment.to.length > 1;
    put(
      place,
      h("h2", {}, "Check the payment"),
      h(
        "dl",
        {},
        state.accounts.length > 1 ? row("From", state.accounts[state.account].name) : null,
        ...payment.to.map((one, i) =>
          row(
            several ? `To receiver ${i + 1}` : "To",
            code(one.address),
            h(
              "span",
              { class: "hint" },
              one.account
                ? ownText(one.account, state.accounts.length)
                : several
                  ? ""
                  : "Compare it with the address that you were given.",
            ),
            several ? money(one.amount) : null,
          ),
        ),
        row(several ? `To all ${payment.to.length} receivers` : "Amount", money(payment.amount)),
        row("Fee", money(payment.fee)),
        row("Together", money(payment.amount + payment.fee)),
      ),
      several ? h("p", { class: "hint" }, "Compare each address with the one that you were given.") : null,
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
            sent(payment, await app.session.call("commit", note.input.value.trim())),
          ),
        button("Change it", () => {
          void app.session.call("discard");
          back();
        }),
      ),
    );
    place.querySelector<HTMLElement>("button")?.focus();
  };

  const sent = (payment: Prepared, { hashes, problem, unsure }: Sent) => {
    reviewing = false;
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
          `The payment of ${amountText(payment.amount)} OMB is on its way. The ${
            payment.to.length > 1 ? "receivers see" : "receiver sees"
          } it in a minute or two, and can spend it ${SPENDABLE_AGE} blocks later.`,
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
        hashes.length || unsure ? null : button("Back to the payment", back),
        button("Start a new payment", start),
      ),
    );
    place.querySelector<HTMLElement>("h2")?.focus();
  };

  start();
  return {
    element: place,
    update(change) {
      if (change.unlocked !== undefined)
        write(free, `${amountText(change.unlocked)} OMB can be spent now, the fee included.`);
      if (change.phase !== undefined)
        write(
          early,
          app.state!.phase === "ready" ? "" : "The wallet can send once it has scanned the chain to its end.",
        );
      if (change.accounts) {
        const { account } = app.state!;
        const others = change.accounts.filter((one) => one.index !== account);
        accounts.row.hidden = !others.length;
        const drawn = others.map((one) => one.address + one.name).join();
        if (accounts.input.dataset.drawn !== drawn) {
          accounts.input.dataset.drawn = drawn;
          put(
            accounts.input,
            h("option", { value: "" }, "Choose one"),
            ...others.map((one) => h("option", { value: one.address }, one.name)),
          );
        }
        if (reviewing && account !== paying) back(); // the worker has forgotten the payment of the other account
        paying = account;
      }
    },
    leave: () => receivers.forEach((one) => one.stop()),
  };
}
