#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Commit 4.6 check: the wallet page (site/), the program that makes a site of it (bin/make_site.mjs), and the build
# without the names of the build machine's folders. Standard library only.
#
# It needs dist/ and build/site-parts from bin/build_all.sh, node_modules, Node.js 20 or newer, Chromium, and the test
# chain of tests/ombre/ombre_testnet.py. It copies the chain, starts ombred (testnet, offline, --fixed-difficulty 1) and
# ombre-wallet-rpc, makes a site for an address of this computer, serves it with the headers of its _headers file, and
# uses it in a headless Chromium as a person does (tests/ombre/browser.py): it clicks, types and reads. Expected values
# come from Ombre's utils/ombre/block1.py, Ombre's word list, ombred and ombre-wallet-rpc. It checks:
#   1  the sources: no HTML made of strings, no eval, nothing from node_modules in the page; the build scripts
#   2  no folder of this machine in dist/ and build/site-parts; the packages in the worker; nothing of OpenSSL
#   3  bin/make_site.mjs: the files, their sums, the headers and the hosts' settings, for several nodes on one server
#      too; what it refuses
#   4  a new wallet: password rules, 25 words of Ombre's list with a right checksum, the keys and the address that they
#      stand for, the question for three of them; its randomness comes from the browser's generator alone
#   5  what the browser stores: nothing readable, neither words nor keys nor addresses
#   6  a payment to the page and one from it, each proven by ombre-wallet-rpc, to the atomic unit; addresses and amounts
#      that it refuses; history; everything sent
#   7  locking, wrong and right passwords, a reload, a second tab, the automatic lock, removal
#   8  exported files open in ombre-wallet-rpc, and its files open in the page, with a longer password if theirs is weak;
#      the words and the exported files are gone from the page when the person has been elsewhere in the wallet
#   9  a wallet restored from its 25 words, from the first block, a day and a block, with its claim in block 1
#  10  nodes: a node of another network, one that is gone, one that comes back; one answer or two that get lost after the
#      node took a payment, or a refusal after a lost answer; a payment that the node refuses; a fee out of all
#      proportion. And two entries of the history that wallet2 knows little of: a payment to the wallet itself, and one
#      of coins from before the restore block
#  11  what others can write into the chain, lock times and block times, given to the page by changing what the library
#      says; mishaps in the worker: an error after a payment, a lock during a removal, a wallet that cannot be restored,
#      a node that owes an answer; other blocks in the place of the last 100, and of more
#  12  the automatic lock during and after a long scan, and after the computer's sleep
#  13  the page and its worker ask nobody but the site and its nodes; the security headers hold; bin/check_site.py
#      finds what is right and what is wrong with a hosted site
#
# Run from the web wallet's source folder, after the chain is built (the runner does both):
#   python3.15 tests/ombre/commit-4.6-check.py --ombre <Ombre source folder>
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This check needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, base64, gzip, hashlib, http.client, http.server, importlib.util, json, os, pwd, re, shutil
import subprocess, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import browser as br
import ombre_testnet as tn
import site_server as ss


