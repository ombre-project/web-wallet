/**
 * Ombre's wallet page. The wallet itself runs in a worker (worker.ts); this side shows it: it holds no keys, and no
 * password after a form is sent. It talks to nothing but that worker and this browser's own storage.
 */
import { site } from "./config";
import { h, put } from "./dom";
import { Band, button } from "./parts";
import type { State } from "./protocol";
import { Session } from "./session";
import { startScreen } from "./start";
import type { Info } from "./store";
import { walletScreen } from "./wallet";

export interface Screen {
  element: HTMLElement;
  update?(change: Partial<State>): void; // called with every change of the open wallet's state
}

const LOCK_AFTER = "ombre-lock-minutes"; // in localStorage, for this browser
export const LOCK_CHOICES = [5, 10, 30, 120];
const GLANCE = 90_000; // ms between two looks at the clock, at most: browsers slow a hidden page down to one a minute

export class App {
  session!: Session; // a worker with the wallet program, for the next wallet or the open one
  private ready!: Promise<void>; // the program is loaded
  private loaded = false;
  state?: State; // of the open wallet
  wallets: Info[] = []; // in this browser, as the start screen last saw them
  private losing = "";
  private isOpen = false;
  private used = Date.now(); // when the person last did something here
  private looked = Date.now(); // when lockIfUnused() ran last
  private shown?: Screen;
  private readonly band = new Band();
  private readonly notice = h("p", { class: "notice", role: "status" });
  private readonly lockButton = button("Lock", () => void this.lock(), "lock");
  private readonly place = h("div");

  constructor(root: HTMLElement) {
    const testnet =
      site.network === "mainnet"
        ? null
        : h(
            "p",
            { class: "testnet" },
            `This is Ombre's ${site.network}: its coins are for trying things out and have no value.`,
          );
    put(
      root,
      h(
        "header",
        {},
        this.band.element,
        h("div", { class: "top" }, h("p", { class: "brand" }, "Ombre wallet"), this.lockButton),
      ),
      testnet,
      this.notice,
      this.place,
      h(
        "footer",
        {},
        h(
          "p",
          {},
          `Version ${site.version}. `,
          h(
            "a",
            { href: "https://sourceforge.net/p/ombre/web-wallet/", rel: "noopener noreferrer", target: "_blank" },
            "Source code",
          ),
          ", ",
          h("a", { href: "/licenses.txt", target: "_blank" }, "licences"),
          ".",
        ),
      ),
    );
    for (const kind of ["pointerdown", "keydown", "wheel", "touchstart"])
      addEventListener(
        kind,
        () => {
          this.used = Date.now();
        },
        { passive: true },
      );
    setInterval(() => this.lockIfUnused(), 5_000);
    document.addEventListener("visibilitychange", () => {
      this.lockIfUnused();
      if (this.isOpen && document.visibilityState === "visible") void this.session.call("look"); // somebody is back
    });
    addEventListener("beforeunload", (event) => {
      if (this.unfinished) event.preventDefault();
    });
    this.home();
  }

  show(screen: Screen): void {
    this.shown = screen;
    put(this.place, screen.element);
    this.lockButton.hidden = !this.isOpen;
    scrollTo(0, 0);
    screen.element.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }

  /** Why leaving the page, or locking the wallet, would lose something at the moment; "" when it would not. */
  get unfinished(): string {
    return this.losing;
  }

  set unfinished(why: string) {
    this.losing = why;
    this.lockButton.disabled = why !== "";
  }

  /** Does something that neither a lock nor leaving the page may cut off; `was` says what was cut off if the worker
   *  stops in the middle of it. */
  async finish<T>(was: string, work: () => Promise<T>): Promise<T> {
    this.unfinished = was;
    try {
      return await work();
    } finally {
      this.unfinished = "";
    }
  }

