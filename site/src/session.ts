/**
 * The page's side of the wallet worker (worker.ts). A session is one worker: it starts when the page loads, so that the
 * wallet program is there when somebody opens a wallet, and it ends when the wallet is locked, which throws away the
 * memory that held the keys.
 */
import { site } from "./config";
import type { About, Calls, FromPage, FromWorker, State } from "./protocol";

/** A sentence for the person who uses the page. */
export class Problem extends Error {
  constructor(
    text: string,
    readonly about: About = "",
    readonly receiver = 0, // which one of a payment it is about
  ) {
    super(text);
  }
}

// The site's headers let a page start only workers whose address a policy approved (require-trusted-types-for). This is
// the only policy that they allow, and it approves the site's own worker files only.
interface Policies {
  createPolicy(name: string, rules: { createScriptURL(url: string): string }): { createScriptURL(url: string): string };
}
const policy = (window as unknown as { trustedTypes?: Policies }).trustedTypes?.createPolicy("ombre-worker", {
  createScriptURL(url) {
    if (![site.worker, site.freeWorker, site.reader].includes(url))
      throw new TypeError(`${url} is no worker of this page`);
    return url;
  },
});

/** Starts one of the site's worker files. */
export const startWorker = (url: string, name: string) =>
  new Worker(policy ? policy.createScriptURL(url) : url, { name });

export class Session {
  private readonly worker: Worker;
  private readonly waiting = new Map<number, { resolve: (answer: any) => void; reject: (problem: Problem) => void }>();
  private next = 1;
  private over = ""; // why the session ended, once it has

  /** `free`: the worker may ask any node, not only the site's own. `changed` gets every change of the open wallet's state;
   *  `failed` learns that the worker stopped by itself. */
  constructor(
    readonly free: boolean,
    changed: (change: Partial<State>) => void,
    failed: (why: string) => void,
  ) {
    this.worker = startWorker(free ? site.freeWorker : site.worker, "ombre-wallet");
    this.worker.onmessage = ({ data }: MessageEvent<FromWorker>) => {
      if (this.over) return; // sent before the worker ended
      if ("state" in data) return changed(data.state);
      const call = this.waiting.get(data.id);
      this.waiting.delete(data.id);
      if ("problem" in data) call?.reject(new Problem(data.problem, data.about, data.receiver));
      else call?.resolve(data.answer);
    };
    this.worker.onerror = (event) => {
      event.preventDefault();
      if (this.over) return;
      const why = event.message
        ? `The wallet stopped working: ${event.message}.`
        : "The wallet program did not load. Reload the page to try again.";
      this.end(why);
      failed(why);
    };
  }

  call<K extends keyof Calls>(name: K, ...args: Parameters<Calls[K]>): Promise<ReturnType<Calls[K]>> {
    return new Promise((resolve, reject) => {
      if (this.over) return reject(new Problem(this.over));
      const id = this.next++;
      this.waiting.set(id, { resolve, reject });
      this.worker.postMessage({ id, call: name, args } satisfies FromPage);
    });
  }

  /** Ends the worker at once, with everything in its memory. */
  end(why = "The wallet is locked."): void {
    if (this.over) return;
    this.over = why;
    this.worker.terminate();
    for (const { reject } of this.waiting.values()) reject(new Problem(why));
    this.waiting.clear();
  }
}
