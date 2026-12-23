/** Receiving: the addresses of the open wallet's account, their QR codes, and links that ask for an amount. */
import { AmountError, parseAmount } from "./amount";
import type { App, Panel } from "./app";
import { h, put } from "./dom";
import { linkText } from "./link";
import { aside, button, code, copyButton, field, fold, number } from "./parts";
import type { Address } from "./protocol";
import { qrPicture } from "./qr";

export function receivePanel(app: App): Panel {
  const main = h("div"),
    picture = h("div"),
    more = h("ul", { class: "codes" });
  let address = "",
    drawn = "";

  // the main address, and a link with an amount
  const amount = field(
    "Amount in OMB",
    h("input", { type: "text", inputMode: "decimal", autocomplete: "off", class: "amount" }),
    "The payer's wallet fills it in from the QR code or the link.",
  );
  const link = copyButton("Copy the payment link", () => linkText(address, wanted()));
  const wanted = () => {
    try {
      return amount.input.value.trim() ? parseAmount(amount.input.value) : null;
    } catch {
      return null;
    }
  };
  const show = () => {
    try {
      if (amount.input.value.trim()) parseAmount(amount.input.value);
      amount.complain("");
    } catch (error) {
      if (!(error instanceof AmountError)) throw error;
      amount.complain(error.message);
    }
    const units = wanted();
    link.disabled = amount.input.value.trim() !== "" && units === null;
    put(
      picture,
      qrPicture(
        linkText(address, units),
        units ? "QR code with your address and the amount" : "QR code with your address",
      ),
    );
  };
  amount.input.addEventListener("input", show);
  const ask = fold("Ask for an amount", "", amount.row, h("div", { class: "buttons" }, link));

  // more addresses
  const label = field(
    "What is the new address for?",
    h("input", { type: "text", maxLength: 60, dir: "auto", autocomplete: "off" }),
    "Only you see this name.",
  );
  const make = aside([label.row], "Make another address", "Making the address…", async () => {
    await app.session.call("newAddress", label.input.value.trim());
    label.input.value = "";
  });
  const row = (one: Address) => {
    const place = h("div", { class: "below" });
    let open = "";
    const toggle = (what: string, inside: () => Element) => {
      open = open === what ? "" : what;
      put(place, open ? inside() : null);
    };
    const rename = () => {
      const name = field(
        "Name of this address",
        h("input", { type: "text", maxLength: 60, value: one.label, dir: "auto", autocomplete: "off" }),
      );
      return aside(
        [name.row],
        "Save the name",
        "Saving the name…",
        () => app.session.call("nameAddress", one.index, name.input.value.trim()), // the list is drawn again then
        button("Cancel", () => toggle("name", rename)),
      );
    };
    return h(
      "li",
      {},
      h("span", {}, one.label || `Address ${number(one.index)}`),
      code(one.address),
      h(
        "div",
        { class: "buttons" },
        copyButton("Copy", () => one.address),
        button("QR code", () => toggle("code", () => qrPicture(linkText(one.address), "QR code with this address"))),
        button("Rename", () => toggle("name", rename)),
      ),
      place,
    );
  };

  // an address with a payment ID
  const id = field(
    "Payment ID",
    h("input", { type: "text", autocomplete: "off", autocapitalize: "none", spellcheck: false }),
    "16 characters, each one of 0 to 9 and a to f. Leave it empty for a random one.",
  );
  const made = h("div");
  const withId = aside([id.row], "Make the address", "Making the address…", async () => {
    const { address, id: used } = await app.session.call("withPaymentId", id.input.value);
    put(
      made,
      h("p", {}, "Payment ID ", h("strong", {}, used), ":"),
      h("p", { class: "address" }, code(address)),
      h(
        "div",
        { class: "buttons" },
        copyButton("Copy", () => address),
      ),
      qrPicture(linkText(address), "QR code with this address"),
      h("p", { class: "hint" }, "The history shows the payment ID with every payment to this address."),
    );
  });
  const integrated = fold(
    "Address with a payment ID",
    "For shops that give every customer a number, in place of an address for each.",
    withId,
    made,
  );

  return {
    element: h(
      "div",
      {},
      main,
      picture,
      ask,
      h("h2", {}, "More addresses"),
      h(
        "p",
        {},
        "All of them belong to this wallet, and nobody can tell that they do. Give every payer a new one, and its name tells you who paid.",
      ),
      make,
      more,
      integrated,
    ),
    update(change) {
      const now = change.addresses && JSON.stringify(change.addresses);
      if (!now || now === drawn) return; // an open QR code or a name being written stays as it is
      drawn = now;
      const [first, ...rest] = change.addresses!;
      if (first.address !== address) {
        address = first.address;
        put(
          main,
          h("p", {}, "Give this address to whoever pays you:"),
          h("p", { class: "address" }, code(address)),
          copyButton("Copy the address", () => address, "main"),
        );
        amount.input.value = "";
        ask.open = false;
        show();
        put(made);
        integrated.hidden = app.state!.account > 0; // only the wallet's main address can have a payment ID
      }
      put(more, ...rest.reverse().map(row));
    },
    leave: () => put(made),
  };
}