  /** The start screen, with a new worker: whatever the last one held is gone. */
  home(notice = ""): void {
    this.session?.end();
    this.isOpen = false;
    this.state = undefined;
    this.unfinished = "";
    this.band.show();
    this.notice.textContent = notice;
    this.session = new Session(
      (change) => this.changed(change),
      (why) => this.stopped(why),
    );
    this.loaded = false;
    this.ready = this.session.call("start", { network: site.network, nodes: site.nodes }).then(() => {
      this.loaded = true;
    });
    this.ready.catch(() => {}); // told when a form waits for it, or by stopped()
    void startScreen(this).then((screen) => {
      if (!this.isOpen) this.show(screen);
    });
  }

  /** Waits for the wallet program, and says so on a slow connection. */
  async program(say: (what: string) => void): Promise<void> {
    if (!this.loaded) say("Loading the wallet program…");
    await this.ready;
  }

  /** The worker has opened a wallet: show it. */
  opened(): void {
    this.isOpen = true;
    this.used = Date.now();
    this.notice.textContent = "";
    this.show(walletScreen(this));
    void navigator.storage?.persist?.(); // asks the browser not to clear the wallet when it runs out of space
  }

  /** Stores the wallet and ends its worker. */
  async lock(notice = ""): Promise<void> {
    if (!this.isOpen || this.unfinished) return;
    this.isOpen = false;
    this.shown!.element.inert = true; // nothing can be started any more that would be cut off
    this.lockButton.disabled = true;
    this.lockButton.textContent = "Locking…";
    const enough = new Promise((resolve) => setTimeout(resolve, 10_000)); // it was stored at its last change
    await Promise.race([this.session.call("close").catch(() => {}), enough]);
    this.lockButton.textContent = "Lock";
    this.home(notice);
  }

  /** "My wallet", or with a number if this browser has one already. */
  freeName(): string {
    const taken = new Set(this.wallets.map((wallet) => wallet.name));
    for (let i = 1; ; i++) {
      const name = i === 1 ? "My wallet" : `My wallet ${i}`;
      if (!taken.has(name)) return name;
    }
  }

  get lockAfter(): number {
    try {
      const chosen = Number(localStorage.getItem(LOCK_AFTER));
      return LOCK_CHOICES.includes(chosen) ? chosen : 10;
    } catch {
      return 10;
    }
  }

  set lockAfter(minutes: number) {
    try {
      localStorage.setItem(LOCK_AFTER, String(minutes));
    } catch {
      /* this browser keeps no settings: ten minutes it is */
    }
  }

  private lockIfUnused(): void {
    const now = Date.now();
    // a long scan may run on its own, so its time does not count; that of a computer asleep in the middle of it does
    if (this.state?.phase === "scanning") this.used = Math.min(now, this.used + Math.min(now - this.looked, GLANCE));
    this.looked = now;
    if (!this.isOpen || now - this.used < this.lockAfter * 60_000) return;
    void this.lock(`${this.state?.name ?? "The wallet"} was locked after ${this.lockAfter} minutes without use.`);
  }

  private changed(change: Partial<State>): void {
    this.state = { ...this.state, ...change } as State;
    if (!this.isOpen) return;
    this.band.show(this.state.phase === "ready" ? 1 : this.state.target ? this.state.height / this.state.target : 0);
    this.shown?.update?.(change);
  }

  private stopped(why: string): void {
    const stored = this.isOpen ? ` This browser has the wallet as it was stored last. ${this.unfinished}` : "";
    this.isOpen = false;
    this.unfinished = "";
    this.show({
      element: h(
        "main",
        {},
        h("h1", { tabIndex: -1 }, "The wallet stopped"),
        h("p", { class: "lead" }, why + stored),
        h(
          "div",
          { class: "buttons" },
          button("Start again", () => this.home(), "main"),
        ),
      ),
    });
  }
}

const missing = !isSecureContext
  ? "This page must be opened over HTTPS."
  : typeof WebAssembly !== "object" ||
      !("DecompressionStream" in window) ||
      !navigator.locks ||
      !("any" in AbortSignal) ||
      !window.indexedDB
    ? "This browser is too old for the wallet, or parts of it are switched off. Use a current Firefox, Chromium, Chrome, Edge or Safari."
    : "";
const root = document.getElementById("page")!;
if (missing) put(root, h("main", {}, h("h1", {}, "Ombre wallet"), h("p", { class: "lead" }, missing)));
else new App(root);
