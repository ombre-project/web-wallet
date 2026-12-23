/**
 * Ombre's wallet page. The wallet itself runs in a worker (worker.ts); this side shows it: it holds no keys, and no
 * password after a form is sent. It talks to nothing but that worker and this browser's own storage.
 */
import { site } from "./config";
import { h, put } from "./dom";
import { pageSettingsScreen } from "./pagesettings";
import { Band, button, named } from "./parts";
import {
  loadPreferences,
  nodeOrder,
  Preferences,
  storePreferences,
  wantsOwnNodes,
  watchPreferences,
} from "./preferences";
import type { State } from "./protocol";
import { Session } from "./session";
import { startScreen, unlockScreen } from "./start";
import type { Info } from "./store";
import { walletScreen } from "./wallet";

export interface Screen {
  element: HTMLElement;
  update?(change: Partial<State>): void; // called with every change of the open wallet's state, and when the preferences change
  leave?(): void; // another screen takes its place, or the wallet is being locked
}

/** One of the parts of an open wallet, or of the settings. */
export interface Panel {
  element: HTMLElement;
  update?(change: Partial<State>): void;
  leave?(): void; // another part takes its place
}

const GLANCE = 90_000; // ms between two looks at the clock, at most: browsers slow a hidden page down to one a minute

export class App {
  preferences = loadPreferences();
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
  private readonly settingsButton = button("Settings", () => this.show(pageSettingsScreen(this)), "lock");
  private readonly place = h("div");

  constructor(root: HTMLElement) {
    this.dress();
    watchPreferences((now) => {
      // another tab has changed them. A wallet may be in the making here, so the wallet program stays: the next one will
      // be the right one for these nodes
      this.preferences = now;
      this.dress();
      void this.session.call("useNodes", this.nodes).catch(() => {});
      this.shown?.update?.({});
    });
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
        h("div", { class: "top" }, h("p", { class: "brand" }, "Ombre wallet"), this.settingsButton, this.lockButton),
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
    this.shown?.leave?.();
    this.shown = screen;
    put(this.place, screen.element);
    this.lockButton.hidden = !this.isOpen;
    this.settingsButton.hidden = this.isOpen; // an open wallet has them among its own
    scrollTo(0, 0);
    screen.element.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }

  /** Why leaving the page, or locking the wallet, would lose something at the moment; "" when it would not. */
  get unfinished(): string {
    return this.losing;
  }

  set unfinished(why: string) {
    this.losing = why;
    this.lockButton.disabled = this.settingsButton.disabled = why !== "";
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

  /** The start screen, or the screen to open a wallet of this browser, with a new worker: whatever the last one held is
   *  gone. */
  home(notice = "", next?: { id: string }): void {
    this.newSession();
    this.state = undefined;
    this.unfinished = "";
    this.band.show();
    this.notice.textContent = notice;
    void startScreen(this).then((screen) => {
      const wallet = this.wallets.find((one) => one.id === next?.id);
      if (!this.isOpen) this.show(wallet ? unlockScreen(this, wallet) : screen);
    });
  }

  private newSession(): void {
    this.session?.end();
    this.isOpen = false;
    this.session = new Session(
      wantsOwnNodes(this.preferences),
      (change) => this.changed(change),
      (why) => this.stopped(why),
    );
    this.loaded = false;
    this.ready = this.session.call("start", { network: site.network, nodes: this.nodes }).then(() => {
      this.loaded = true;
    });
    this.ready.catch(() => {}); // told when a form waits for it, or by stopped()
  }

  /** The nodes that the wallet uses now, in the order in which it tries them. */
  get nodes(): string[] {
    return nodeOrder(this.preferences, this.session.free);
  }

  /** Whether the nodes that the person has added wait for the next wallet program: the one that runs with the open wallet
   *  may ask the site's own only. */
  get nodesWait(): boolean {
    return wantsOwnNodes(this.preferences) && !this.session.free;
  }

  /** Takes and stores what the person has chosen for this page. */
  prefer(change: Partial<Preferences>): void {
    this.preferences = { ...this.preferences, ...change };
    storePreferences(this.preferences);
    this.dress();
    if (change.nodes || change.first !== undefined) {
      if (!this.isOpen && wantsOwnNodes(this.preferences) !== this.session.free) this.newSession();
      else void this.session.call("useNodes", this.nodes).catch(() => {});
    }
    this.shown?.update?.({});
  }

  /** Puts on the colours that the person has chosen. */
  private dress(): void {
    const { theme } = this.preferences;
    if (theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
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

  /** Stores the wallet and ends its worker. With `again`, the screen to open it follows. */
  async lock(notice = "", again = false): Promise<void> {
    if (!this.isOpen || this.unfinished) return;
    this.isOpen = false;
    this.shown!.leave?.();
    this.shown!.element.inert = true; // nothing can be started any more that would be cut off
    this.lockButton.disabled = true;
    this.lockButton.textContent = "Locking…";
    const enough = new Promise((resolve) => setTimeout(resolve, 10_000)); // it was stored at its last change
    await Promise.race([this.session.call("close").catch(() => {}), enough]);
    this.lockButton.textContent = "Lock";
    this.home(notice, again ? this.state : undefined);
  }

  /** A name for a new wallet, with a number if this browser has it already. */
  freeName(wanted = "My wallet"): string {
    const taken = new Set(this.wallets.map((wallet) => wallet.name));
    for (let i = 1; ; i++) {
      const name = i === 1 ? wanted : `${wanted} ${i}`;
      if (!taken.has(name)) return name;
    }
  }

  private lockIfUnused(): void {
    const now = Date.now(),
      { lockAfter } = this.preferences;
    // a long scan may run on its own, so its time does not count; that of a computer asleep in the middle of it does
    if (this.state?.phase === "scanning") this.used = Math.min(now, this.used + Math.min(now - this.looked, GLANCE));
    this.looked = now;
    if (!this.isOpen || now - this.used < lockAfter * 60_000) return;
    void this.lock(`${named(this.state?.name ?? "The wallet")} was locked after ${lockAfter} minutes without use.`);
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
      !("fromBase64" in Uint8Array) ||
      !window.indexedDB
    ? "This browser is too old for the wallet, or parts of it are switched off. Use a current Chrome, Opera or Firefox, of 2026 or later."
    : "";
const root = document.getElementById("page")!;
if (missing) put(root, h("main", {}, h("h1", {}, "Ombre wallet"), h("p", { class: "lead" }, missing)));
else new App(root);
