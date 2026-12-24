/** Scanning a QR code with the camera. The pictures stay in this page: the browser or reader.ts reads them. */
import { site } from "./config";
import { h, put, write } from "./dom";
import { button } from "./parts";
import { startWorker } from "./session";

/** Something that finds the text of a code in the camera's picture, "" if there is none. */
interface Reader {
  look(video: HTMLVideoElement): Promise<string>;
  end(): void;
}

// browsers on phones and Macs read codes themselves
interface Detector {
  detect(from: HTMLVideoElement): Promise<{ rawValue: string }[]>;
}
declare const BarcodeDetector: { new (how: { formats: string[] }): Detector; getSupportedFormats(): Promise<string[]> };

const PAUSE = 100; // ms between two looks
const PATIENCE = 10_000; // ms that a camera may be without a picture
const ALONE = 5_000; // ms that the browser's reader has for itself

const REFUSED: Record<string, string> = {
  NotAllowedError: "The browser does not let this page use the camera. You can allow it beside the page's address.",
  NotFoundError: "This device has no camera.",
  NotReadableError: "The camera cannot be used now. Another program may have it.",
  InvalidStateError: "The camera gives no picture.",
};

/** Whether an error only says that the camera has no picture at this moment. */
const noPicture = (error: unknown) => (error as Error).name === "InvalidStateError";

function browsersReader(): Reader {
  const detector = new BarcodeDetector({ formats: ["qr_code"] });
  return { look: async (video) => (await detector.detect(video))[0]?.rawValue ?? "", end() {} };
}

function ownReader(): Reader {
  const worker = startWorker(site.reader, "ombre-qr-reader");
  let broken: Error | undefined;
  let fail = (_: Error) => {};
  worker.onerror = (event) => {
    event.preventDefault();
    const why = event.message ? `stopped working: ${event.message}` : "did not load";
    broken = new Error(`the program that reads QR codes ${why}`); // maybe before it was given a picture
    fail(broken);
  };
  return {
    async look(video) {
      const picture = await createImageBitmap(video);
      return new Promise((resolve, reject) => {
        if (broken) return reject(broken);
        fail = reject;
        worker.onmessage = ({ data }) => resolve(data);
        worker.postMessage(picture, [picture]);
      });
    },
    end: () => worker.terminate(),
  };
}

/** The browser's reader if it has one. That may lack a part which the phone never got: then it fails, or finds nothing
 *  whatever it sees. So this page's reader takes its place in the one case, and helps after a while in the other. */
async function makeReader(): Promise<Reader> {
  const formats = "BarcodeDetector" in window ? await BarcodeDetector.getSupportedFormats().catch(() => []) : [];
  if (!formats.includes("qr_code")) return ownReader();
  const begun = Date.now();
  let first: Reader | undefined = browsersReader(),
    second: Reader | undefined;
  return {
    async look(video) {
      try {
        const text = await first?.look(video);
        if (text || (first && Date.now() - begun < ALONE)) return text!;
      } catch (error) {
        if (noPicture(error)) throw error;
        first = undefined;
      }
      second ??= ownReader();
      return second.look(video);
    },
    end: () => second?.end(),
  };
}

let endScan = () => {}; // ends the scan that uses the camera now: there is one at a time

/** A button that opens the camera, and the camera's picture while it looks for a code. `found` gets the text of the first
 *  one. The camera is off as soon as there is one, when stop() is called or another scan begins, and when the page is
 *  hidden. Where a browser lets no page use a camera, there is no button. */
export function scanner(found: (text: string) => void): { element: HTMLElement; stop(): void } {
  const problem = h("p", { class: "problem", role: "alert" });
  const open = button("Scan a QR code", () => void scan());
  const element = h("div", { class: "scan", hidden: !navigator.mediaDevices?.getUserMedia }, open, problem);
  let current = 0; // the scan that runs, or the last one
  let end: (() => void) | undefined;

  const stop = () => {
    write(problem, "");
    if (!end) return;
    current++;
    end();
    end = undefined;
    put(element, open, problem);
  };

  async function scan(): Promise<void> {
    endScan();
    endScan = stop;
    stop();
    const mine = ++current;
    const video = h("video", { muted: true, playsInline: true });
    const halt = button("Stop the camera", () => {
      stop();
      open.focus();
    });
    put(element, video, h("p", { class: "hint", role: "status" }, "Hold the code in front of the camera."), halt);
    halt.focus(); // the button that had it is gone
    let stream: MediaStream | undefined;
    let reader: Reader | undefined;
    // one of its own for each scan: one that was stopped may end only when the next has begun, and takes away its own
    const hidden = () => {
      if (document.visibilityState === "hidden") stop();
    };
    const off = () => {
      stream?.getTracks().forEach((track) => track.stop());
      reader?.end();
      document.removeEventListener("visibilitychange", hidden);
    };
    const give = (error: unknown) => {
      if (mine !== current) return off(); // somebody went on meanwhile
      stop();
      const { name, message } = error as Error;
      write(problem, `${REFUSED[name] ?? `The camera does not work: ${message}.`} You can paste the address instead.`);
    };
    end = off;
    document.addEventListener("visibilitychange", hidden);
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      if (mine !== current) return off(); // the browser may have asked for its permission for a long time
      // it was unplugged, or the permission was taken back
      stream.getVideoTracks()[0].onended = () => give(new Error("it was switched off"));
      video.srcObject = stream;
      await video.play();
      reader = await makeReader();
      let seen = Date.now(); // when there was a picture last
      while (mine === current) {
        let text = "";
        try {
          text = await reader.look(video);
          seen = Date.now();
        } catch (error) {
          // some cameras take a moment to their first picture, in some browsers also after play() is done
          if (!noPicture(error) || Date.now() - seen > PATIENCE) throw error;
        }
        if (mine !== current) break;
        if (text) {
          stop();
          return found(text);
        }
        await new Promise((next) => setTimeout(next, PAUSE));
      }
      off();
    } catch (error) {
      give(error);
    }
  }
  return { element, stop };
}
