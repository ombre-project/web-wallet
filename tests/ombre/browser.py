# Drives a headless Chromium for the checks, over its remote debugging pipe: no port is opened and nothing has to be
# installed. Standard library only.
#
#   with Browser("chromium", folder) as browser:
#       page = browser.open("http://127.0.0.1:8080/")
#       page.click("Create a new wallet"); page.fill("Password", "..."); page.wait_text("Write down")
#
# The page is used the way a person uses it: with mouse clicks at the place where a button is, and with typed text.
# Every request that the page and its workers make, every message in their consoles and every rule of the site's
# security headers that something broke is recorded.
import base64, fcntl, json, os, queue, shutil, signal, subprocess, sys, threading, time
from pathlib import Path


class BrowserError(Exception):
    pass


# what the child process does first: it gives itself the two ends of the pipe as 3 and 4, and becomes the browser
BECOME = (
    "import os, sys; os.dup2(int(sys.argv[1]), 3); os.dup2(int(sys.argv[2]), 4); os.execvp(sys.argv[3], sys.argv[3:])"
)


class Browser:
    def __init__(self, program: str, folder: Path, dark: bool = False, more: tuple[str, ...] = ()):
        self.program, self.folder, self.dark, self.more = program, folder.resolve(), dark, more
        self.number = 0
        self.answers: dict[int, queue.SimpleQueue] = {}
        self.pages: dict[str, "Page"] = {}  # by session
        self.worker_script = ""  # JavaScript that runs in every worker before its own script
        self.lock = threading.Lock()

    def __enter__(self):
        home = self.folder
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True)
        # Chromium reads commands from its file descriptor 3 and writes to 4
        to_child, self.commands = os.pipe()
        self.events, from_child = os.pipe()
        read_end, write_end = (fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in (to_child, from_child))
        cmd = [
            self.program,
            "--headless=new",
            "--remote-debugging-pipe",
            f"--user-data-dir={home / 'profile'}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-breakpad",
            "--disable-crash-reporter",
            "--window-size=1000,1000",
            "--lang=en-US",
            *self.more,
            "about:blank",
        ]
        if os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")  # Chromium's sandbox does not run as root
        env = dict(
            os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache")
        )
        self.log = open(home / "browser.log", "w")
        self.process = subprocess.Popen(
            [sys.executable, "-c", BECOME, str(read_end), str(write_end), *cmd],
            env=env,
            pass_fds=(read_end, write_end),
            stdin=subprocess.DEVNULL,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        for fd in (to_child, from_child, read_end, write_end):
            os.close(fd)
        threading.Thread(target=self._read, daemon=True).start()
        self.version = self.send("Browser.getVersion", timeout=60)["product"]
        return self

    def __exit__(self, *exc):
        try:
            self.send("Browser.close", timeout=10)
        except Exception:
            pass
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.send_signal(signal.SIGKILL)
            self.process.wait()
        os.close(self.commands)
        self.log.close()

    # ----------------------------------------------------------------------------------- the pipe
    def _read(self) -> None:
        rest = b""
        while chunk := os.read(self.events, 1 << 20):
            *messages, rest = (rest + chunk).split(b"\0")
            for raw in messages:
                message = json.loads(raw)
                if "id" in message:
                    if box := self.answers.pop(message["id"], None):
                        box.put(message)
                elif page := self.pages.get(message.get("sessionId", "")):
                    page._event(message["method"], message["params"], message["sessionId"])
        os.close(self.events)
        for box in list(self.answers.values()):
            box.put({"error": {"message": "the browser ended"}})

    def post(self, method: str, params: dict | None = None, session: str | None = None) -> queue.SimpleQueue:
        with self.lock:
            self.number += 1
            message = {"id": self.number, "method": method, "params": params or {}}
            if session:
                message["sessionId"] = session
            box = self.answers[self.number] = queue.SimpleQueue()
            os.write(self.commands, json.dumps(message).encode() + b"\0")
        return box

    def send(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 60) -> dict:
        try:
            answer = self.post(method, params, session).get(timeout=timeout)
        except queue.Empty:
            raise BrowserError(f"{method}: no answer in {timeout:g} s") from None
        if "error" in answer:
            raise BrowserError(f"{method}: {answer['error']['message']}")
        return answer["result"]

    # ----------------------------------------------------------------------------------- pages
    def context(self) -> str:
        """A browser profile of its own, with nothing stored."""
        return self.send("Target.createBrowserContext")["browserContextId"]

    def open(self, url: str, context: str | None = None, before: str = "") -> "Page":
        """Opens a page in a new tab. `before` is JavaScript that runs in the page before its own scripts."""
        where = {"browserContextId": context} if context else {}
        target = self.send("Target.createTarget", {"url": "about:blank", **where})["targetId"]
        session = self.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        page = Page(self, target, session)
        self.pages[session] = page
        page._start(before)
        page.go(url)
        return page


FIND = """
(() => {
  // what is folded away has a place in the page, but nobody sees it
  const visible = (e) => e.getClientRects().length > 0 && e.checkVisibility({ visibilityProperty: true });
  const text = (e) => (e.innerText || e.textContent || "").trim().replace(/\\s+/g, " ");
  window.__find = (kind, name) => {
    if (kind === "field") {
      const all = [...document.querySelectorAll("label, summary")].filter(visible);
      const label = all.find((l) => text(l) === name) ?? all.find((l) => text(l).startsWith(name));
      return label && (label.htmlFor ? document.getElementById(label.htmlFor) : label.querySelector("input") ?? label);
    }
    const all = [...document.querySelectorAll("button, a, summary")].filter(visible);
    return all.find((b) => text(b) === name) ?? all.find((b) => text(b).startsWith(name));
  };
})()
"""


class Page:
    def __init__(self, browser: Browser, target: str, session: str):
        self.browser, self.target, self.session = browser, target, session
        self.sessions = {session: "page"}  # and the page's workers
        self.requests: list[dict] = []  # {"url", "method", "from", "id", "failed"}
        self.console: list[str] = []
        self.scripts: list[queue.SimpleQueue] = []  # the answers to worker_script, one for every worker
        self.violations: list[str] = []
        self.dialogs: list[str] = []
        self.closed = False
        self.downloads: Path = browser.folder / f"downloads-{session[:8]}"
        self.loaded = threading.Event()

    def _start(self, before: str) -> None:
        self.downloads.mkdir()
        for method, params in (
            ("Page.enable", {}),
            ("Runtime.enable", {}),
            ("Log.enable", {}),
            ("Network.enable", {}),
            ("Audits.enable", {}),
            ("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}),
            ("Emulation.setFocusEmulationEnabled", {"enabled": True}),
            (
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-color-scheme", "value": "dark" if self.browser.dark else "light"}]},
            ),
            ("Page.addScriptToEvaluateOnNewDocument", {"source": f"{before};\n{FIND}"}),
        ):
            self.send(method, params)
        info = self.browser.send("Target.getTargetInfo", {"targetId": self.target})["targetInfo"]
        self.browser.send(
            "Browser.setDownloadBehavior",
            {"behavior": "allow", "downloadPath": str(self.downloads), "browserContextId": info["browserContextId"]},
        )

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        return self.browser.send(method, params, self.session, timeout)

    def _event(self, method: str, p: dict, session: str) -> None:
        source = self.sessions.get(session, "?")
        if method == "Target.attachedToTarget":
            child = p["sessionId"]
            self.sessions[child] = p["targetInfo"]["type"]
            self.browser.pages[child] = self
            for name in ("Runtime.enable", "Log.enable", "Network.enable", "Audits.enable"):
                self.browser.post(name, {}, child)
            if self.browser.worker_script:
                script = {"expression": self.browser.worker_script}
                self.scripts.append(self.browser.post("Runtime.evaluate", script, child))
            self.browser.post("Runtime.runIfWaitingForDebugger", {}, child)
        elif method == "Network.requestWillBeSent":
            self.requests.append(
                {
                    "url": p["request"]["url"],
                    "method": p["request"]["method"],
                    "from": source,
                    "id": p["requestId"],
                    "failed": "",
                }
            )
        elif method == "Network.loadingFailed":
            for request in self.requests:
                if request["id"] == p["requestId"]:
                    request["failed"] = p.get("errorText", "") + " " + p.get("blockedReason", "")
        elif method == "Runtime.consoleAPICalled":
            self.console.append(
                f"{source} {p['type']}: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p["args"])
            )
        elif method == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            self.console.append(f"{source} exception: {d['text']} {d.get('exception', {}).get('description', '')}")
        elif method == "Log.entryAdded":
            self.console.append(f"{source} {p['entry']['level']}: {p['entry']['text']} {p['entry'].get('url', '')}")
        elif method == "Audits.issueAdded":
            details = p["issue"]["details"].get("contentSecurityPolicyIssueDetails")
            if details:
                self.violations.append(
                    f"{source}: {details['violatedDirective']} {details.get('blockedURL', '')} {details['contentSecurityPolicyViolationType']}"
                )
        elif method == "Page.loadEventFired" and session == self.session:
            self.loaded.set()
        elif method == "Page.javascriptDialogOpening":
            self.dialogs.append(p["type"])
            self.browser.post("Page.handleJavaScriptDialog", {"accept": True}, session)

    # ----------------------------------------------------------------------------------- what a person does
    def go(self, url: str) -> None:
        self.loaded.clear()
        answer = self.send("Page.navigate", {"url": url})
        if answer.get("errorText") or not self.loaded.wait(60):
            raise BrowserError(f"{url} did not load: {answer.get('errorText', 'no answer in 60 s')}")

    def reload(self) -> None:
        self.loaded.clear()
        self.browser.post("Page.reload", {}, self.session)
        if not self.loaded.wait(60):
            raise BrowserError("the page did not load again")

    def run(self, expression: str, timeout: float = 60):
        """The value of a JavaScript expression in the page; a promise is waited for."""
        answer = self.send(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True, "userGesture": True},
            timeout,
        )
        if "exceptionDetails" in answer:
            d = answer["exceptionDetails"]
            raise BrowserError(f"{expression[:100]}: {d.get('exception', {}).get('description', d['text'])}")
        return answer["result"].get("value")

    def run_in_worker(self, expression: str):
        """The value of a JavaScript expression in the page's newest worker."""
        worker = [session for session, kind in self.sessions.items() if kind == "worker"][-1]
        answer = self.browser.send(
            "Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True}, worker
        )
        if "exceptionDetails" in answer:
            raise BrowserError(f"{expression[:100]}: {answer['exceptionDetails']}")
        return answer["result"].get("value")

    def text(self) -> str:
        """What the page shows, as text."""
        return self.run("document.body.innerText") or ""

    def state(self) -> str:
        """What to say of the page when a check fails: what it complains of, what broke in it, and what it shows."""
        told = "[...document.querySelectorAll('[role=alert], .problem, .status')].map(e => e.innerText.trim())"
        told = self.run(f"[...new Set({told})].filter(Boolean)")
        broken = [line for line in self.console if " exception: " in line]
        for box in self.scripts:
            answer = {} if box.empty() else box.get()
            if wrong := answer.get("error") or answer.get("result", {}).get("exceptionDetails"):
                why = wrong.get("exception", {}).get("description") or wrong
                broken.append(f"the check's own script for a worker: {why}")
        parts = [f"It says {told}. " if told else "", f"Broken: {broken[:3]}. " if broken else ""]
        return f"{''.join(parts)}The page shows: {self.text()[:700]!r}"

    def wait(self, condition: str, what: str, seconds: float = 60):
        """Waits until a JavaScript expression is true in the page, and returns its value."""
        end = time.monotonic() + seconds
        while True:
            if value := self.run(
                f"(() => {{ const value = ({condition}); return value instanceof Node ? true : value; }})()"
            ):
                return value
            if time.monotonic() > end:
                raise BrowserError(f"after {seconds:g} s: no {what}. {self.state()}")
            time.sleep(0.1)

    def wait_text(self, text: str, seconds: float = 60) -> None:
        self.wait(f"document.body.innerText.includes({json.dumps(text)})", f"text {text!r}", seconds)

    def _press(self, kind: str, name: str, seconds: float) -> None:
        find = f"__find({json.dumps(kind)}, {json.dumps(name)})"
        self.wait(f"(e => e && !e.matches(':disabled'))({find})", f"{kind} {name!r} that can be used", seconds)
        place = f"""(async (e) => {{
          e.scrollIntoView({{ block: "center", behavior: "instant" }});
          await new Promise((next) => requestAnimationFrame(() => requestAnimationFrame(next)));
          const r = e.getClientRects()[0];
          if (!r) return null; // the page has just drawn it anew
          const x = r.x + r.width / 2, y = r.y + r.height / 2;
          if (!e.contains(document.elementFromPoint(x, y))) return null;
          window.__pressed = false;
          e.addEventListener("click", () => {{ window.__pressed = true; }}, {{ once: true, capture: true }});
          return [x, y];
        }})({find})"""
        end = time.monotonic() + seconds
        while True:
            if at := self.run(place):
                for step in ("mouseMoved", "mousePressed", "mouseReleased"):
                    moving = step == "mouseMoved"
                    self.send(
                        "Input.dispatchMouseEvent",
                        {
                            "type": step,
                            "x": at[0],
                            "y": at[1],
                            "button": "none" if moving else "left",
                            "clickCount": 0 if moving else 1,
                        },
                    )
                if self.run("window.__pressed") is not False:
                    return
            if time.monotonic() > end:  # it moves away from the mouse, or something lies over it
                raise BrowserError(f"{kind} {name!r} cannot be reached with the mouse")

    def click(self, name: str, seconds: float = 30) -> None:
        """Clicks the button or link with this text, or else the first one that starts with it."""
        self._press("button", name, seconds)

    def fill(self, label: str, value: str, seconds: float = 30) -> None:
        """Types into the field with this label, in place of what it holds."""
        self._press("field", label, seconds)
        self.run("document.activeElement.select && document.activeElement.select()")
        if value:
            self.send("Input.insertText", {"text": value})
        else:
            self.key("Backspace", 8)

    def tick(self, label: str) -> None:
        """Clicks the box or the choice with this label."""
        self._press("field", label, 30)

    def key(self, name: str, code: int) -> None:
        for kind in ("keyDown", "keyUp"):
            self.send(
                "Input.dispatchKeyEvent",
                {
                    "type": kind,
                    "key": name,
                    "code": name,
                    "windowsVirtualKeyCode": code,
                    **({"text": "\r"} if name == "Enter" and kind == "keyDown" else {}),
                },
            )

    def choose_file(self, label: str, file: Path) -> None:
        find = f"__find('field', {json.dumps(label)})"
        handle = self.send("Runtime.evaluate", {"expression": find})["result"]["objectId"]
        self.send("DOM.setFileInputFiles", {"files": [str(file.resolve())], "objectId": handle})

    def screenshot(self, file: Path, width: int = 1000, height: int = 0, scale: float = 1) -> None:
        """The whole page as a picture, at this width; `height` cuts it."""
        self.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": 900, "deviceScaleFactor": scale, "mobile": False},
        )
        full = height or int(self.run("Math.ceil(document.documentElement.getBoundingClientRect().height)"))
        data = self.send(
            "Page.captureScreenshot",
            {
                "format": "png",
                "captureBeyondViewport": True,
                "clip": {"x": 0, "y": 0, "width": width, "height": max(full, 200), "scale": 1},
            },
        )["data"]
        file.write_bytes(base64.b64decode(data))
        self.send("Emulation.clearDeviceMetricsOverride")

    def close(self) -> None:
        """Closes the tab, which frees its memory. What it recorded stays."""
        if not self.closed:
            self.closed = True
            self.browser.send("Target.closeTarget", {"targetId": self.target})