def load(name: str):
    """A module from a file whose name is not a Python name, such as another check."""
    spec = importlib.util.spec_from_file_location(re.sub(r"\W", "_", name), HERE / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


c45 = load("commit-4.5-check.py")  # its expected values: keys, addresses and words of test wallets
check, say, Section, COIN = c45.check, c45.say, c45.Section, c45.COIN
WORK = Path("build/check-4.6")
PASSWORD = "a password for the check"
FROM_B = 12_345_678_901  # 12.345678901 OMB: ombre-wallet-rpc to the page
TO_B = 2_000_000_003  # 2.000000003 OMB: the page to ombre-wallet-rpc
FROM_A = 1_234_567_891_234  # 1,234.567891234 OMB: test wallet 1, in the page, to B


def omb(units: int) -> str:
    """An amount as the page writes it in a sentence."""
    text = f"{units // COIN}.{units % COIN:09d}".rstrip("0")
    return text.rstrip(".")


def shown(units: int) -> str:
    """An amount as the page shows it on its own, all 9 decimals."""
    return f"{units // COIN}.{units % COIN:09d}\u00a0OMB"


# ---------------------------------------------------------------- 1, 2: sources and builds
def static_checks(args) -> bool:
    page = {p.name: p.read_text() for p in Path("site/src").glob("*.ts") if p.name != "worker.ts"}
    risky = re.compile(
        r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc|createContextualFragment"
    )
    found = [f"{name}: {m[0]}" for name, text in page.items() for m in [risky.search(text)] if m]
    check(
        len(page) >= 9 and not found,
        "the page makes no HTML out of strings and runs no code made of strings",
        str(found),
    )
    build_all = Path("bin/build_all.sh").read_text()
    check(
        "command -v" in build_all and "commit-3.16-check.py" in build_all and "npm run build_site" in build_all,
        "bin/build_all.sh names a missing program and an Ombre older than 3.16 at once, and bundles the page",
    )
    parts = Path("build/site-parts")
    names = ("app.js", "worker.js", "packages.txt", "notices.txt", "version.txt")
    if not check(
        all((parts / n).is_file() for n in names) and Path("dist/monero.js").is_file(),
        "dist/ and the page's bundles are built",
        "run bin/build_all.sh",
    ):
        return False
    sources = [*Path("site/src").iterdir(), Path("webpack.site.js"), Path("dist/monero.js")]
    old = [str(p) for p in sources if p.stat().st_mtime > min((parts / n).stat().st_mtime for n in names[:2])]
    check(not old, "the bundles are newer than their sources", f"run npm run build_site: newer {old}")

    # the WebAssembly is packed into dist/monero.js and worker.js: unpack it to read the names in it
    def wasm(file: Path) -> bytes:
        packed = re.search(r"data:application/octet-stream;base64,([A-Za-z0-9+/=]{1000,})", file.read_text())
        return gzip.decompress(base64.b64decode(packed[1]))

    folders = {
        str(Path.cwd()),
        str(args.ombre),
        pwd.getpwuid(os.geteuid()).pw_dir,
        *filter(None, [os.environ.get("EMSDK")]),
    }
    folders = {f.encode() for f in folders if len(f) > 5}
    library, worker = wasm(Path("dist/monero.js")), wasm(parts / "worker.js")
    named = [
        f"{f.decode()} in {name}"
        for f in folders
        for name, data in (
            ("the WebAssembly", library),
            ("worker.js", (parts / "worker.js").read_bytes()),
            ("app.js", (parts / "app.js").read_bytes()),
        )
        if f in data
    ]
    check(
        library[:4] == b"\0asm" and not named and b"ombre/src/wallet/wallet2.cpp" in library,
        "neither the WebAssembly nor the bundles name a folder of this machine; the wallet's messages name Ombre's "
        "sources by their place in Ombre's folder",
        "; ".join(named) or "no source is named ombre/src/wallet/wallet2.cpp",
    )
    check(library == worker, "worker.js holds the WebAssembly of dist/monero.js")
    openssl = re.compile(rb"OpenSSL|crypto/\w+/\w+\.c\b")  # what its messages name themselves by
    built_for_headers = Path("build/openssl/lib/libcrypto.a").read_bytes()
    check(
        not openssl.search(library) and len(set(openssl.findall(built_for_headers))) > 100,
        "nothing of OpenSSL is in the WebAssembly: it is built for its headers only",
        f"found {set(openssl.findall(library))}",
    )
    packages = re.findall(r"^-{100}\n(\S+) (\S+), ", (parts / "packages.txt").read_text(), re.M)
    unwanted = {
        "crypto-browserify",
        "elliptic",
        "bn.js",
        "pbkdf2",
        "sha.js",
        "cipher-base",
        "memfs",
        "stream-http",
        "qs",
    } & {n for n, _ in packages}
    check(
        20 < len(packages) < 60 and not unwanted,
        f"worker.js holds {len(packages)} npm packages, and none of the stand-ins for Node.js's crypto, files and http",
        f"{len(packages)} packages; {sorted(unwanted)}",
    )
    return True


# ---------------------------------------------------------------- 3: making a site
def make_site_checks(args) -> None:
    folder = WORK / "made"
    settings = {
        "network": "testnet",
        "site": "https://wallet.example.org",
        "nodes": ["https://node.example.org", "https://node2.example.org:8443"],
        "explorer": "https://explorer.example.org",
    }
    made = ss.make_site(args.node, folder / "site", settings)
    if not check(
        made.returncode == 0, "bin/make_site.mjs makes a site for a public address", made.stdout + made.stderr
    ):
        return
    site, hosting = folder / "site", folder / "site-hosting"
    files = {str(p.relative_to(site)): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    sums = dict(line.split("  ")[::-1] for line in files["SHA256SUMS"].decode().splitlines())
    check(
        sums == {n: hashlib.sha256(d).hexdigest() for n, d in files.items() if n != "SHA256SUMS"},
        f"SHA256SUMS lists the site's {len(files)} files, itself left out, with their sums",
    )
    html = files["index.html"].decode()
    linked = re.findall(r'(?:src|href)="/(assets/[^"]+)" integrity="sha384-([^"]+)"', html)
    right = [base64.b64encode(hashlib.sha384(files[n]).digest()).decode() == digest for n, digest in linked]
    check(
        len(linked) == 2
        and all(right)
        and html.count("<script") == 1
        and "<style" not in html
        and "{{" not in html
        and not [n for n in files if n.endswith(".map")]
        and max(map(len, files.values())) < 25 * 2**20,
        "index.html: one script and one style sheet, each with its hash, nothing inline; no source maps, no file above "
        "Cloudflare's 25 MiB",
    )
    check(
        'translate="no"' in html and '<meta name="google" content="notranslate">' in html,
        "index.html keeps the browser from sending the page to a translation service",
    )
    rules = ss.parse_headers(files["_headers"].decode())
    main, asset = ss.headers_for(rules, "/"), ss.headers_for(rules, "/" + linked[0][0])
    policy = dict(part.split(" ", 1) for part in main["Content-Security-Policy"].split("; "))
    check(
        policy
        == {
            "default-src": "'none'",
            "script-src": "'self' 'wasm-unsafe-eval'",
            "worker-src": "'self'",
            "style-src": "'self'",
            "font-src": "'self'",
            "img-src": "'self'",
            "manifest-src": "'self'",  # since commit 4.7
            "connect-src": " ".join(settings["nodes"]),
            "base-uri": "'none'",
            "form-action": "'none'",
            "frame-ancestors": "'none'",
            "require-trusted-types-for": "'script'",
            "trusted-types": "ombre-worker",
        },
        "_headers: the Content-Security-Policy allows the site's own files and its nodes, and nothing else",
        str(policy),
    )
    check(
        main["Strict-Transport-Security"] == "max-age=31536000"
        and main["X-Content-Type-Options"] == "nosniff"
        and main["Referrer-Policy"] == "no-referrer"
        and main["Cross-Origin-Opener-Policy"] == "same-origin"
        and main["X-Frame-Options"] == "DENY"
        and "no-transform" in main["Cache-Control"]
        and asset["Cache-Control"] == "public, max-age=31536000, immutable"
        and asset["Content-Security-Policy"] == main["Content-Security-Policy"],
        "_headers: HSTS, nosniff, no referrer, no frames, no rewriting on the way; files with a hash in their name may "
        "be kept for good",
        str(main),
    )
    licences = files["licenses.txt"].decode()
    check(
        all(
            text in licences
            for text in (
                *("The Monero Project", "woodser", "Boost Software License", "SIL OPEN FONT LICENSE", "axios"),
                "Mesnil",  # a notice inside the code of crypto-js, which its licence file does not have
            )
        )
        and b"The licences of what is in here: /licenses.txt" in Path("build/site-parts/worker.js").read_bytes()[:200],
        "licenses.txt holds the licences of what the site contains",
    )

    wrangler = json.loads(re.sub(r"^//.*$", "", (hosting / "wrangler.jsonc").read_text(), flags=re.M))
    check(
        wrangler["routes"] == [{"pattern": "wallet.example.org", "custom_domain": True}]
        and wrangler["workers_dev"] is False
        and wrangler["preview_urls"] is False
        and (hosting / wrangler["assets"]["directory"]).resolve() == site.resolve(),
        "wrangler.jsonc: the site at its own address, and no copies at others",
        str(wrangler),
    )
    options = dict(
        line.split("=", 1)
        for line in (hosting / "ombred-node.example.org.conf").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    known = subprocess.run([str(args.ombre_bin / "ombred"), "--help"], capture_output=True, text=True).stdout
    check(
        options
        == {
            "testnet": "1",
            "rpc-restricted-bind-ip": "127.0.0.1",
            "rpc-restricted-bind-port": "29749",
            "rpc-access-control-origins": settings["site"],
            "disable-rpc-ban": "1",
            "rpc-max-connections-per-private-ip": "100",
        }
        and all(f"--{name} " in known for name in options),
        "the node's ombred settings: options that ombred has, the page's address allowed, on this machine only",
        str(options),
    )
    names = ("node.example.org", "node2.example.org-8443")  # a port is part of the name since commit 4.7
    first, second = ((hosting / f"nginx-{name}.conf").read_text() for name in names)
    check(
        "server_name node2.example.org;" in second
        and "proxy_pass http://127.0.0.1:29749;" in second
        and "limit_req " in second
        and "give it --https-port 8443." in second
        and "--https-port" not in first
        and second.count("{") == second.count("}"),
        "the node's nginx settings: its name, ombred's restricted port, limits for each client",
        second,
    )
    names = [re.findall(r"^map \S+ (\S+) \{|zone=(\w+):", text, re.M) for text in (first, second)]
    check(
        len(names[0]) == len(names[1]) == 3 and not set(names[0]) & set(names[1]),
        "the settings of two nodes have no name in common, so that nginx takes both on one server",
        str(names),
    )

    refused = {
        "a node without HTTPS": {"nodes": ["http://node.example.org"]},
        "a site without HTTPS": {"site": "http://wallet.example.org"},
        "a path": {"site": "https://wallet.example.org/wallet"},
        "a slash at the end": {"nodes": ["https://node.example.org/"]},
        "no node": {"nodes": []},
        "a node on the visitor's own computer": {"nodes": ["http://127.0.0.1:29749"]},
        "an unknown network": {"network": "main"},
        "a misspelt setting": {"node": "https://node.example.org"},
        "the same node twice": {"nodes": ["https://node.example.org"] * 2},
        "two nodes with one host name": {"nodes": ["https://node.example.org", "https://node.example.org:8443"]},
        "a header line that is too long": {
            "nodes": [f"https://node{i}.a-rather-long-name.example.org" for i in range(60)]
        },
    }
    wrong = [
        name
        for name, change in refused.items()
        if ss.make_site(args.node, folder / "refused", settings | change).returncode == 0
    ]
    check(
        not wrong and not (folder / "refused" / "index.html").exists(),
        f"bin/make_site.mjs refuses {len(refused)} wrong settings",
        f"accepted: {wrong}",
    )
    (folder / "other").mkdir()
    (folder / "other" / "photo").write_text("x")
    kept = ss.make_site(args.node, folder / "other", settings)
    check(
        kept.returncode != 0 and (folder / "other" / "photo").is_file(),
        "and it does not write over a folder that holds something else",
    )


# ---------------------------------------------------------------- the nodes that the page talks to
class Node(http.server.BaseHTTPRequestHandler):
    """A node behind a proxy: it passes requests on to ombred and notes them. It can lose an answer on the way back, say
    something else, or leave a question waiting."""

    protocol_version = "HTTP/1.1"
    daemon_url = ""
    other_network = False  # answers as a node of mainnet
    lose: dict = {}  # paths, and how many of the next answers of each get lost
    says: dict = {}  # paths, and what the node says there once, after the answers that get lost, without asking ombred
    holds: set = set()  # paths whose questions wait as long as they are in here
    fees = 1  # what the node's fee estimates are multiplied with
    asked: list = []

    def log_message(self, *args):
        pass

    def forward(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.asked.append((self.command, self.path))
        said = b""
        if self.other_network:
            said = b'{"result": {"nettype": "mainnet", "height": 5}}'
        elif self.command == "POST" and self.path in self.says and not self.lose.get(self.path):
            said = json.dumps(self.says.pop(self.path)).encode()
        if said:
            allowed = {"Access-Control-Allow-Origin": self.headers["Origin"], "Content-Type": "application/json"}
            return self.reply(200, {**allowed, "Access-Control-Allow-Headers": "Content-Type"}, said)
        while self.command == "POST" and self.path in self.holds:
            time.sleep(0.05)
        upstream = http.client.HTTPConnection(self.daemon_url, timeout=120)
        try:
            upstream.request(
                self.command,
                self.path,
                body,
                {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection", "content-length")},
            )
            answer = upstream.getresponse()
            data = answer.read()
        except OSError:
            self.close_connection = True  # the daemon is gone, and so is this node
            self.connection.close()
            return None
        finally:
            upstream.close()
        if self.command == "POST" and self.lose.get(self.path):
            self.lose[self.path] -= 1  # as nginx says it; a connection that just ends makes a browser ask again itself
            return self.reply(502, {"Access-Control-Allow-Origin": self.headers["Origin"]}, b"")
        if self.fees != 1 and b"get_fee_estimate" in body:
            estimate = json.loads(data)
            estimate["result"] |= {
                "fee": estimate["result"]["fee"] * self.fees,
                "fees": [fee * self.fees for fee in estimate["result"]["fees"]],
            }
            data = json.dumps(estimate).encode()
        return self.reply(
            answer.status,
            {k: v for k, v in answer.getheaders() if k.lower() not in ("content-length", "connection", "keep-alive")},
            data,
        )

    def reply(self, status: int, headers: dict, data: bytes) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_OPTIONS = forward


class QuietServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # a browser that ends a connection, or an answer lost on purpose


def serve_node(**what) -> tuple[http.server.ThreadingHTTPServer, type[Node]]:
    kind = type("OneNode", (Node,), {"lose": {}, "says": {}, "holds": set(), "asked": [], **what})
    server = QuietServer(("127.0.0.1", 0), kind)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, kind


# ---------------------------------------------------------------- the page
READ_STORE = """(async () => {
  const done = (request) => new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const database = await done(indexedDB.open("ombre-wallet", 1));
  const all = (store) => done(database.transaction(store).objectStore(store).getAll());
  const text = (bytes) => {
    let s = "";
    for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.subarray(i, i + 8192));
    return btoa(s);
  };
  const files = (await all("files")).map(({ keys, cache }) => [text(keys), text(cache)]);
  const found = { wallets: await all("wallets"), files, settings: { ...localStorage } };
  database.close();
  return found;
})()"""


class Wallets:
    """What the page checks share: the programs, the site, and how to do the usual things in the page."""

    def __init__(self, args, record, expect, daemon, wallet, browser, server, node):
        self.args, self.record, self.expect = args, record, expect
        self.daemon, self.wallet, self.browser, self.server, self.node = daemon, wallet, browser, server, node
        self.pictures = 0

    def picture(self, page, name: str) -> None:
        if self.args.pictures:
            self.pictures += 1
            Path(self.args.pictures).mkdir(parents=True, exist_ok=True)
            page.screenshot(Path(self.args.pictures) / f"{self.pictures:02d}-{name}.png")

    def open(self, before: str = ""):
        page = self.browser.open(self.server.url + "/", self.browser.context(), before)
        page.wait("document.querySelector('h1')", "start screen")
        return page

    def look(self, page) -> None:
        """Makes the page look at the chain now, as it does when somebody comes back to its tab."""
        page.run("document.dispatchEvent(new Event('visibilitychange'))")

    def mine(self, blocks: int, page=None) -> int:
        self.daemon.mine(blocks, self.record["burn_address"])
        height = self.daemon.height()
        if page:
            self.look(page)
            page.wait_text(f"Up to date at block {height:,}", 60)
        return height

    def problem(self, page) -> str:
        return page.wait(
            "[...document.querySelectorAll('.problem')].map(e => e.innerText).find(Boolean)", "a problem said", 60
        )

    def create(self, page, picture: bool = False) -> list[str]:
        """Creates a wallet up to the 25 words, and returns them."""
        page.click("Create a new wallet")
        page.fill("Password", PASSWORD)
        page.fill("Password again", PASSWORD)
        if picture:
            self.picture(page, "create")
        page.click("Create wallet")
        page.wait_text("Write down these 25 words")
        return page.run("[...document.querySelectorAll('.words li')].map(e => e.innerText)")

    def keep(self, page, words: list[str]) -> str:
        """Types the words that the page asks back, and returns the address of the wallet that it stores then."""
        page.click("I have written them down")
        page.wait_text("Check your paper")
        for label in page.run("[...document.querySelectorAll('label')].map(e => e.innerText)"):
            page.fill(label, words[int(label.split()[1]) - 1])
        page.click("Finish")
        self.ready(page)
        return page.run("document.querySelector('p.address').textContent")

    def restore(self, page, words: str, start: tuple[str, str, str] | None = None) -> None:
        page.click("Restore a wallet from its 25 words")
        page.fill("The 25 words", words)
        if start:
            choice, label, value = start
            page.tick(choice)
            page.run(
                f"(e => {{ e.value = {json.dumps(value)}; e.dispatchEvent(new Event('input')); }})(__find('field', {json.dumps(label)}))"
            )
        page.fill("Password", PASSWORD)
        page.fill("Password again", PASSWORD)
        page.click("Restore wallet")

    def ready(self, page, seconds: float = 90) -> None:
        page.wait_text("Up to date at block", seconds)

    def balance(self, page) -> str:
        return page.run("document.querySelector('.balance').textContent")

    def settings(self, page, *parts: str) -> None:
        """Opens parts of the wallet's settings; since commit 4.7 each one is folded away."""
        page.click("Settings")
        for part in parts:
            page.click(part)

    def pay(self, page, address: str, units: int | None) -> dict:
        """Fills in a payment and stops where the page asks to check it. Returns what it shows there."""
        page.click("Send")
        page.fill("To", address)
        if units is None:
            page.tick("Everything")
        else:
            page.fill("Amount in OMB", omb(units))
        page.click("Check the payment")
        page.wait_text("Together", 120)
        rows = page.run(
            "Object.fromEntries([...document.querySelectorAll('section dl > div')].map(e => [e.querySelector('dt').textContent, (e.querySelector('code, .money')).textContent]))"
        )
        return rows


def units_of(text: str) -> int:
    """The atomic units of an amount that the page shows."""
    whole, decimals = re.fullmatch(r"[+−]?(\d+)\.(\d{9})\u00a0OMB", text).groups()
    return int(whole) * COIN + int(decimals)


def from_keys(wallet: tn.Wallet, name: str, keys: dict) -> None:
    """Makes a wallet of the test chain in ombre-wallet-rpc, without a password, and scans the chain."""
    wallet.rpc(
        "generate_from_keys",
        {
            "filename": name,
            "password": "",
            "address": keys["address"],
            "spendkey": keys["spend_secret"],
            "viewkey": keys["view_secret"],
            "restore_height": 0,
        },
    )
    wallet.rpc("refresh")


def key_of(words: list[str], expect) -> str:
    """The private spend key that 25 words stand for (Ombre's src/mnemonics/electrum-words.cpp, backwards)."""
    n, index = len(expect.words), {w: i for i, w in enumerate(expect.words)}
    key = b""
    for i in range(0, 24, 3):
        a, b, c = (index[w] for w in words[i : i + 3])
        key += (a + n * ((b - a) % n) + n * n * ((c - b) % n)).to_bytes(4, "little")
    return key.hex()


# ---------------------------------------------------------------- 4 to 7: a new wallet
def new_wallet(t: Wallets) -> None:
    page = t.open()
    t.picture(page, "start")
    check("This is Ombre's testnet" in page.text(), "the start screen says that this is the testnet")
    page.click("Create a new wallet")
    page.fill("Password", "short")
    page.click("Create wallet")
    short = t.problem(page)
    page.fill("Password", PASSWORD)
    page.fill("Password again", PASSWORD + "!")
    page.click("Create wallet")
    page.wait_text("The two passwords differ.")
    check("needs 12 characters" in short, "a short password and one that is not repeated are refused", short)
    page.click("Back")
    words = t.create(page, picture=True)
    height = int(re.search(r"block ([\d,]+)\.", page.text())[1].replace(",", ""))
    t.picture(page, "words")
    key = key_of(words, t.expect)
    want = t.expect.wallet("testnet", key, "0" * 16)
    check(
        len(words) == 25 and " ".join(words) == want["seed"] and height == t.daemon.height() - 10,
        "a new wallet: 25 words of Ombre's list with their checksum, and a block ten below the chain's end to restore "
        "from",
        f"{len(words)} words, block {height}",
    )
    page.click("I have written them down")
    page.wait_text("Check your paper")
    asked = [
        int(label.split()[1]) for label in page.run("[...document.querySelectorAll('label')].map(e => e.innerText)")
    ]
    for place in asked:
        page.fill(f"Word {place}", words[place - 1] if place != asked[1] else "wrong")
    page.click("Finish")
    wrong = t.problem(page)
    none_yet = page.run(READ_STORE)["wallets"]
    page.fill(f"Word {asked[1]}", words[asked[1] - 1])
    page.click("Finish")
    t.ready(page)
    check(
        len(set(asked)) == 3 and "not the word" in wrong and none_yet == [],
        "three of the words are asked back, a wrong one is refused, and the wallet is stored only then",
        f"{asked}, {wrong!r}, {len(none_yet)} stored",
    )
    address = page.run("document.querySelector('p.address').textContent")
    check(
        address == want["primary"],
        "the page's address belongs to the keys that the words stand for",
        f"{address} != {want['primary']}",
    )

    # 5 what the browser stores
    store = page.run(READ_STORE)
    files = [base64.b64decode(part) for pair in store["files"] for part in pair]
    everything = json.dumps([store["wallets"], store["settings"]]).encode() + b"".join(files)
    secrets = [
        PASSWORD.encode(),
        address.encode(),
        " ".join(words[:3]).encode(),
        *(bytes.fromhex(want[k]) for k in ("view", "public_spend", "public_view")),
        bytes.fromhex(key),
        key.encode(),
        want["view"].encode(),
    ]
    check(
        len(store["wallets"]) == 1 and len(files) == 2 and all(files) and not [s for s in secrets if s in everything],
        "the browser stores two files for it, in which neither password, words, keys nor address can be read",
        f"{len(files)} files; found {len([s for s in secrets if s in everything])} secrets",
    )

    # 6 payments
    b = t.record["wallets"][1]
    sent = t.wallet.rpc("transfer", {"destinations": [{"amount": FROM_B, "address": address}], "account_index": 0})
    t.look(page)
    page.click("History")
    page.wait_text("Waits for a block", 60)
    check(
        t.balance(page) == shown(FROM_B)
        and "It can be spent 10 blocks after its payment is in a block." in page.text(),
        "a payment shows while it waits for a block",
        page.text()[:500],
    )
    t.mine(1, page)
    page.wait_text("Can be spent in 9 blocks")
    check("Received for" not in page.text(), "the main address has no note")
    page.run("""(() => {
      const status = document.querySelector(".status"), said = window.__said = [];
      new MutationObserver(() => said.push(status.textContent)).observe(status, { childList: true });
    })()""")
    t.mine(9, page)
    page.wait("!document.body.innerText.includes('can be spent')", "unlocked balance")
    said = page.run("window.__said")
    check(
        said and all(text.startswith("Up to date at block ") for text in said),
        "nine blocks more, and the wallet is up to date all the time: it does not say that it scans the chain again",
        str(said),
    )
    page.click("Received")
    text = page.text()
    check(
        t.balance(page) == shown(FROM_B) and sent["tx_hash"] in text and "+" + shown(FROM_B) in text,
        f"the page receives {omb(FROM_B)} OMB from ombre-wallet-rpc, spendable after ten blocks",
        text[:600],
    )
    t.picture(page, "history")

    # refusals: addresses and amounts
    page.click("Send")
    main = t.expect.wallet("mainnet", b["spend_secret"], "0" * 16)["primary"]
    monero = t.expect.b1.address(53, bytes.fromhex(want["public_spend"]), bytes.fromhex(want["public_view"]))
    said = {}
    for name, bad in (("nonsense", "hello"), ("mainnet", main), ("Monero", monero), ("cut", b["address"][:-1])):
        page.fill("To", bad)
        page.fill("Amount in OMB", "1")
        page.click("Check the payment")
        said[name] = t.problem(page)
    check(
        set(said.values()) == {"This is not an address of Ombre's testnet. Copy the whole address again."},
        f"{len(said)} wrong addresses are refused: nonsense, mainnet's, Monero's, one letter missing",
        str(said),
    )
    page.fill("To", b["address"])
    said = {}
    for amount in ("", "0", "1,5", "1.0000000001", "-1", "1e3", "2000000000", omb(FROM_B), "12.345678902"):
        page.fill("Amount in OMB", amount)
        page.click("Check the payment")
        said[amount] = t.problem(page)
    said_of = list(said.values())
    check(
        said_of[1] == "The amount must be more than 0."
        and said_of[3] == "An amount has at most 9 decimals."
        and said_of[6].startswith("That is more than all")
        and said_of[-1] == said_of[-2] == "The wallet does not hold that much, counting the fee.",
        f"{len(said)} wrong amounts are refused, each with its reason",
        str(said),
    )
    t.picture(page, "send-refused")

    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    b_before = t.wallet.rpc("get_balance", {"account_index": 0})["balance"]
    rows = t.pay(page, b_address, TO_B)
    fee = units_of(rows["Fee"])
    check(
        rows["To"] == b_address
        and units_of(rows["Amount"]) == TO_B
        and units_of(rows["Together"]) == TO_B + fee
        and 0 < fee < COIN // 10,
        "before it sends, the page shows the address, the amount, the fee and their sum",
        str(rows),
    )
    t.picture(page, "check-payment")
    page.click("Change it")
    check(
        page.run("[...document.querySelectorAll('section textarea, section input.amount')].map(e => e.value)")
        == [b_address, omb(TO_B)]
        and not t.daemon.rpc("get_info")["tx_pool_size"],
        "a payment can be changed before it goes out, and none has gone out",
    )
    page.click("Check the payment")
    page.click(f"Send {omb(TO_B)} OMB")
    page.wait_text("is on its way")
    t.picture(page, "sent")
    tx_hash = page.run("document.querySelector('.codes code').textContent")
    entry = t.daemon.transaction(tx_hash)
    rct = entry["tx"]["rct_signatures"]
    check(
        entry["in_pool"]
        and rct["type"] == 6
        and {len(i["key"]["key_offsets"]) for i in entry["tx"]["vin"]} == {16}
        and all("tagged_key" in o["target"] for o in entry["tx"]["vout"]),
        "the payment is in the node's pool: RingCT type 6, rings of 16, view tags",
        f"type {rct['type']}",
    )
    fee = rct["txnFee"]
    t.mine(10, page)
    t.wallet.rpc("refresh")
    b_after = t.wallet.rpc("get_balance", {"account_index": 0})["balance"]
    left = FROM_B - TO_B - fee
    check(b_after - b_before == TO_B, f"ombre-wallet-rpc receives exactly {omb(TO_B)} OMB", f"{b_after - b_before}")
    check(
        t.balance(page) == shown(left),
        "the page's balance is what is left, to the atomic unit",
        f"{t.balance(page)} != {shown(left)}",
    )

    # everything
    rows = t.pay(page, b_address, None) if page.click("Start a new payment") is None else {}
    amount, fee = units_of(rows["Amount"]), units_of(rows["Fee"])
    page.click(f"Send {omb(amount)} OMB")
    page.wait_text("is on its way")
    t.mine(1, page)
    page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(0))}", "an empty wallet")
    t.wallet.rpc("refresh")
    check(
        amount + fee == left and t.wallet.rpc("get_balance", {"account_index": 0})["balance"] == b_after + amount,
        "everything can be sent: the amount and its fee are the whole balance, and nothing is left",
        f"{amount} + {fee} != {left}",
    )

    # 7 locking
    page.click("Receive")
    page.fill("What is the new address for?", "the garden")
    page.click("Make another address")
    page.wait_text("the garden")
    sub = page.run("document.querySelector('.codes code').textContent")
    page.click("Lock")
    page.wait_text("Open your wallet")
    workers = page.run("performance.getEntriesByType('resource').filter(r => r.name.includes('worker')).length")
    page.reload()
    page.wait_text("Open your wallet")
    t.picture(page, "start-with-wallet")
    page.click("Open")
    page.fill("Password", "not the password")
    page.click("Open")
    refused = t.problem(page)
    page.fill("Password", PASSWORD)
    page.click("Open")
    page.wait_text("the garden", 60)
    t.ready(page)
    page.click("History")
    entries = page.run("[...document.querySelectorAll('.history .what')].map(e => e.firstChild.textContent)")
    check(
        refused == "This password does not open the wallet."
        and sub == t.expect_sub(key, 0, 1)
        and entries == ["Sent", "Sent", "Received"]
        and workers >= 1,
        "locked and reloaded, the wallet opens with its password only, and has its addresses, notes and history",
        f"{refused!r}, {entries}",
    )
    context = page.browser.send("Target.getTargetInfo", {"targetId": page.target})["targetInfo"]["browserContextId"]
    second = page.browser.open(t.server.url + "/", context)
    second.click("Open")
    second.fill("Password", PASSWORD)
    second.click("Open")
    check(
        "open in another tab" in t.problem(second), "a second tab does not open the wallet while the first one has it"
    )
    page.run("Date.now = (real => () => real() + 11 * 60_000)(Date.now.bind(Date))")
    page.wait_text("was locked after 10 minutes without use", 30)
    # a worker that was busy when its tab was reloaded keeps the wallet for up to two seconds
    held = f"ombre-wallet/{page.run(READ_STORE)['wallets'][0]['id']}"
    page.run(f"void navigator.locks.request({json.dumps(held)}, () => new Promise((end) => setTimeout(end, 1_500)))")
    second.click("Open")
    said = second.wait(
        "document.querySelector('.status')?.textContent || (!document.querySelector('fieldset:disabled')"
        " && [...document.querySelectorAll('.problem')].map(e => e.innerText).find(Boolean))",
        "the wallet or a problem",
    )
    check(
        "open in another tab" not in said,
        "after ten minutes without use the wallet locks itself, and the second tab can open it, also while the first one "
        "is still letting go of it",
        said,
    )
    t.ready(second)
    t.settings(second, "The 25 words", "Remove this wallet")
    second.fill("Password", "not the password")
    second.click("Show the 25 words")
    refused = t.problem(second)
    second.fill("Password", PASSWORD)
    second.click("Show the 25 words")
    second.wait_text("Hide them")
    check(
        "not the wallet's password" in refused
        and second.run("[...document.querySelectorAll('.words li')].map(e => e.innerText)") == words,
        "the 25 words are shown again only for the password",
        refused,
    )
    t.picture(second, "settings")
    second.click("History")
    second.click("Settings")
    check(
        second.run("!document.querySelector('.words li')") and "Show the 25 words" in second.text(),
        "and they are hidden again when the person has been to another part of the wallet",
    )
    second.click("Remove wallet")
    unticked = t.problem(second)
    second.tick("I have the 25 words")
    second.click("Remove wallet")
    second.wait_text("was removed from this browser")
    store = second.run(READ_STORE)
    check(
        "Tick the box" in unticked and store["wallets"] == store["files"] == [],
        "a removed wallet leaves nothing in the browser",
        f"{unticked!r}, {len(store['files'])} files left",
    )
    t.pages += [page, second]


def randomness(t: Wallets) -> None:
    """With the browser's random generator replaced by a predictable one, the same numbers must give the same wallet."""
    stub = """(() => { let state = SEED; Crypto.prototype.getRandomValues = function (view) {
      const bytes = new Uint8Array(view.buffer, view.byteOffset, view.byteLength);
      for (let i = 0; i < bytes.length; i++) {
        state = (Math.imul(state, 1103515245) + 12345) >>> 0;
        bytes[i] = state >>> 16;
      }
      return view; }; })()"""
    made = []
    for seed in (1, 1, 2):
        t.browser.worker_script = stub.replace("SEED", str(seed))
        page = t.open()
        made.append(t.create(page))
        if len(made) == 3:
            page.reload()
            check(
                page.dialogs == ["beforeunload"],
                "leaving the page before a new wallet is stored, the browser asks first",
                str(page.dialogs),
            )
        page.close()
    t.browser.worker_script = ""
    check(
        made[0] == made[1] != made[2],
        "a new wallet's keys come from the browser's random generator and from nothing else: the same random numbers "
        "give the same words, others give others",
    )


# ---------------------------------------------------------------- 8, 9: files, and test wallets from their words
def restored_wallets(t: Wallets) -> None:
    a, b = t.record["wallets"][0], t.record["wallets"][1]
    words = t.expect.seed(bytes.fromhex(a["spend_secret"]))
    page = t.open()
    said = {}
    for name, bad in (("24 words", words.rsplit(" ", 1)[0]), ("a wrong word", " ".join(["abbey", *words.split()[1:]]))):
        t.restore(page, bad)
        said[name] = t.problem(page)
        page.click("Back")
    check(
        said["24 words"] == "A wallet has 25 words. These are 24."
        and said["a wrong word"].startswith("These are not the words of a wallet"),
        "too few words and a wrong word are refused",
        str(said),
    )
    t.restore(page, words.upper().replace(" ", "\n"))
    t.ready(page)
    page.click("History")
    page.wait_text("Moved over from the old chain")
    check(
        t.balance(page) == shown(a["total"]) and page.run("document.querySelectorAll('.history li').length") == 1,
        f"test wallet 1, restored from its words: its claim of {a['total'] // COIN:,} OMB in block 1",
        t.balance(page),
    )
    t.picture(page, "claim")

    # 8 its files, in ombre-wallet-rpc
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    rows = t.pay(page, b_address, FROM_A)
    page.click(f"Send {omb(FROM_A)} OMB")
    page.wait_text("is on its way")
    tx_hash = page.run("document.querySelector('.codes code').textContent")
    t.mine(1, page)
    t.settings(page, "Backup file", "Files for ombre-wallet-cli")
    page.click("Export the wallet files")
    page.click("Save My-wallet.keys")
    page.click("Save My-wallet")
    wanted = [page.downloads / "My-wallet.keys", page.downloads / "My-wallet"]
    end = time.monotonic() + 20
    while not all(f.is_file() for f in wanted) and time.monotonic() < end:
        time.sleep(0.2)
    left = a["total"] - FROM_A - units_of(rows["Fee"])
    with tn.Wallet(t.args.ombre_bin, WORK / "native", t.daemon) as native:
        for f in wanted:
            shutil.copy(f, WORK / "native" / "wallets" / f.name)
        native.rpc("open_wallet", {"filename": "My-wallet", "password": PASSWORD})
        height = native.rpc("get_height")["height"]
        balance = native.rpc("get_balance", {"account_index": 0})["balance"]
        address = native.rpc("get_address", {"account_index": 0})["address"]
        proof = native.rpc("get_tx_key", {"txid": tx_hash})["tx_key"]
        native.rpc("close_wallet")
    paid = t.wallet.rpc("check_tx_key", {"txid": tx_hash, "tx_key": proof, "address": b_address})["received"]
    check(
        address == a["address"] and balance == left and height == t.daemon.height() and paid == FROM_A,
        "exported, the wallet opens in ombre-wallet-rpc: its address, height and balance, and the key that proves its "
        "payment",
        f"{balance} != {left}, height {height}, proof of {paid}",
    )

    offered = lambda: "Save My-wallet.keys" in page.text()
    kept = [offered()]
    page.click("History")
    page.click("Settings")
    kept.append(offered())
    if not kept[1]:
        page.click("Export the wallet files")
        page.click("Done")
    kept.append(offered())
    check(
        kept == [True, False, False],
        "the exported files are not kept for later, when they would be old",
        f"offered after the export, later, and after Done: {kept}",
    )
    page.close()

    # 8 ombre-wallet-rpc's files, in the page
    t.wallet.rpc("refresh")
    t.wallet.rpc("store")
    b_balance = t.wallet.rpc("get_balance", {"account_index": 0})["balance"]
    for name in ("b", "b.keys"):
        shutil.copy(WORK / "wallets" / name, WORK / f"copy-{name}")
    other = t.open()
    other.click("Open a backup or wallet files")
    other.click("Open wallet")
    nothing = t.problem(other)
    refusal = "[...document.querySelectorAll('form > fieldset > .problem')].map(e => e.innerText).find(Boolean)"
    (WORK / "no-keys").write_bytes(b"This is not a wallet. " * 50)
    other.choose_file("Keys file", WORK / "no-keys")
    other.fill("Password", PASSWORD)
    other.click("Open wallet")
    no_keys = other.wait(refusal, "a refusal")
    other.fill("Password", "")
    other.choose_file("Keys file", WORK / "copy-b.keys")
    other.choose_file("Wallet file", WORK / "copy-b")
    other.click("Open wallet")  # these files have an empty password
    short = other.wait(refusal, "a refusal")
    t.picture(other, "files")
    other.fill("Longer password", PASSWORD)
    other.fill("Longer password again", PASSWORD)
    other.fill("Password", "wrong")
    other.click("Open wallet")
    other.wait_text("This password does not open the wallet.")
    other.fill("Password", "")
    other.click("Open wallet")
    t.ready(other)
    check(
        nothing.startswith("Choose the keys file")
        and no_keys == "These are not the files of a wallet, or they are damaged.",
        "without a keys file, or with a file that is none, the page says what is wrong",
        f"{nothing!r}, {no_keys!r}",
    )
    check(
        t.balance(other) == shown(b_balance)
        and other.run("document.querySelector('p.address').textContent") == b["address"],
        "ombre-wallet-rpc's wallet files open in the page, with their address and balance",
        f"{t.balance(other)} != {shown(b_balance)}",
    )
    other.click("Lock")
    other.click("Open")
    other.fill("Password", PASSWORD)
    other.click("Open")
    t.ready(other)
    check(
        "too short to protect a wallet in a browser" in short,
        "files with a weak password get a longer one in the browser, which opens the wallet from then on",
        short,
    )

    other.close()

    # 9 a block and a day to start from
    late = t.open()
    t.restore(late, words, ("a block", "Block", "99999"))
    beyond = t.problem(late)
    late.click("Back")
    t.restore(late, words, ("a block", "Block", "60"))
    t.ready(late)
    after = t.balance(late)
    late.click("History")
    late.wait("document.querySelector('.history li')", "an entry")
    entries = late.run("[...document.querySelectorAll('.history .what')].map(e => e.firstChild.textContent)")
    t.settings(late, "The 25 words")
    late.fill("Password", PASSWORD)
    late.click("Show the 25 words")
    late.wait_text("Hide them")
    noted = "block 60" in late.text()
    check(
        beyond.startswith("The chain has") and noted and after == shown(left) and entries == ["Received"],
        "restored from block 60 on, the wallet does not see its claim in block 1, only the change of its payment",
        f"{beyond!r}, {after}, {entries}",
    )
    day = t.open()
    t.restore(day, words, ("a day", "Day", time.strftime("%Y-%m-%d")))
    t.ready(day)
    check(
        t.balance(day) == shown(left),
        "restored from the day on which the chain was used, it starts early enough to see its coins",
        f"{t.balance(day)} != {shown(left)}",
    )
    t.pages += [page, other, late, day]


# ---------------------------------------------------------------- 10: nodes that fail
def failing_nodes(t: Wallets) -> None:
    c = t.record["wallets"][2]
    words = t.expect.seed(bytes.fromhex(c["spend_secret"]))
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    page = t.open()
    t.restore(page, words)
    t.ready(page)
    node = f"127.0.0.1:{t.live.server_port}"
    check(
        f"through {node}" in page.text(),
        "the page passes over a node of another network and one that does not answer, and uses the third",
    )

    # an answer that gets lost after the node took the payment
    t.pay(page, b_address, COIN)
    t.node.asked.clear()
    t.node.lose["/sendrawtransaction"] = 1
    page.click("Send 1 OMB")
    page.wait_text("is on its way", 120)
    sent = t.node.asked.count(("POST", "/sendrawtransaction"))
    page.click("History")
    page.click("Sent")
    check(
        t.daemon.rpc("get_info")["tx_pool_size"] == 1
        and sent == 2
        and t.node.lose == {"/sendrawtransaction": 0}
        and b_address in page.text(),
        "when the node takes a payment and its answer gets lost, the page sends the same transaction again, which is "
        "right with the node, and the payment is made once",
        f"{t.daemon.rpc('get_info')['tx_pool_size']} in the pool, sent {sent} times",
    )
    t.mine(10, page)

    # both answers lost, or the first one lost and the second one a refusal: nobody can tell, until the wallet sees the
    # payment in the pool
    refusal = {"status": "Failed", "double_spend": True, "reason": "double spend"}
    for name, lost, second in (("gets lost too", 2, None), ("is a refusal", 1, refusal)):
        before = units_of(t.balance(page))
        page.click("Send")
        page.click("Start a new payment")
        fee = units_of(t.pay(page, b_address, COIN)["Fee"])
        t.node.lose["/sendrawtransaction"] = lost
        if second:
            t.node.says["/sendrawtransaction"] = second
        page.click("Send 1 OMB")
        page.wait_text("Start a new payment", 120)
        said = page.text()
        page.click("History")
        page.wait("document.querySelector('.history .what')?.innerText.includes('Waits for a block')", "the payment")
        entry = page.run("document.querySelector('.history summary').innerText.trim()").split("\n")
        t.mine(10, page)
        check(
            "The payment may have gone out" in said
            and "it is not certain whether the payment went out" in said
            and "Back to the payment" not in said
            and not t.node.says
            and entry[0] == "Sent"
            and entry[-1] == "−" + shown(COIN)
            and units_of(t.balance(page)) == before - COIN - fee,
            f"when the first answer gets lost and the second one {name}, the page says that it cannot tell, and shows the "
            "payment when the node does",
            f"{said[:600]!r}, {entry}, {before} -> {units_of(t.balance(page))}",
        )

    # a node that asks for a fee out of all proportion
    page.click("Send")
    page.click("Start a new payment")
    t.node.fees = 5_000
    rows = t.pay(page, b_address, COIN)
    check(
        "This fee is far higher than usual." in page.text() and units_of(rows["Fee"]) > COIN,
        "the page warns of a fee that is far higher than usual",
        str(rows),
    )
    page.click("Change it")
    t.node.fees = 1
    t.mine(1, page)

    # a payment to itself
    before = units_of(t.balance(page))
    fee = units_of(t.pay(page, c["address"], 3 * COIN)["Fee"])
    page.click("Send 3 OMB")
    page.wait_text("is on its way")
    t.mine(10, page)
    page.click("History")
    entry = page.run("document.querySelector('.history summary').innerText")
    check(
        entry.startswith("Sent to this wallet")
        and re.split(r"\s+(?=\S+\s\S+$)", entry)[-1].replace("\n", "") == shown(3 * COIN)
        and units_of(t.balance(page)) == before - fee,
        "a payment to the wallet itself is shown as one, without a sign, and costs the fee only",
        f"{entry!r}, {before} -> {units_of(t.balance(page))}, fee {fee}",
    )
    page.click("Send")
    page.click("Start a new payment")

    # a payment whose coins another wallet with the same words spends first
    t.pay(page, b_address, COIN)
    with tn.Wallet(t.args.ombre_bin, WORK / "same-words", t.daemon) as same:
        from_keys(same, "c", c)
        same.rpc("sweep_all", {"address": b_address, "account_index": 0})
    page.click("Send 1 OMB")
    page.wait_text("The payment did not go through", 120)
    check(
        "The node refused the payment, because its coins are spent already." in page.text(),
        "a payment that the node refuses is reported with the reason",
        page.text()[:900],
    )
    t.picture(page, "refused")
    t.mine(1, page)
    page.wait(
        f"document.querySelector('.balance').textContent === {json.dumps(shown(0))}",
        "the balance after the other wallet's payment",
    )

    # the node goes away and comes back
    t.daemon.stop()
    t.look(page)
    page.wait_text("The wallet keeps trying", 90)
    text = page.text()
    check(
        f"{node} does not answer." in text and "is not a node of Ombre's testnet." in text,
        "without a node, the page says what is wrong with each",
        text[:600],
    )
    t.picture(page, "no-node")
    page.click("Lock")
    page.click("Open")
    page.fill("Password", PASSWORD)
    page.click("Open")
    page.click("History", 30)
    page.wait_text("Moved over from the old chain", 30)
    check(True, "without a node, a stored wallet still opens and shows what it knows")
    fresh = t.open()
    fresh.click("Create a new wallet")
    fresh.fill("Password", PASSWORD)
    fresh.fill("Password again", PASSWORD)
    fresh.click("Create wallet")
    check(
        "does not answer" in t.problem(fresh), "without a node, no new wallet is made: its first block would be unknown"
    )
    t.daemon.start()
    tn.wait_rpc(t.daemon.url, "get_info", t.daemon.proc)
    tn.wait_rpc(t.daemon.restricted_url, "get_info", t.daemon.proc)
    t.ready(page, 60)
    check(True, "when the node is back, the page goes on by itself")

    # a wallet restored from too late a block: of the two coins that a payment spends, it knows only the smaller one, and
    # more comes back than that (wallet2 adds a coin of less than 2 OMB to a payment that needs one coin)
    d = t.record["wallets"][3]
    t.wallet.rpc("refresh")
    t.wallet.rpc("transfer", {"destinations": [{"amount": COIN, "address": d["address"]}], "account_index": 0})
    t.mine(10, page)
    with tn.Wallet(t.args.ombre_bin, WORK / "whole", t.daemon) as whole:
        from_keys(whole, "d", d)
        paid = {"destinations": [{"amount": 100 * COIN, "address": b_address}], "account_index": 0}
        fee = whole.rpc("transfer", paid)["fee"]
    t.mine(1, page)
    late = t.open()
    t.restore(late, t.expect.seed(bytes.fromhex(d["spend_secret"])), ("a block", "Block", "60"))
    t.ready(late)
    late.click("History")
    late.wait("document.querySelector('.history li')", "an entry")
    late.click("Sent")
    entries = late.run(
        "[...document.querySelectorAll('.history > li > details > summary')]"
        ".map(e => e.innerText.trim().split('\\n').at(-1))"
    )
    check(
        entries == ["amount not known", "+" + shown(COIN)]
        and "It spent coins from before the block that this wallet was restored from." in late.text()
        and t.balance(late) == shown(d["total"] + COIN - 100 * COIN - fee),
        "a payment of coins that a wallet restored from too late a block cannot know is shown without an amount",
        str(entries),
    )
    t.picture(late, "amount-not-known")
    t.pages += [page, fresh, late]


# ---------------------------------------------------------------- 11: what others, and mishaps, can hand to the page
# in the page: __ask() sends the worker a call besides those of the page, and returns its answer
ASK = """(() => {
  const Real = window.Worker;
  let worker, next = 1_000_000;
  window.Worker = class extends Real { constructor(...given) { super(...given); worker = this; } };
  window.__ask = (call, ...args) => new Promise((resolve) => {
    const id = next++;
    worker.addEventListener("message", ({ data }) => { if (data.id === id) resolve(data); });
    worker.postMessage({ id, call, args });
  });
})()"""

# in the worker, before its own script: counts the wallets that are open in the library's WebAssembly, and changes what it
# says. __lock is written over the lock times of transactions and __time over the times of their blocks; with __fail
# there is an error in place of a list of them. Functions that tell what is unlocked answer with a promise, as they do
# when wallet2 has to ask the node for the time first, and ask __node, if there is one, for /get_info
LIBRARY = r"""(() => {
  Object.assign(self, { __open: 0, __lock: "", __time: "", __fail: false, __node: "" });
  const change = (module) => {
    for (const name of ["create_full_wallet", "open_wallet_full"]) {
      const make = module[name];
      module[name] = (...given) => {
        const done = given.pop();
        return make(...given, (made) => { __open += typeof made !== "string"; return done(made); });
      };
    }
    for (const name of ["get_unlocked_balance_account", "get_accounts", "get_account", "get_subaddresses"]) {
      const tell = module[name];
      module[name] = async (...given) => {
        const question = { method: "POST", uri: `${__node}/get_info`, body: "{}" };
        if (__node) await HttpClient.request(question).catch(() => {});
        return tell(...given);
      };
    }
    const { close, get_txs } = module;
    module.close = (...given) => { __open--; return close(...given); };
    module.get_txs = (wallet, query, done) => get_txs(wallet, query, (text) => {
      if (__lock) text = text.replace(/"unlockTime":\d+/g, `"unlockTime":${__lock}`);
      if (__time) text = text.replace(/"timestamp":\d+/g, `"timestamp":${__time}`);
      return done(__fail ? "broken on purpose" : text);
    });
  };
  let library, changed = false;
  Object.defineProperty(self, "LibraryUtils", { get: () => library, set(value) {
    library = value;
    const load = value.loadWasmModule;
    value.loadWasmModule = async () => {
      const module = await load();
      if (!changed) change(module);
      changed = true;
      return module;
    };
  } });
})()"""


def sooner(timer: str, ms: int) -> str:
    """In the worker: setInterval or setTimeout takes `ms` where worker.ts asks for 30 seconds. The real one is looked
    up when worker.ts calls it: Chromium 153 does not have it yet when a script like this one runs, and 158 does."""
    real = f"WorkerGlobalScope.prototype.{timer}"
    return f"self.{timer} = (work, ms, ...more) => {real}.call(self, work, ms === 30_000 ? {ms} : ms, ...more)"


# a request that gets no answer is given up after 0.3 to 0.6 s, not after 30 to 60 (HANGING in worker.ts)
IMPATIENT = sooner("setInterval", 300)


def others_and_mishaps(t: Wallets) -> None:
    """What others write into the chain, and what goes wrong in the worker"""
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    t.browser.worker_script = LIBRARY
    page = t.open(ASK)
    address = t.keep(page, t.create(page))
    t.wallet.rpc("refresh")
    t.wallet.rpc("transfer", {"destinations": [{"amount": 5 * COIN, "address": address}], "account_index": 0})
    t.mine(1, page)
    page.click("History")
    page.wait_text("Can be spent in 9 blocks.")

    def locked(lock: int, text: str) -> list[str]:
        """What the page says of the payment, in the history and under the balance, if it had this lock time: one block
        later, as soon as this text is there."""
        page.run_in_worker(f"__lock = '{lock}'")
        t.mine(1, page)
        page.wait_text(text)
        return [
            page.run("document.querySelector('.history em').textContent").strip(),
            page.run("document.querySelector('.balance + p').textContent"),
        ]

    # below 500,000,000 a lock time is a block, from there on seconds since 1970. ombred takes a payment with a lock time
    # only as part of a block, so whoever sends one needs a miner's help
    soon = int(time.time()) + 3 * 86_400
    day = time.localtime(soon)
    date = f"{day.tm_mday} {time.strftime('%B %Y', day)}(,| at) {time.strftime('%H:%M', day)}"
    in_3_days = locked(soon, "Can be spent from")
    never = locked(2**64 - 1, "Can be spent in more")
    in_100_blocks = locked(t.daemon.height() + 101, "Can be spent in 100 blocks.")
    passed = locked(soon - 4 * 86_400, "Can be spent in 5 blocks.")
    check(
        re.fullmatch(f"Can be spent from {date} on\\.", in_3_days[0])
        and re.fullmatch(f"It can be spent from {date} on\\.", in_3_days[1])
        and never == ["Can be spent in more than a hundred years.", "It can be spent in more than a hundred years."]
        and in_100_blocks == ["Can be spent in 100 blocks.", "It can be spent within 100 blocks, about 2 hours."]
        and passed == ["Can be spent in 5 blocks.", "It can be spent within 5 blocks, about 5 minutes."],
        "a payment's lock time is shown as what it is, a day or a block, and one that has passed not at all",
        f"{in_3_days}, {never}, {in_100_blocks}, {passed}",
    )
    # a coin that is locked until a time makes wallet2 ask the node for the time
    page.run_in_worker(f"__lock = ''; __node = 'http://127.0.0.1:{t.live.server_port}'")
    t.node.asked.clear()
    page.click("Receive")
    page.fill("What is the new address for?", "the baker")
    page.click("Make another address")
    page.wait("document.querySelector('.codes').innerText.includes('the baker')", "the new address")
    in_call = t.node.asked.count(("POST", "/get_info"))
    t.mine(1, page)
    in_step = t.node.asked.count(("POST", "/get_info")) - in_call
    check(
        in_call == 0 < in_step,
        "when the wallet has to ask the node for the time, it gets the answer while it scans, and nobody who presses a "
        "button waits for that",
        f"asked {in_call} times in a call, {in_step} times in a step of the scan",
    )
    page.click("History")
    page.run_in_worker(f"__node = ''; __time = '{10**17}'")
    t.mine(1, page)
    page.wait_text("Can be spent in 3 blocks.")
    hint = page.run("document.querySelector('.history .hint').textContent").strip()
    check(
        hint == "Can be spent in 3 blocks." and not page.console,
        "a block with a time that no calendar has does not keep the history from being shown",
        f"{hint!r}, {page.console}",
    )

    # a payment goes out, and then something breaks
    page.run_in_worker("__time = ''")
    t.mine(3, page)
    t.pay(page, b_address, COIN)
    page.run_in_worker("__fail = true")
    page.click("Send 1 OMB")
    page.wait("!document.querySelector('section fieldset:disabled')", "an answer")
    page.wait("!document.querySelector('.status').innerText.startsWith('Up to date')", "the trouble")
    said = page.run("document.querySelector('section').innerText")
    page.run_in_worker("__fail = false")
    nothing = page.run("__ask('commit')")
    page.click("History")
    page.wait("document.querySelector('.history .what')?.innerText.includes('Waits for a block')", "the payment", 90)
    check(
        said.startswith("Sent") and t.daemon.rpc("get_info")["tx_pool_size"] == 1,
        "a payment that went out is reported as sent, also when something goes wrong in the wallet right after it",
        said[:300],
    )
    check(
        nothing.get("problem") == "There is no payment to send. Start it again.",
        "without a payment that was prepared, the worker does not say that one was sent",
        str(nothing),
    )
    t.mine(1, page)

    # removed, and locked before the page knows it
    answers = page.run("Promise.all([__ask('remove'), __ask('close')])")
    store = page.run(READ_STORE)
    check(
        not any("problem" in answer for answer in answers) and store["wallets"] == store["files"] == [],
        "a wallet that is locked while it is being removed does not come back",
        f"{answers}, {len(store['wallets'])} stored",
    )
    page.close()

    # a wallet that cannot be restored: nothing of it stays in the worker, and the next try works
    page = t.open()
    words = t.expect.seed(bytes.fromhex(t.record["wallets"][0]["spend_secret"]))
    t.node.lose["/getblocks_by_height.bin"] = 100
    t.restore(page, words, ("a day", "Day", time.strftime("%Y-%m-%d")))
    problem, left = t.problem(page), page.run_in_worker("__open")
    t.node.lose.clear()
    page.click("Restore wallet")
    t.ready(page)
    check(
        problem and left == 0 and page.run_in_worker("__open") == 1,
        "a wallet that cannot be restored, because an answer got lost, is closed again; the next try works",
        f"{problem!r}, {left} left open",
    )
    t.settings(page, "Remove this wallet")
    page.tick("I have the 25 words")
    t.node.holds.add("/getblocks.bin")
    t.look(page)
    time.sleep(0.5)
    page.click("Remove wallet")
    kept = page.run("document.querySelector('.lock').disabled")
    page.wait_text("was removed from this browser", 30)
    t.node.holds.clear()
    check(
        kept and page.run(READ_STORE)["wallets"] == [],
        "while a wallet is being removed it cannot be locked, and a node that owes an answer does not hold it up",
    )
    page.close()

    # a node that owes an answer to a wallet that is up to date
    t.browser.worker_script = IMPATIENT
    page = t.open()
    t.restore(page, words, ("a block", "Block", "60"))
    t.ready(page)
    t.node.holds.add("/getblocks.bin")
    t.look(page)
    page.wait("!document.querySelector('.status').innerText.startsWith('Up to date')", "a look for another node", 30)
    t.node.holds.clear()
    t.ready(page)
    check(True, "a node that leaves a wallet without an answer is given up, and the wallet goes on when it answers")

    # a chain that another one replaces: wallet2 follows for 100 blocks
    t.mine(102, page)  # without payments, which would go back into the pool

    def replace(blocks: int) -> int:
        """Puts other blocks in the place of the last ones, and one more. Returns the chain's height then."""
        tn.other_rpc(t.daemon.url, "pop_blocks", {"nblocks": blocks})
        t.daemon.mine(blocks + 1, t.record["burn_address"])
        t.look(page)
        return t.daemon.height()

    page.wait_text(f"Up to date at block {replace(100):,}", 60)
    replace(101)
    page.wait_text("remove the wallet from this browser and restore it.", 60)
    check(True, "when other blocks replace the last 100, the wallet follows, and beyond that the page says what to do")
    page.close()
    t.browser.worker_script = ""


# ---------------------------------------------------------------- 12: the automatic lock
# in the page: __pass(n) lets n minutes pass while the page looks at its clock once a minute, __sleep(n) without that
CLOCK = """(() => {
  const now = window.Date.now.bind(window.Date);
  const look = () => document.dispatchEvent(new Event("visibilitychange")); // the page looks at its clock then
  let ahead = 0;
  window.Date.now = () => now() + ahead;
  window.__pass = (minutes) => { for (; minutes > 0; minutes--) { ahead += 60_000; look(); } };
  window.__sleep = (minutes) => { ahead += minutes * 60_000; look(); };
})()"""


def left_alone(t: Wallets) -> None:
    """A wallet that nobody touches"""
    page = t.open()
    page.run(CLOCK)
    is_open = lambda: page.run("Boolean(document.querySelector('.balance')) && !document.querySelector('main').inert")
    t.node.holds.add("/getblocks.bin")
    t.restore(page, t.expect.seed(bytes.fromhex(t.record["wallets"][0]["spend_secret"])))
    page.wait_text("Scanning the chain")
    page.run("__pass(120)")
    during = is_open()
    t.node.holds.clear()
    page.wait("document.querySelector('.status').innerText.startsWith('At block')", "the end of the scan")
    page.run("__pass(8)")
    after = is_open()
    page.run("__pass(3)")
    page.wait_text("was locked after 10 minutes without use")
    check(
        during and after,
        "a long scan runs to its end on its own, and the ten minutes until the wallet locks itself begin after it",
        f"open during the scan: {during}, 8 minutes later: {after}",
    )
    page.click("Open")
    page.fill("Password", PASSWORD)
    t.node.holds.add("/getblocks.bin")
    page.click("Open")
    page.wait_text("Scanning the chain")
    page.run("__sleep(480)")
    locking = not is_open()
    page.wait_text("was locked after 10 minutes without use")
    t.node.holds.clear()
    check(
        locking,
        "a computer that slept in the middle of a scan locks the wallet when it wakes, and from that moment on nothing "
        "on the wallet's screen can be used",
    )
    t.pages.append(page)


# ---------------------------------------------------------------- 13: who is asked, and what the headers stop
def defences(t: Wallets) -> None:
    allowed = {t.server.url, *t.origins}
    asked = {
        re.match(r"\w+://[^/]*", r["url"])[0]
        for page in t.pages
        for r in page.requests
        if not r["url"].startswith(("data:", "blob:"))
    }
    workers = sum(r["from"] == "worker" for page in t.pages for r in page.requests)
    check(
        asked <= allowed and workers > 50,
        f"in {sum(len(p.requests) for p in t.pages)} requests the page and its workers asked only the site and its "
        f"{len(t.origins)} nodes",
        f"{asked - allowed}",
    )
    noise = re.compile(  # the node that is not there, and the answers that got lost
        r"net::ERR_(CONNECTION_(REFUSED|RESET|CLOSED|ABORTED)|EMPTY_RESPONSE|FAILED)"
        r"|status of 502 .*/sendrawtransaction$"
    )
    odd = [line for page in t.pages for line in page.console if not noise.search(line)]
    broken = [v for page in t.pages for v in page.violations]
    check(
        not odd and not broken,
        "no error, warning or message in the console, and nothing that the headers had to stop",
        str((odd + broken)[:5]),
    )
    page = t.open()
    page.run("""(() => {
      const s = document.createElement("script");
      try { s.text = "window.__ran = 1"; } catch (e) { window.__refused = e.name; }
      document.body.append(s);
      try { document.body.insertAdjacentHTML("beforeend", "<img src=x onerror='window.__ran = 2'>"); }
      catch (e) { window.__html = e.name; }
      window.__fetch = fetch("https://example.org/").then(() => "went out", (e) => e.name); return 1; })()""")
    got = page.run(
        "window.__fetch.then((f) => [window.__ran ?? null, window.__refused ?? null, window.__html ?? null, f])"
    )
    time.sleep(0.5)
    went = [r for r in page.requests if "example.org" in r["url"] and not r["failed"]]
    check(
        got == [None, "TypeError", "TypeError", "TypeError"]
        and any("connect-src" in v for v in page.violations)
        and not went,
        "the headers hold: no script made of a string runs, no HTML made of a string goes in, and nothing is fetched "
        "from elsewhere",
        f"{got}, {page.violations}",
    )
    page.close()

    # bin/check_site.py, which compares a hosted site with the one that was made
    def compare(folder: Path) -> list[str]:
        ran = subprocess.run([sys.executable, "bin/check_site.py", str(folder)], capture_output=True, text=True)
        return [line.strip() for line in (ran.stdout + ran.stderr).splitlines()]

    folder, (other, dead, _) = t.server.folder, t.origins
    lines = compare(folder)
    right = [line for line in lines if line.startswith("OK")]
    check(
        len(right) == 8
        and lines[-1] == "2 WRONG"
        and any(line.startswith(f"WRONG {other} is a node") and line.endswith("it is on mainnet") for line in lines)
        and any(line.startswith(f"WRONG {dead} answers") for line in lines),
        "bin/check_site.py finds the site and its working node right, and the two others wrong",
        str(lines),
    )
    licences = (folder / "licenses.txt").read_bytes()
    (folder / "licenses.txt").write_bytes(licences + b"!")
    changed = compare(folder)
    (folder / "licenses.txt").write_bytes(licences)
    open_node = ss.make_site(
        t.args.node,
        WORK / "open",
        {"network": "testnet", "site": t.server.url, "nodes": [f"http://{t.daemon.url}"], "explorer": ""},
    )
    unrestricted = compare(WORK / "open") if open_node.returncode == 0 else []
    check(
        any("licenses.txt: not the file that was made" in line for line in changed)
        and any(line.startswith("WRONG") and "close it now" in line for line in unrestricted),
        "and it notices a file that was changed on the way, and an unrestricted RPC port",
        f"{changed} {unrestricted}",
    )

    # control: without the word that WebAssembly needs, the wallet program must not start
    headers = (t.server.folder / "_headers").read_text().replace(" 'wasm-unsafe-eval'", "")
    port = tn.free_port()
    with ss.SiteServer(t.server.folder, port, headers) as strict:
        page = t.browser.open(strict.url + "/", t.browser.context())
        page.click("Create a new wallet")
        page.fill("Password", PASSWORD)
        page.fill("Password again", PASSWORD)
        page.click("Create wallet")
        said = page.wait(
            "[...document.querySelectorAll('.problem, .lead')].map(e => e.innerText).find(x => x && !x.startsWith('Its keys'))",
            "a problem",
            60,
        )
        check(
            "WebAssembly" in said or "wallet" in said,
            "control: with headers that forbid WebAssembly the wallet does not start, and the page says so",
            said,
        )
        page.close()


def page_checks(args, record: dict, expect) -> None:
    browser_name = args.browser or next((b for b in c45.BROWSERS if shutil.which(b)), None)
    if not check(
        browser_name is not None and shutil.which(browser_name) is not None,
        "a Chromium for the page (Debian: apt install chromium)",
        f"none of {c45.BROWSERS}",
    ):
        return
    port = tn.free_port()
    data = tn.copy_chain(Path(args.chain), WORK)
    with (
        tn.Daemon(args.ombre_bin, data, WORK / "logs", cors_origin=f"http://127.0.0.1:{port}") as daemon,
        tn.Wallet(args.ombre_bin, WORK, daemon) as wallet,
    ):
        daemon.mine(max(0, c45.UNLOCK_HEIGHT - daemon.height()), record["burn_address"])
        from_keys(wallet, "b", record["wallets"][1])
        other, _ = serve_node(other_network=True)
        live, node = serve_node(daemon_url=daemon.restricted_url)
        origins = [f"http://127.0.0.1:{p}" for p in (other.server_port, tn.free_port(), live.server_port)]
        made = ss.make_site(
            args.node,
            WORK / "site",
            {"network": "testnet", "site": f"http://127.0.0.1:{port}", "nodes": origins, "explorer": ""},
        )
        if not check(
            made.returncode == 0, "bin/make_site.mjs makes a site for this computer", made.stdout + made.stderr
        ):
            return
        with (
            ss.SiteServer(WORK / "site", port) as server,
            br.Browser(browser_name, WORK / "browser", args.dark) as browser,
        ):
            say(f"{browser.version}")
            t = Wallets(args, record, expect, daemon, wallet, browser, server, node)
            t.live, t.origins, t.pages = live, origins, []
            t.expect_sub = lambda key, account, index: next(
                s[2] for s in expect.wallet("testnet", key, "0" * 16)["subaddresses"] if s[:2] == [account, index]
            )
            parts = [new_wallet, randomness, restored_wallets, failing_nodes, others_and_mishaps, left_alone, defences]
            for part in parts:
                if args.only and part.__name__ not in args.only:
                    continue
                say(part.__doc__.splitlines()[0] if part.__doc__ else part.__name__.replace("_", " "))
                with Section(part.__name__):
                    part(t)
                for page in t.pages:
                    page.close()
                browser.worker_script = ""
        for one in (other, live):
            one.shutdown()
            one.server_close()


def main() -> int:
    p = argparse.ArgumentParser(
        description="Commit 4.6 check: the wallet page, in a real browser against a private testnet."
    )
    p.add_argument("--ombre", required=True, help="Ombre's source folder, with its programs in build/release/bin")
    p.add_argument("--ombre-bin", help="Ombre's programs (default <Ombre source>/build/release/bin)")
    p.add_argument("--chain", default=str(tn.CHAIN), help=f"the test chain (default {tn.CHAIN})")
    p.add_argument("--node", default="node", help="Node.js 20 or newer (default: node on PATH)")
    p.add_argument("--browser", help=f"Chromium or Chrome (default: the first of {', '.join(c45.BROWSERS)} on PATH)")
    p.add_argument("--pictures", help="a folder for pictures of the page's screens")
    p.add_argument("--dark", action="store_true", help="use the page in its dark colours")
    p.add_argument("--only", nargs="+", help="only these parts of the browser checks")
    p.add_argument("--keep", action="store_true", help=f"keep {WORK} after a run that passed")
    args = p.parse_args()
    args.ombre = Path(args.ombre).expanduser().resolve()
    args.ombre_bin = (
        Path(args.ombre_bin).expanduser() if args.ombre_bin else args.ombre / "build" / "release" / "bin"
    ).resolve()
    if not Path("site/src/worker.ts").is_file():
        sys.exit("Run this from the web wallet's source folder.")
    record_file = Path(args.chain) / "chain.json"
    if not record_file.is_file():
        sys.exit(f"The test chain is not built in {args.chain}: run tests/ombre/run-tests.py chain first.")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    built = static_checks(args)
    if built:
        with Section("make_site_checks"):
            make_site_checks(args)
        with Section("page_checks"):
            page_checks(args, json.loads(record_file.read_text()), c45.Expect(args.ombre))
    c45.stop_leftovers(str((WORK / "browser").resolve()))
    c45.wait_for_group()
    failed = [name for ok, name in c45.results if not ok]
    print()
    if failed:
        print(f"{len(failed)} OF {len(c45.results)} CHECKS FAILED; logs in {WORK}")
        return 1
    print(f"ALL {len(c45.results)} CHECKS PASSED")
    if not args.keep:
        shutil.rmtree(WORK, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
