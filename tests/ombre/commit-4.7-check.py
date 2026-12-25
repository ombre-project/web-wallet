#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Commit 4.7 check: what the wallet page can do besides holding, receiving and sending coins, which the 4.6 check
# covers. Standard library only.
#
# It needs what the 4.6 check needs and works as that one does, with its programs (tests/ombre/commit-4.6-check.py): a
# copy of the test chain, ombred, ombre-wallet-rpc, and a headless Chromium that a person's clicks and keys go to. Its
# camera is a film that this check makes. QR codes are read back by a decoder of this check, written from the standard. It
# checks:
#   1  the bundles: the reader of QR codes, one package in it, nothing that could ask the network
#   2  a site for a public address: the headers of each worker file, the camera for the page alone, the manifest and its
#      icons, no service worker, the hosts' files of two networks on one host
#   3  QR codes of all lengths from 1 to 213 characters; payment links of the library as ombre-wallet-rpc writes them
#   4  settings: colours, the automatic lock, the fee, for all tabs; as a file, from a file, wrong files, back to the
#      first ones, and no wallet is touched by any of it
#   5  nodes of one's own: added, changed, switched off, removed, first, next; nodes of another coin, of another network
#      and behind the network; what the headers of the two wallet workers let them ask; block 0 of all three networks
#   6  a node that falls silent in the middle of a scan is left for the next one; one that answers slowly is not; one
#      that is behind the network does not make a wallet up to date
#   7  a coin that is locked until a time close by: the history and the balance say the same
#   8  addresses and links: names, payment IDs and payments that have one, links with amounts beyond 2^53, damaged links;
#      the camera, what can be wrong with it, and what switches it off
#   9  sending: fees, several receivers, and what is refused
#  10  notes, search, and the history as a table, exact to the atomic unit
#  11  accounts, and payments between them
#  12  backup files, full and with the keys only: in other wallets by way of bin/unpack_backup.py, and back in the page;
#      damaged ones, and those of other networks
#  13  password, name, keys, spent coins asked for again, the chain scanned again
#  14  the page on a phone: it can be installed, and fits a screen of 360 pixels
#  15  nobody else is asked, the console stays empty, and the headers had nothing to stop
#
# Run from the web wallet's source folder, after the chain is built (the runner does both):
#   python3.15 tests/ombre/commit-4.7-check.py --ombre <Ombre source folder>
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This check needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, base64, csv, hashlib, importlib.util, io, json, math, re, shutil, struct, subprocess, time, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("commit_4_6_check", HERE / "commit-4.6-check.py")
c46 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c46)
c45, tn, ss, br = c46.c45, c46.tn, c46.ss, c46.br
check, say, Section, COIN = c46.check, c46.say, c46.Section, c46.COIN
omb, shown, units_of = c46.omb, c46.shown, c46.units_of
WORK = Path("build/check-4.7")
PASSWORD = c46.PASSWORD
SECOND = "another password for it"
HUGE = 12_345_678_123_456_789  # 12,345,678.123456789 OMB: more units than a JavaScript number can count
ODD = 'x": 12345678901234567890, "y <b>&amp; \\ Zoë 🌱'  # text that has broken something before, or could


# ---------------------------------------------------------------- 1, 2: bundles and a site
def bundles(args) -> None:
    parts = Path("build/site-parts")
    reader = (parts / "reader.js").read_text()
    newer = [str(p) for p in Path("site/src").iterdir() if p.stat().st_mtime > (parts / "reader.js").stat().st_mtime]
    named = [folder for folder in (str(Path.cwd()), str(args.ombre), str(Path.home())) if folder in reader]
    packages = re.findall(r"^-{100}\n(\S+) (\S+), ", (parts / "packages-reader.txt").read_text(), re.M)
    asking = re.findall(r"\bfetch\(|XMLHttpRequest|WebSocket|importScripts|sendBeacon|\bimport\(", reader)
    wanted = json.loads(Path("package.json").read_text())["devDependencies"].get("qr")
    check(
        packages == [("qr", wanted)] and re.fullmatch(r"\d+\.\d+\.\d+", wanted) and not newer + named + asking,
        f"the reader of QR codes holds one npm package, qr {wanted}, names no folder of this machine, and has nothing to "
        "ask the network with",
        f"{packages} {newer} {named} {asking}",
    )
    workers = [name for name in ("app.js", "worker.js", "reader.js") if "serviceWorker" in (parts / name).read_text()]
    check(not workers, "the page has no service worker, which could keep an old version of it alive", str(workers))


def png(data: bytes) -> tuple[int, int, set[str]]:
    """Width, height and colours of a PNG file that has a colour table with 4 bits a pixel; an error if it is damaged."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    at, chunks = 8, {}
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        if zlib.crc32(kind + body) != struct.unpack(">I", data[at + 8 + length : at + 12 + length])[0]:
            raise ValueError(f"a wrong checksum in {kind}")
        chunks[kind] = chunks.get(kind, b"") + body
        at += 12 + length
    width, height, depth, colour = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    rows = zlib.decompress(chunks[b"IDAT"])
    if (depth, colour) != (4, 3) or len(rows) != height * (1 + width // 2) or any(rows[:: 1 + width // 2]):
        raise ValueError(f"{depth} bits, colour type {colour}, {len(rows)} bytes")
    table = [chunks[b"PLTE"][i : i + 3].hex() for i in range(0, len(chunks[b"PLTE"]), 3)]
    return width, height, {table[half] for byte in set(rows) for half in (byte >> 4, byte & 15)}


def site_files(args) -> None:
    def make(network: str, node: str) -> tuple[Path, Path]:
        settings = {"network": network, "site": "https://wallet.example.org", "nodes": [node], "explorer": ""}
        made = ss.make_site(args.node, WORK / "made" / network, settings)
        if made.returncode:
            raise RuntimeError(made.stdout + made.stderr)
        return WORK / "made" / network, WORK / "made" / f"{network}-hosting"

    site, hosting = make("testnet", "https://node.example.org:8443")
    files = {p.relative_to(site).as_posix(): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    rules = ss.parse_headers(files["_headers"].decode())
    html = files["index.html"].decode()
    of = lambda name: re.search(rf'<meta name="ombre-{name}" content="/([^"]*)">', html)[1]
    policies = {}
    for name in ("worker", "free-worker", "reader"):
        headers = ss.headers_for(rules, f"/{of(name)}")
        policies[name] = dict(part.split(" ", 1) for part in headers["Content-Security-Policy"].split("; "))
    page = ss.headers_for(rules, "/")
    policies["page"] = dict(part.split(" ", 1) for part in page["Content-Security-Policy"].split("; "))
    connect = {name: policy.pop("connect-src") for name, policy in policies.items()}
    check(
        connect
        == {
            "page": "https://node.example.org:8443",
            "worker": "https://node.example.org:8443",
            "free-worker": "https: http://127.0.0.1:* http://localhost:*",
            "reader": "'none'",
        }
        and all(policy == policies["page"] for policy in policies.values())
        and files[of("worker")] == files[of("free-worker")]
        and of("worker") != of("free-worker"),
        "the page and its wallet worker may ask the site's nodes only; the same worker under a second name may ask any "
        "node, but none over plain HTTP that is not on this computer; the reader of QR codes may ask nobody",
        str(connect),
    )
    check(
        page["Permissions-Policy"]
        == "camera=(self), display-capture=(), geolocation=(), microphone=(), payment=(), usb=()",
        "the page may ask for the camera, and for nothing else of the device",
        page["Permissions-Policy"],
    )
    manifest = json.loads(files["manifest.webmanifest"])
    icons = {icon["sizes"]: png(files[icon["src"].lstrip("/")]) for icon in manifest["icons"]}
    colours = {"f6f8f7", *re.findall(r'(?<=fill="#)[0-9a-f]{6}', Path("site/favicon.svg").read_text())}
    check(
        '<link rel="manifest" href="/manifest.webmanifest">' in html
        and (manifest["name"], manifest["display"], manifest["start_url"])
        == ("Ombre wallet (testnet)", "standalone", "/")
        and {(icon["sizes"], icon["purpose"], icon["type"]) for icon in manifest["icons"]}
        == {(size, use, "image/png") for size in ("192x192", "512x512") for use in ("any", "maskable")}
        and icons == {f"{size}x{size}": (size, size, colours) for size in (192, 512)},
        "the manifest and its icons, PNG files of 192 and 512 pixels in the colours of the page's icon",
        f"{manifest} {icons}",
    )
    main_site, main_hosting = make("mainnet", "https://node.example.org")
    names = [{p.name for p in folder.glob("*.conf")} for folder in (hosting, main_hosting)]
    manifest = json.loads((main_site / "manifest.webmanifest").read_text())
    check(
        names
        == [
            {"nginx-node.example.org-8443.conf", "ombred-node.example.org-8443.conf"},
            {"nginx-node.example.org.conf", "ombred-node.example.org.conf"},
        ]
        and manifest["name"] == "Ombre wallet",
        "the settings of two networks on one host have different file names: a port is part of them",
        str(names),
    )


# ---------------------------------------------------------------- 3: QR codes and payment links
# for error correction M (ISO/IEC 18004:2015, tables 9 and E.1): the correction bytes of a block and the data bytes of
# each block; the centres of the alignment patterns
BLOCKS = {
    1: (10, [16]),
    2: (16, [28]),
    3: (26, [44]),
    4: (18, [32] * 2),
    5: (24, [43] * 2),
    6: (16, [27] * 4),
    7: (18, [31] * 4),
    8: (22, [38] * 2 + [39] * 2),
    9: (22, [36] * 3 + [37] * 2),
    10: (26, [43] * 4 + [44]),
}
CENTRES = {1: [], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]} | {
    v: [6, 4 * v + 10] for v in range(2, 7)
}
MASKS = [
    lambda i, j: (i + j) % 2,
    lambda i, j: i % 2,
    lambda i, j: j % 3,
    lambda i, j: (i + j) % 3,
    lambda i, j: (i // 2 + j // 3) % 2,
    lambda i, j: i * j % 2 + i * j % 3,
    lambda i, j: (i * j % 2 + i * j % 3) % 2,
    lambda i, j: ((i + j) % 2 + i * j % 3) % 2,
]


def read_qr(rows: list[str]) -> str:
    """The text of a QR code, given as rows of "1" for dark squares and "0" for light ones. Every part of the code that a
    camera needs has to be right, or there is an error: nothing is corrected."""
    size = len(rows)
    version = (size - 17) // 4
    if size != 17 + 4 * version or {len(row) for row in rows} != {size}:
        raise ValueError(f"{size} rows")
    at = lambda i, j: int(rows[i][j])
    number = lambda squares: int("".join(str(at(i, j)) for i, j in squares), 2)

    def rest(value: int, bits: int, divisor: int) -> int:
        for i in range(bits - 1, divisor.bit_length() - 2, -1):
            if value >> i & 1:
                value ^= divisor << (i - divisor.bit_length() + 1)
        return value

    # the patterns that every code has
    corners = [(3, 3), (3, size - 4), (size - 4, 3)]
    around = lambda i, j, radius: (
        (i + di, j + dj, max(abs(di), abs(dj)))
        for di in range(-radius, radius + 1)
        for dj in range(-radius, radius + 1)
        if 0 <= i + di < size and 0 <= j + dj < size
    )
    aligned = [
        (i, j)
        for i in CENTRES[version]
        for j in CENTRES[version]
        if (i, j) not in ((6, 6), (6, size - 7), (size - 7, 6))
    ]
    fixed = {(i, j): ring not in (2, 4) for corner in corners for i, j, ring in around(*corner, 4)}
    fixed |= {(i, j): ring != 1 for centre in aligned for i, j, ring in around(*centre, 2)}
    fixed |= {place: k % 2 == 0 for k in range(8, size - 8) for place in ((6, k), (k, 6)) if place not in fixed}
    fixed[size - 8, 8] = True
    if wrong := [place for place, dark in fixed.items() if at(*place) != dark]:
        raise ValueError(f"wrong squares in its patterns: {wrong[:5]}")

    # what it says of itself, twice
    kinds = [
        [(8, j) for j in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)],
        [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + j) for j in range(8)],
    ]
    kind = number(kinds[0]) ^ 0b101010000010010
    if number(kinds[0]) != number(kinds[1]) or rest(kind, 15, 0b10100110111) or kind >> 13:
        raise ValueError(f"not a code with error correction M: {kind:015b}")
    versions = []
    if version > 6:
        order = [(i, size - 9 - j) for i in range(5, -1, -1) for j in range(3)]
        versions = [order, [(j, i) for i, j in order]]
        if {number(squares) for squares in versions} != {number(order)} or number(order) >> 12 != version:
            raise ValueError("a wrong version")
        if rest(number(order), 18, 0b1111100100101):
            raise ValueError("a wrong check of the version")
    taken = {*fixed, *(place for squares in kinds + versions for place in squares)}

    # its bytes, in columns of two from the right, up and down in turn
    mask, bits = MASKS[kind >> 10 & 7], []
    for turn, right in enumerate((*range(size - 1, 7, -2), 5, 3, 1)):
        for i in range(size) if turn % 2 else range(size - 1, -1, -1):
            for j in (right, right - 1):
                if (i, j) not in taken:
                    bits.append(at(i, j) ^ (mask(i, j) == 0))
    correction, lengths = BLOCKS[version]
    stream = iter(int("".join(map(str, bits[k : k + 8])), 2) for k in range(0, len(bits) - 7, 8))
    blocks: list[list[int]] = [[] for _ in lengths]
    for k in range(max(lengths)):
        for block, length in zip(blocks, lengths):
            if k < length:
                block.append(next(stream))
    for _ in range(correction):
        for block in blocks:
            block.append(next(stream))
    if next(stream, None) is not None:
        raise ValueError("more bytes than its blocks hold")

    # as a polynomial over GF(256), each block has the roots 2^0, 2^1, ...
    def times(a: int, b: int) -> int:
        product = 0
        while b:
            product ^= a * (b & 1)
            a = a << 1 ^ (a >> 7) * 0x11D
            b >>= 1
        return product

    root = 1
    for _ in range(correction):
        for block in blocks:
            value = 0
            for byte in block:
                value = times(value, root) ^ byte
            if value:
                raise ValueError("a block that does not fit its correction bytes")
        root = times(root, 2)
    text = "".join(f"{byte:08b}" for block, length in zip(blocks, lengths) for byte in block[:length])
    wide = 16 if version > 9 else 8
    count = int(text[4 : 4 + wide], 2)
    if text[:4] != "0100":
        raise ValueError("its text is not in bytes")
    body = text[4 + wide : 4 + wide + 8 * count]
    return bytes(int(body[k : k + 8], 2) for k in range(0, 8 * count, 8)).decode()


def squares_of(args, texts: list[str]) -> list[list[str]]:
    """The QR codes that site/src/qr.ts makes of these texts."""
    script = """
      const ts = require("typescript"), fs = require("fs");
      const options = { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 };
      const code = ts.transpileModule(fs.readFileSync("site/src/qr.ts", "utf8"), { compilerOptions: options }).outputText;
      const made = {};
      new Function("exports", code)(made);
      const codes = JSON.parse(fs.readFileSync(0, "utf8")).map((text) => made.qrSquares(text));
      process.stdout.write(JSON.stringify(codes.map((rows) => rows.map((row) => row.map(Number).join("")))));"""
    ran = subprocess.run([args.node, "-e", script], input=json.dumps(texts), capture_output=True, text=True, check=True)
    return json.loads(ran.stdout)


def qr_codes(args) -> None:
    # every length, and with it every version and every number of filling bytes; the texts differ, and so do the masks
    texts = ["".join(chr(33 + (n * 7 + i * i + i // 3) % 94) for i in range(n)) for n in range(1, 214)]
    texts.append("Zoë 🌱")
    codes = squares_of(args, texts)
    wrong = {}
    for text, rows in zip(texts, codes):
        try:
            if (read := read_qr(rows)) != text:
                wrong[len(text)] = read
        except (ValueError, IndexError) as error:
            wrong[len(text)] = str(error)
    # a control: a square turned over is noticed
    broken = codes[100][:]
    broken[20] = broken[20][:-1] + str(1 - int(broken[20][-1]))
    try:
        read_qr(broken)
        noticed = False
    except ValueError:
        noticed = True
    sizes = {len(rows) for rows in codes}
    check(
        not wrong and noticed and sizes == {17 + 4 * version for version in range(1, 11)},
        f"{len(texts)} QR codes of 1 to 213 characters, in {len(sizes)} sizes, read back without one wrong square",
        f"{dict(list(wrong.items())[:5])}, control {noticed}, sizes {sorted(sizes)}",
    )
    said = ""
    try:
        squares_of(args, ["x" * 214])
    except subprocess.CalledProcessError as error:
        said = error.stderr
    check("too long for a QR code" in said, "a longer text is refused", said[-300:])


def library_links(t) -> None:
    """Payment links of the library"""
    address, note = t.record["wallets"][1]["address"], "Zoë + 1/2 & more = 100%?"
    script = """
      const ombre = require("./dist/index.js"), [address, amount, note] = JSON.parse(process.argv[1]);
      (async () => {
        const wallet = await ombre.createWalletFull({ networkType: "testnet", password: "x", proxyToWorker: false });
        const link = await wallet.getPaymentUri({ address, amount: BigInt(amount), note });
        const read = await wallet.parsePaymentUri(link);
        const [to] = read.getDestinations();
        console.log(JSON.stringify([link, to.getAddress(), String(to.getAmount()), read.getNote()]));
        process.exit(0);
      })().catch((error) => { console.error(error); process.exit(1); });"""
    order = [address, str(HUGE), note]
    ran = subprocess.run([t.args.node, "-e", script, json.dumps(order)], capture_output=True, text=True, timeout=120)
    link, *read = json.loads(ran.stdout.splitlines()[-1]) if ran.returncode == 0 else [ran.stderr[-500:]]
    asked = {"address": address, "amount": HUGE, "tx_description": note}
    uri = t.wallet.rpc("make_uri", asked)["uri"]
    back = t.wallet.rpc("parse_uri", {"uri": link})["uri"] if link.startswith("ombre:") else {}
    check(
        link == uri
        and link.startswith(f"ombre:{address}?tx_amount=12345678.123456789&")
        and read == order
        and (back["address"], back["amount"], back["tx_description"]) == (address, HUGE, note),
        "the library writes the payment links that ombre-wallet-rpc writes, and each reads the other's",
        f"{link} != {uri}, {read}, {back}",
    )


# ---------------------------------------------------------------- the page, and the nodes that it meets
class OtherCoin(c46.Node):
    """A node of another coin, which calls its networks as Ombre does; `info` is what it answers to get_info."""

    info: dict = {}
    genesis = "48ca7cd3c8de5b6a4d53d2861fbdaedca141553559f9be9520068053cda8430b"  # of Monero's testnet

    def forward(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.asked.append((self.command, self.path))
        result = self.genesis if b"on_get_block_hash" in body else self.info
        allowed = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}
        return self.reply(200, allowed | {"Content-Type": "application/json"}, json.dumps({"result": result}).encode())

    do_GET = do_POST = do_OPTIONS = forward


class Dripping(c46.Node):
    """A node whose blocks arrive in small pieces, all of them together in `seconds`."""

    seconds = 0.0

    def reply(self, status: int, headers: dict, data: bytes) -> None:
        if not self.path.endswith("getblocks.bin") or not self.seconds:
            return super().reply(status, headers, data)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        pieces = max(1, int(self.seconds / 0.2))
        size = math.ceil(len(data) / pieces)
        for start in range(0, len(data), size):
            time.sleep(0.2)
            self.wfile.write(data[start : start + size])
            self.wfile.flush()


class Behind(c46.Node):
    """A node that knows of blocks in the network that it does not have yet, as long as `behind` is true."""

    behind = True

    def reply(self, status: int, headers: dict, data: bytes) -> None:
        if self.behind:
            data = data.replace(b'"synchronized": true', b'"synchronized": false')
            data = data.replace(b'"target_height": 0', b'"target_height": 5000')  # get_info
            data = data.replace(b'"current_height":', b'"target_height": 5000, "current_height":')  # get_version
        super().reply(status, headers, data)


def serve(kind: type, **what):
    """A server on a free port of this computer with nodes of this kind: its address, its class and itself."""
    one = type("OneNode", (kind,), {"lose": {}, "says": {}, "holds": set(), "asked": [], **what})
    server = c46.QuietServer(("127.0.0.1", 0), one)
    c46.threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}", one, server


# in a worker: it looks every second for requests that get no answer, not every 30 (HANGING in worker.ts)
IMPATIENT = c46.sooner("setInterval", 1_000)

# in a worker: a step of the scan ends after 0.3 seconds, not after 30 (SLICE in worker.ts)
SHORT_STEPS = c46.sooner("setTimeout", 300)

# in the page: keeps the camera's pictures that it asked for, and what it wrote into the clipboard
WATCH = """(() => {
  window.__streams = [];
  const media = navigator.mediaDevices, ask = media.getUserMedia.bind(media);
  media.getUserMedia = async (wanted) => { const got = await ask(wanted); window.__streams.push(got); return got; };
  navigator.clipboard.writeText = async (text) => { window.__copied = text; };
})()"""


# in the page: the camera's pictures go nowhere, so that the page looks for a code until something ends that
BLIND = """(() => { window.createImageBitmap = () => new Promise(() => {});
  if ("BarcodeDetector" in window) BarcodeDetector.prototype.detect = () => new Promise(() => {}); })()"""

# in the page: ends the wallet's worker as soon as it has answered the call that __cut names, as if the page were closed
# at that moment
CUT = """(() => {
  const Real = window.Worker;
  window.Worker = class extends Real {
    constructor(...given) {
      super(...given);
      this.addEventListener("message", ({ data }) => { if (this.last && data.id === this.last) this.terminate(); });
    }
    postMessage(message, ...more) {
      if (window.__cut && message.call === window.__cut) this.last = message.id;
      super.postMessage(message, ...more);
    }
  };
})()"""


class Pages(c46.Wallets):
    """The 4.6 check's helper, with a few more things that people do in the page."""

    paid: dict[int, int] = {}  # what the test wallets have paid out so far, by number, with fees

    def total(self, number: int) -> int:
        """What a test wallet holds: its claim in block 1 without what it paid out in this check."""
        return self.record["wallets"][number]["total"] - self.paid.get(number, 0)

    def words(self, number: int) -> str:
        """The 25 words of a test wallet."""
        return self.expect.seed(bytes.fromhex(self.record["wallets"][number]["spend_secret"]))

    def restored(self, number: int, before: str = WATCH):
        """A page with a test wallet in it, at the chain's end."""
        page = self.open(before)
        self.restore(page, self.words(number))
        self.ready(page)
        return page

    def reopen(self, page, password: str = PASSWORD) -> None:
        """Locks the wallet and opens it again."""
        page.click("Lock")
        page.wait_text("Open your wallet")
        self.unlock(page, password)

    def unlock(self, page, password: str = PASSWORD) -> None:
        page.click("Open")
        page.fill("Password", password)
        page.click("Open")
        page.wait("document.querySelector('.balance')", "the open wallet")

    def choose(self, page, label: str, value: str) -> None:
        """Chooses from a list, by the text of the choice."""
        done = page.run(f"""((list) => {{
          const one = [...list.options].find((option) => option.text.startsWith({json.dumps(value)}));
          if (!one) return [...list.options].map((option) => option.text).join(" | ");
          list.value = one.value;
          list.dispatchEvent(new Event("change"));
          return "";
        }})(__find("field", {json.dumps(label)}))""")
        if done:
            raise br.BrowserError(f"{label!r} has no choice {value!r}: {done}")

    def value(self, page, label: str):
        return page.run(f"__find('field', {json.dumps(label)}).value")

    def download(self, page, pattern: str, seconds: float = 20) -> Path:
        """The file that the page saved last, once it is whole; it is moved out of the way of the next one."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if found := [p for p in page.downloads.glob(pattern) if p.suffix != ".crdownload" and p.stat().st_size]:
                self.saved += 1
                folder = WORK / "saved" / str(self.saved)
                folder.mkdir(parents=True)
                return Path(shutil.move(found[0], folder / found[0].name))
            time.sleep(0.1)
        raise br.BrowserError(f"no file {pattern} was saved: {[p.name for p in page.downloads.iterdir()]}")

    saved = 0

    def qr(self, page, where: str = "svg.qr") -> str:
        """The text of the QR code that the page shows."""
        box, shape = page.run(
            f"(e => [e.getAttribute('viewBox'), e.querySelector('path').getAttribute('d')])(document.querySelector({json.dumps(where)}))"
        )
        size = int(box.split()[2]) - 8
        dark = {(int(y) - 4, int(x) - 4) for x, y in re.findall(r"M(\d+) (\d+)h1v1h-1z", shape)}
        return read_qr(["".join(str(int((i, j) in dark)) for j in range(size)) for i in range(size)])

    def review(self, page) -> list[tuple[str, str]]:
        """Goes on to the page's question whether a payment is right, and returns the lines there."""
        page.click("Check the payment")
        page.wait_text("Together", 120)
        return self.lines(page)

    def lines(self, page) -> list[tuple[str, str]]:
        """The names and values of the page's lists."""
        return [
            (name, value.strip())
            for name, value in page.run(
                "[...document.querySelectorAll('section dl > div')].filter(e => e.checkVisibility())"
                ".map(e => [e.querySelector('dt').textContent, [...e.querySelectorAll('dd > :not(button, .hint)')]"
                ".map(x => x.textContent).join(' ') || e.querySelector('dd').textContent])"
            )
        ]

    def send(self, page, units: int) -> str:
        """Sends the payment that the page asks about, and returns its transaction."""
        page.click(f"Send {omb(units)} OMB")
        page.wait_text("is on its way", 120)
        return page.run("document.querySelector('.codes code').textContent")

    def entries(self, page) -> list[tuple[str, str, str]]:
        """What the history shows: of every payment its kind, its note and its amount."""
        return [
            tuple(one)
            for one in page.run(
                "[...document.querySelectorAll('.history > li > details > summary')].map(e => ["
                "[...e.querySelector('.what').childNodes].filter(x => x.nodeType === 3).map(x => x.data).join(''),"
                "e.querySelector('.written')?.textContent ?? '', e.lastElementChild.textContent])"
            )
        ]

    def nodes(self, page) -> dict[str, str]:
        """The nodes of the settings, by host, with what the page says of each and what can be done with it."""
        return dict(
            page.run(
                "[...document.querySelectorAll('.nodes > li')].map(e => [e.querySelector('strong').firstChild.data,"
                " [e.querySelector('em') ? 'in use.' : '', e.querySelector('.hint').textContent,"
                " ...[...e.querySelectorAll('button')].map(b => `[${b.textContent}]`)].filter(Boolean).join(' ')])"
            )
        )

    def settled(self, page, seconds: float = 40) -> dict[str, str]:
        """The nodes, once all of them have answered or not."""
        page.wait(
            "document.querySelector('.nodes li') && !document.querySelector('.nodes').innerText.includes('Asking it…')",
            "what the nodes answered",
            seconds,
        )
        return self.nodes(page)

    def press(self, page, node: str, name: str) -> None:
        """Presses a button of a node."""
        page.run(f"""[...document.querySelectorAll(".nodes > li")]
          .find((e) => e.querySelector("strong").firstChild.data === {json.dumps(node.split("//")[1])})
          .querySelectorAll("button").forEach((b) => {{ if (b.textContent === {json.dumps(name)}) b.click(); }})""")


# ---------------------------------------------------------------- 4: settings of the page
def settings(t: Pages) -> None:
    page = t.restored(3)
    store = lambda one: one.run(c46.READ_STORE)
    page.click("Lock")
    page.wait_text("Open your wallet")
    before = store(page)
    plain = page.run("getComputedStyle(document.body).backgroundColor")
    context = page.browser.send("Target.getTargetInfo", {"targetId": page.target})["targetInfo"]["browserContextId"]
    second = page.browser.open(t.server.url + "/", context)

    page.click("Settings")
    page.click("Preferences")
    t.choose(page, "Colours", "Dark")
    t.choose(page, "Lock the wallet", "5 minutes")
    t.choose(page, "Fee of a new payment", "Fast")
    colour = "getComputedStyle(document.body).backgroundColor"
    dark = page.run(colour)
    also = second.wait(f"document.documentElement.dataset.theme && {colour}", "the other tab's colours")
    second.close()
    page.reload()
    page.wait_text("Open your wallet")
    again = page.run(colour)
    page.click("Settings")
    page.click("Preferences")
    kept = [t.value(page, label) for label in ("Colours", "Lock the wallet", "Fee of a new payment")]
    check(
        dark == also == again != plain and kept == ["dark", "5", "fast"],
        "colours, the automatic lock and the fee are chosen without a wallet open; they hold at once, in other tabs, and "
        "after a reload",
        f"{plain} -> {dark}, {also}, {again}; {kept}",
    )

    # as a file
    page.click("Nodes")
    mine = f"https://localhost:{tn.free_port()}"  # where nobody answers
    t.others.append(mine)
    page.fill("Address of another node", mine)
    page.click("Add this node")
    page.wait_text("Added by you. It does not answer.")
    page.click("Save the settings")
    file = t.download(second, "ombre-settings.json")  # tabs of one profile save into the folder of the last one
    saved = json.loads(file.read_text())
    chosen = {
        **{"theme": "dark", "lockAfter": 5, "speed": "fast"},
        **{"nodes": [{"url": mine, "on": True}], "first": mine},
    }
    check(
        saved.pop("exported")[:10] == time.strftime("%Y-%m-%d", time.gmtime())
        and saved == {"format": 1, "app": "ombre-web-wallet-settings", "settings": chosen},
        "saved as a file, the settings are what was chosen, and nothing else: no wallet, name or key",
        str(saved),
    )
    page.click("Reset the settings")
    promise = "Your wallets, keys and coins are not touched." in page.text()
    page.click("Reset them")
    page.wait_text("The settings are as they were at first.")
    now = store(page)
    first = {"theme": "system", "lockAfter": 10, "speed": "default", "nodes": [], "first": ""}
    check(
        promise
        and page.run(colour) == plain
        and json.loads(now["settings"]["ombre-preferences"]) == first
        and mine.removeprefix("https://") not in str(t.nodes(page))
        and (now["wallets"], now["files"]) == (before["wallets"], before["files"]),
        "reset, all of them are as at first, and the stored wallet is the same to the last byte",
        str(now["settings"]),
    )

    # files that are wrong, and the right one
    wrong = {
        "This is not a file with the settings of this page.": ["not JSON", json.dumps(saved | {"app": "other"})],
        "A newer version of this page has made this file.": [json.dumps(saved | {"format": 2})],
        "These settings cannot be used: the colours must be system, light or dark.": [{"theme": "blue"}],
        "These settings cannot be used: the wallet locks after 5, 10, 30, 120 minutes.": [{"lockAfter": 1e9}],
        "These settings cannot be used: the fee must be default, low, normal, fast.": [{"speed": "none"}],
        "These settings cannot be used: the nodes must be a list.": [{"nodes": "all"}, {"nodes": [{}] * 51}],
        "These settings cannot be used: a node must have an address and be on or off.": [{"nodes": [mine]}],
        "Browsers let this page ask only nodes with https://, or http://127.0.0.1 for one on this computer.": [
            {"nodes": [{"url": "http://node.example.net", "on": True}]}
        ],
        "Enter the node's address only, without a path, a name or a password.": [
            {"nodes": [{"url": "https://a:b@node.example.net", "on": True}]},
            {"nodes": [{"url": "https://node.example.net/json_rpc", "on": True}]},
        ],
    }
    bad = WORK / "settings.json"
    said, count = {}, 0
    for sentence, contents in wrong.items():
        for content in contents:
            count += 1
            whole = content if isinstance(content, str) else json.dumps(saved | {"settings": chosen | content})
            bad.write_text(whole)
            page.choose_file("Open a settings file", bad)
            got = t.problem(page)
            page.run("document.querySelectorAll('.problem').forEach((e) => { e.textContent = ''; })")
            if got != sentence:
                said[whole[:80]] = got
    unchanged = json.loads(store(page)["settings"]["ombre-preferences"]) == first
    # the page's own nodes stay what they are, whatever a file says of them
    tricky = chosen | {"nodes": [{"url": t.origins[0], "on": False}, *chosen["nodes"], *chosen["nodes"]]}
    bad.write_text(json.dumps(saved | {"settings": tricky | {"more": 1}}))
    page.choose_file("Open a settings file", bad)
    page.wait_text("The settings of the file are in use now.")
    kept = json.loads(store(page)["settings"]["ombre-preferences"])
    check(
        not said and unchanged and kept == chosen and page.run(colour) == dark,
        f"{count} files that are wrong are refused, each with its reason, and change nothing; the right one brings the "
        "settings back, and cannot touch the page's own nodes",
        f"{said}, {unchanged}, {kept}",
    )
    page.click("Reset the settings")
    page.click("Reset them")
    t.choose(page, "Lock the wallet", "5 minutes")

    # the chosen time to the lock is in use
    page.click("Back")
    t.unlock(page)
    t.ready(page)
    page.run(c46.CLOCK)
    page.run("__pass(4)")
    still = page.run("Boolean(document.querySelector('.balance'))")
    page.run("__pass(2)")
    page.wait_text("was locked after 5 minutes without use", 20)
    check(still, "the wallet locks itself after the time that was chosen")
    t.pages += [page, second]


# ---------------------------------------------------------------- 5: nodes of one's own
def own_nodes(t: Pages) -> None:
    """Nodes that people add"""
    mine, my_node, my_server = serve(c46.Node, daemon_url=t.daemon.restricted_url)
    coin, _, coin_server = serve(OtherCoin, info={"nettype": "testnet", "height": 5, "synchronized": True})
    wrong, _, wrong_server = serve(OtherCoin, info={"nettype": "mainnet", "height": 5, "synchronized": True})
    late_info = {"nettype": "testnet", "height": 3, "target_height": 4, "synchronized": False}
    late, late_node, late_server = serve(OtherCoin, info=late_info, genesis=t.genesis)
    t.others += [mine, coin, wrong, late]
    host = lambda url: url.split("//")[1]
    programs = lambda page: page.run(
        "performance.getEntriesByType('resource').map(r => /assets\\/(free-worker|worker|reader)\\./.exec(r.name)?.[1])"
        ".filter(Boolean)"
    )

    # in an open wallet: its program may ask the page's nodes only, so a new one waits for the next one
    page = t.restored(2)
    before = programs(page)
    page.click("Settings")
    page.click("Nodes")
    built_in = t.settled(page)
    said = {}
    for typed in ("", "ftp://node.example.net", "http://node.example.net", "https://node.example.net/x", t.origins[0]):
        page.fill("Address of another node", typed)
        page.click("Add this node")
        said[typed] = t.problem(page)
    check(
        before == ["worker"]
        and built_in
        == {
            host(t.origins[0]): f"in use. Belongs to this page. It is at block {t.daemon.height():,}.",
            host(t.origins[1]): "Belongs to this page. It does not answer. [Use it first]",
        }
        and [text.split(" ")[0] for text in said.values()] == ["This", "Browsers", "Browsers", "Enter", "This"]
        and said[t.origins[0]] == "This node is in the list already.",
        "the page's own nodes can be neither changed, switched off nor removed; five addresses that cannot be used are "
        "refused",
        f"{before} {built_in} {said}",
    )
    page.fill("Address of another node", mine)
    page.click("Add this node")
    page.wait_text("Lock it and open it again, and it can use yours.")
    waiting = t.settled(page)[host(mine)]
    asked = len(my_node.asked)
    page.click("Lock and open again")
    page.fill("Password", PASSWORD)
    page.click("Open")
    t.ready(page)
    page.click("Settings")
    page.click("Nodes")
    now = t.settled(page)
    check(
        waiting == "Added by you. Waits until the wallet is opened again. [Switch off] [Change] [Remove]"
        and asked == 0 < len(my_node.asked)
        and f"through {host(mine)}." in page.text()
        and now[host(mine)]
        == f"in use. Added by you. It is at block {t.daemon.height():,}. [Switch off] [Change] [Remove]"
        and programs(page)[-1] == "free-worker",
        "a node that is added to an open wallet waits; locked and opened again, the wallet runs the program that may ask "
        "it, and uses it first",
        f"{waiting!r}, asked {asked}, {now}, {programs(page)}",
    )

    # what the two programs and the page can reach
    probe = lambda url: f"fetch('{url}/probe', {{ mode: 'no-cors' }}).then(() => 'went', (e) => e.name)"
    trial = t.open()
    trial.click("Create a new wallet")
    reach = {"strict": [trial.run_in_worker(probe(url)) for url in (t.origins[0], mine)]}
    reach["page"] = [page.run(probe(url)) for url in (t.origins[0], mine)]
    reach["free"] = [page.run_in_worker(probe(url)) for url in (mine, "http://node.example.net")]
    stopped = [v for v in page.violations + trial.violations if "connect-src" in v]
    check(
        reach == {"strict": ["went", "TypeError"], "page": ["went", "TypeError"], "free": ["went", "TypeError"]}
        and len(stopped) == 3,
        "a node of one's own can be asked by the second program alone, not by the first one or the page itself; and no "
        "program asks a node over plain HTTP that is not on this computer",
        f"{reach} {stopped}",
    )
    trial.close()

    # nodes that cannot be used, or not yet; each is tried first, as people do
    for url in (coin, wrong, late):
        page.fill("Address of another node", url)
        page.click("Add this node")
        page.wait(f"document.querySelector('.nodes').innerText.includes({json.dumps(host(url))})", "the new node")
    listed = t.settled(page)
    page.click("Refresh now")
    listed = t.settled(page)
    t.look(page)
    t.ready(page)
    state = page.run("document.querySelector('.status').textContent")
    said = {url: listed[host(url)].split(". [")[0] for url in (coin, wrong, late)}
    check(
        said
        == {
            coin: "Added by you. It is not a node of Ombre's testnet",
            wrong: "Added by you. It is not a node of Ombre's testnet",
            late: "Added by you. It is still catching up with the network",
        }
        and f"through {host(mine)}." in state,
        "a node of another coin that calls itself testnet, one of another network and one that is behind are found out, "
        "and the wallet uses the one that is right",
        f"{said} {state!r}",
    )
    for url in (coin, wrong, late):
        t.press(page, url, "Remove")
        page.wait(f"!document.querySelector('.nodes').innerText.includes({json.dumps(host(url))})", "one node less")
    t.settled(page)

    # first, next, changed, switched off
    used = []
    t.press(page, t.origins[0], "Use it first")
    page.wait_text(f"through {host(t.origins[0])}.")
    used.append(list(t.settled(page)))
    page.click("Try the next node")
    page.wait_text(f"through {host(mine)}.")
    other_name = mine.replace("127.0.0.1", "localhost")
    t.press(page, mine, "Change")
    page.fill("Address of the node", other_name)
    page.click("Save the address")
    page.wait_text(f"localhost:{my_server.server_port}")
    t.press(page, other_name, "Use it first")
    page.wait_text(f"through localhost:{my_server.server_port}.")
    t.press(page, other_name, "Switch off")
    page.wait_text(f"through {host(t.origins[0])}.")
    off = t.settled(page)[host(other_name)]
    t.others.append(other_name)
    t.press(page, other_name, "Change")
    page.fill("Address of the node", " Node.Example.net:8443/ ")  # it stays switched off: nobody asks it
    page.click("Save the address")
    page.wait_text("node.example.net:8443")
    kept = json.loads(page.run("localStorage['ombre-preferences']"))["nodes"]
    t.press(page, "https://node.example.net:8443", "Change")
    page.fill("Address of the node", other_name)
    page.click("Save the address")
    page.wait_text(host(other_name))
    check(
        used == [[host(t.origins[0]), host(mine), host(t.origins[1])]]
        and off == "Added by you. Switched off. [Switch on] [Change] [Remove]"
        and kept == [{"url": "https://node.example.net:8443", "on": False}],
        "nodes can be put first, passed over, changed and switched off, and the wallet follows at once; an address "
        "without a beginning gets https://",
        f"{used} {off!r} {kept}",
    )

    # with a node of one's own from the start, and then with none any more
    page.click("Lock")
    page.wait_text("Open your wallet")
    page.click("Settings")
    page.click("Nodes")
    t.settled(page)
    t.press(page, other_name, "Remove")
    t.settled(page)
    page.click("Back")
    page.wait_text("Open your wallet")
    strict = programs(page)[-1]
    fresh = t.open()
    fresh.click("Settings")
    fresh.click("Nodes")
    fresh.fill("Address of another node", mine)
    fresh.click("Add this node")
    t.settled(fresh)
    fresh.click("Back")
    fresh.wait_text("Create a new wallet")
    address = t.keep(fresh, t.create(fresh))
    check(
        strict == "worker"
        and programs(fresh)[-1] == "free-worker"
        and f"through {host(mine)}." in fresh.text()
        and address.startswith("F"),
        "a node that was added before a wallet is opened is used from the first moment; without one, the program that "
        "may ask the page's nodes only runs again",
        f"{strict} {programs(fresh)}",
    )

    # block 0 as the page knows it is that of Ombre's three networks
    text = Path("site/src/worker.ts").read_text()
    known = dict(re.findall(r'^  (\w+): "([0-9a-f]{64})",$', text, re.M))
    real = {}
    for network, flag in (("mainnet", []), ("testnet", ["--testnet"]), ("stagenet", ["--stagenet"])):
        port = tn.free_port()
        ports = ["--rpc-bind-port", str(port), "--p2p-bind-ip", "127.0.0.1", "--p2p-bind-port", str(tn.free_port())]
        folder = WORK / "networks" / network
        quiet = ["--offline", "--non-interactive", "--no-zmq", "--igd", "disabled", "--data-dir", str(folder.resolve())]
        daemon = tn.Program("ombred", [str(t.args.ombre_bin / "ombred"), *flag, *ports, *quiet], folder / "log")
        daemon.start()
        try:
            tn.wait_rpc(f"127.0.0.1:{port}", "get_info", daemon.proc)
            real[network] = tn.json_rpc(f"127.0.0.1:{port}", "on_get_block_hash", [0])
        finally:
            daemon.stop()
    check(
        known == real, "the page knows block 0 of mainnet, testnet and stagenet as ombred has them", f"{known} {real}"
    )
    # and so does the site's checker, which asks a node for it
    settings = {"network": "testnet", "site": t.server.url, "nodes": [coin, mine], "explorer": ""}
    ss.make_site(t.args.node, WORK / "two-nodes", settings)
    ran = subprocess.run([sys.executable, "bin/check_site.py", str(WORK / "two-nodes")], capture_output=True, text=True)
    judged = [line for line in ran.stdout.splitlines() if " is a node of " in line]
    check(
        len(judged) == 2
        and judged[0].startswith("WRONG")
        and judged[0].endswith("its block 0 is that of another coin")
        and judged[1].startswith("OK"),
        "bin/check_site.py tells a node of another coin from Ombre's",
        ran.stdout[-900:],
    )
    t.pages += [page, fresh]
    for server in (my_server, coin_server, wrong_server, late_server):
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------- 6: nodes that fall silent
def silent_nodes(t: Pages) -> None:
    """Nodes that stop answering, answer slowly, lose an answer, or are behind the network"""
    slow, slow_node, slow_server = serve(Dripping, daemon_url=t.daemon.restricted_url)
    t.others.append(slow)
    host = lambda url: url.split("//")[1]
    t.browser.worker_script = IMPATIENT
    page = t.open()
    page.click("Settings")
    page.click("Nodes")
    page.fill("Address of another node", slow)
    page.click("Add this node")
    t.settled(page)
    page.click("Back")
    page.wait_text("Create a new wallet")

    # the first node takes the question for blocks and never answers
    slow_node.holds.add("/getblocks.bin")
    t.restore(page, t.words(0))
    page.wait_text("Scanning the chain")
    started = time.monotonic()
    page.wait_text(f"through {host(t.origins[0])}.", 30)
    took = time.monotonic() - started
    check(
        slow_node.asked.count(("POST", "/getblocks.bin")) == 1 and t.balance(page) == shown(t.total(0)),
        "a node that falls silent in the middle of a scan is left after a while, and the next one finishes it",
        f"{took:.1f} s, {slow_node.asked[-3:]}",
    )
    slow_node.holds.clear()

    # it answers now, but takes much longer for one answer than a silent node would be given
    slow_node.seconds = 6.0
    slow_node.asked.clear()
    page.click("Settings")
    page.click("Missing coins")
    page.click("Nodes")
    t.settled(page)
    t.press(page, slow, "Use it first")
    page.wait_text(f"through {host(slow)}.", 30)
    t.node.asked.clear()
    page.fill("From block", "0")
    page.click("Scan the chain again")
    started = time.monotonic()
    page.wait_text("Scanning the chain", 30)
    page.wait_text("Up to date at block", 60)
    took = time.monotonic() - started
    check(
        f"through {host(slow)}." in page.text()
        and took > 5
        and ("POST", "/getblocks.bin") not in t.node.asked
        and t.balance(page) == shown(t.total(0)),
        "a node whose answers come in slowly is not taken for a silent one",
        f"{took:.1f} s, other node: {t.node.asked[:5]}, {page.text()[:300]!r}",
    )

    # it hands out blocks, but keeps silent when a payment needs something of it
    slow_node.seconds = 0.0
    slow_node.holds.add("/get_outs.bin")
    page.click("Send")
    page.fill("To", t.record["wallets"][1]["address"])
    page.fill("Amount in OMB", "1")
    page.click("Check the payment")
    said = t.problem(page)
    page.wait_text(f"through {host(t.origins[0])}.", 10)  # at once: the wallet looks at the chain every 20 seconds
    lines = dict(t.review(page))
    check(
        said == "The node does not answer as it should." and lines["Amount"] == shown(COIN),
        "when a node leaves a payment without what it needs, the page says so, and takes another node at once",
        f"{said!r} {lines}",
    )
    slow_node.holds.clear()
    page.close()

    # it loses the answer to a question that the wallet has asked at the end of a step: wallet2 keeps quiet about that
    t.browser.worker_script = SHORT_STEPS
    page = t.open()
    page.click("Settings")
    page.click("Nodes")
    page.fill("Address of another node", slow)
    page.click("Add this node")
    t.settled(page)
    page.click("Back")
    page.wait_text("Create a new wallet")
    page.run(
        "(window.__said = [], new MutationObserver(() => __said.push(document.querySelector('.status')?.textContent))"
        ".observe(document.body, { childList: true, subtree: true, characterData: true }))"
    )
    slow_node.holds.add("/getblocks.bin")
    slow_node.lose["/getblocks.bin"] = 1
    t.restore(page, t.words(0))
    page.wait_text("Scanning the chain")
    time.sleep(1)
    slow_node.holds.clear()
    page.wait_text(f"through {host(t.origins[0])}.", 10)
    said = page.run("[...new Set(__said)].filter(Boolean)")
    check(
        not any("catching up" in one for one in said),
        "a node that loses an answer is left at once, and nobody is told that it is catching up",
        str(said),
    )
    slow_node.lose.clear()
    page.close()
    t.browser.worker_script = ""

    # a node falls behind the network. A wallet that has all of its blocks is not up to date then
    late, late_node, late_server = serve(Behind, daemon_url=t.daemon.restricted_url, behind=False)
    t.others.append(late)
    t.node.other_network = True  # so that there is no better one
    page = t.open()
    page.click("Settings")
    page.click("Nodes")
    page.fill("Address of another node", late)
    page.click("Add this node")
    t.settled(page)
    page.click("Back")
    page.wait_text("Create a new wallet")
    t.restore(page, t.words(0))
    t.ready(page)
    height = t.daemon.height()
    late_node.behind = True
    t.reopen(page)
    page.wait_text(
        f"The node is still catching up with the network. It is at block {height:,}, and the wallet waits for it."
    )
    kept = t.balance(page) == shown(t.total(0))
    page.click("Send")
    early = "The wallet can send once it has scanned the chain to its end." in page.text()
    late_node.behind = False
    t.look(page)
    page.wait_text(f"Up to date at block {height:,}, through {late.split('//')[1]}.")
    t.node.other_network = False
    check(
        kept and early and "The wallet can send once" not in page.text(),
        "a wallet that has all blocks of a node that is itself behind the network does not say that it is up to date",
        page.text()[:500],
    )
    t.pages.append(page)
    for server in (slow_server, late_server):
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------- 7: lock times
def lock_times(t: Pages) -> None:
    """A payment that is locked by blocks and by the clock"""
    t.browser.worker_script = c46.LIBRARY
    page = t.open()
    address = t.keep(page, t.create(page))
    t.browser.worker_script = ""
    t.wallet.rpc("transfer", {"destinations": [{"amount": 7 * COIN, "address": address}], "account_index": 0})
    t.mine(1, page)
    page.click("History")
    page.wait_text("Can be spent in 9 blocks.")
    said = {}
    for name, minutes in (("soon", 3), ("later", 45)):  # the nine blocks take nine minutes
        page.run_in_worker(f"__lock = '{int(time.time()) + minutes * 60}'")
        t.mine(1, page)
        page.wait_text("Can be spent" if name == "soon" else "Can be spent from")
        said[name] = [
            page.run("document.querySelector('.history em').textContent").strip(),
            page.run("document.querySelector('.balance + p').textContent"),
        ]
    day = r"from \d+ \w+ \d{4}(,| at) \d\d:\d\d on\."
    check(
        said["soon"] == ["Can be spent in 8 blocks.", "It can be spent within 8 blocks, about 8 minutes."]
        and re.fullmatch(f"Can be spent {day}", said["later"][0])
        and said["later"][1] == "It" + said["later"][0].removeprefix("Can").replace(" be", " can be", 1),
        "of two locks, the history and the balance both name the one that ends later",
        str(said),
    )
    page.close()


# ---------------------------------------------------------------- 8: addresses, links and the camera
def camera_film(args, file: Path, text: str) -> None:
    """A film for Chromium's false camera: a QR code of this text on a grey table, turned a little, in the light of a
    room (YUV4MPEG2, two pictures of 640 by 480)."""
    rows = squares_of(args, [text])[0]
    width, height, side = 640, 480, 400 / (len(rows) + 8)
    turn = math.radians(7)
    across, down = math.cos(turn) / side, math.sin(turn) / side
    size, middle = len(rows), len(rows) / 2
    picture = bytearray()
    for y in range(height):
        light = 200 + y // 16
        for x in range(width):
            i = int(middle + (y - height / 2) * across - (x - width / 2) * down + 100) - 100
            j = int(middle + (x - width / 2) * across + (y - height / 2) * down + 100) - 100
            if 0 <= i < size and 0 <= j < size:
                picture.append(45 if rows[i][j] == "1" else light)
            else:
                picture.append(light if -4 <= i < size + 4 and -4 <= j < size + 4 else 110)
    frame = b"FRAME\n" + bytes(picture) + bytes([128]) * (width * height // 2)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"YUV4MPEG2 W640 H480 F10:1 Ip A1:1 C420jpeg\n" + frame * 2)


def addresses(t: Pages) -> None:
    """Addresses, payment links and the camera"""
    page = t.restored(0)
    a = t.record["wallets"][0]
    want = t.expect.wallet("testnet", a["spend_secret"], "0123456789abcdef")
    plain = t.qr(page)
    page.click("Ask for an amount")
    codes, said = {}, {}
    for typed in ("12.5", "12345678.123456789", "0.000000001", "1000000000"):
        page.fill("Amount in OMB", typed)
        codes[typed] = t.qr(page)
    page.click("Copy the payment link")
    copied = page.run("window.__copied")
    page.fill("Amount in OMB", "1,5")
    said["1,5"] = t.problem(page)
    refused = [
        t.qr(page),
        page.run("document.querySelector('details[open] .buttons button').disabled"),
    ]
    check(
        plain == f"ombre:{a['address']}"
        and codes == {typed: f"{plain}?tx_amount={typed}" for typed in codes}
        and copied == codes["1000000000"]
        and refused == [plain, True],
        "the QR codes hold payment links with the wallet's address and the exact amount, also one of more units than a "
        "JavaScript number can count",
        f"{plain} {codes} {copied} {refused} {said}",
    )

    page.fill("Amount in OMB", "")
    page.fill("What is the new address for?", ODD)
    page.click("Make another address")
    page.wait("document.querySelector('.codes li')", "the new address")
    first = page.run("document.querySelector('.codes li > span').textContent")
    page.click("Rename")
    page.fill("Name of this address", "")
    page.click("Save the name")
    page.wait("document.querySelector('.codes li > span').textContent === 'Address 1'", "the address without a name")
    page.click("Rename")
    page.fill("Name of this address", "the baker")
    page.click("Save the name")
    page.wait("document.querySelector('.codes li > span').textContent === 'the baker'", "the new name")
    page.click("QR code")
    sub = t.expect_sub(a["spend_secret"], 0, 1)
    check(
        first == ODD and t.qr(page, ".codes svg.qr") == f"ombre:{sub}",
        "an address can have any name, get another one or none, and has a QR code",
        f"{first!r}",
    )

    page.click("Address with a payment ID")
    said = {}
    for typed in ("123", "0123456789abcdeg", "0" * 16):
        page.fill("Payment ID", typed)
        page.click("Make the address")
        said[typed] = t.problem(page)
    page.fill("Payment ID", " 0123456789ABCDEF ")
    page.click("Make the address")
    page.wait_text("Payment ID 0123456789abcdef:")
    made = page.run("[...document.querySelectorAll('p.address')].at(-1).textContent")
    code = t.qr(page, "details[open] div > svg.qr")
    page.fill("Payment ID", "")
    page.click("Make the address")
    page.wait("!document.body.innerText.includes('Payment ID 0123456789abcdef')", "a random payment ID")
    random = page.run("[...document.querySelectorAll('p.address')].at(-1).textContent")
    split = t.wallet.rpc("split_integrated_address", {"integrated_address": random})
    check(
        len(set(said.values())) == 1
        and "16 characters" in said["123"]
        and made == want["integrated"]
        and code == f"ombre:{made}"
        and split["standard_address"] == a["address"]
        and f"Payment ID {split['payment_id']}:" in page.text(),
        "addresses with a payment ID, a given one and a random one, are those that Ombre's own code makes; three wrong "
        "IDs are refused",
        f"{said} {made} != {want['integrated']}",
    )

    # what comes to such an address says which one it was. A spreadsheet would take the second ID for the number 1234
    digits = t.expect.wallet("testnet", a["spend_secret"], "0" * 12 + "1234")["integrated"]
    for address, units in ((made, 1_500_000_001), (digits, 2_500_000_002)):
        t.mine(10, page)  # after ten blocks, what came back from its last payment can be spent
        t.wallet.rpc("transfer", {"destinations": [{"amount": units, "address": address}], "account_index": 0})
    t.mine(10, page)
    t.paid[0] = -1_500_000_001 - 2_500_000_002
    page.click("History")
    page.click("Search and export")
    page.fill("Search", "0123456789abcdef")
    found = [entry[:1] + entry[2:] for entry in t.entries(page)]
    page.fill("Search", "")
    page.click("Save them as a table (CSV)")
    table = csv.DictReader(io.StringIO(t.download(page, "*.csv").read_text("utf-8-sig"), newline=""))
    ids = {row["Amount (OMB)"]: row["Payment ID"] for row in table}
    check(
        found == [("Received with payment ID 0123456789abcdef", "+" + shown(1_500_000_001))]
        and t.entries(page)[0][0] == "Received with payment ID 0000000000001234"
        and ids == {"2.500000002": "'0000000000001234", "1.500000001": "0123456789abcdef", omb(a["total"]): ""}
        and t.balance(page) == shown(t.total(0)),
        "a payment to an address with a payment ID shows the ID in the history, in its search and in its table",
        f"{found} {t.entries(page)} {ids} {t.balance(page)}",
    )
    page.click("Search and export")

    # links that somebody types, and pastes
    b = t.record["wallets"][1]["address"]
    page.click("Send")
    fields = lambda: [t.value(page, label) for label in ("To", "Amount in OMB")]
    page.fill("Amount in OMB", "7")
    page.fill("To", "")
    for letter in (link := f"ombre:{b}?tx_amount=3.5"):
        page.send("Input.insertText", {"text": letter})
    typed = fields()
    lines = dict(t.review(page))
    page.click("Change it")
    check(
        typed == [link, "7"] and (lines["To"], lines["Amount"]) == (b, shown(3_500_000_000)) and fields() == [b, "3.5"],
        "a link that is typed letter by letter is left alone until the person goes on",
        f"{typed} {lines} {fields()}",
    )
    taken = {}
    for link in (
        f"ombre:{b}",
        f" OMBRE:{b}?tx_amount=12345678.123456789 ",
        f"ombre:{b}?recipient_name=Zo%C3%AB&tx_description=What%20for?&tx_amount=2.5&unknown=1",
        t.wallet.rpc("make_uri", {"address": b, "amount": HUGE, "tx_description": "1 + 1 = 2?"})["uri"],
    ):
        page.fill("To", "")
        page.fill("Amount in OMB", "7")
        page.fill("To", link)
        taken[link] = [*fields(), page.run("document.querySelector('.field + .hint').textContent")]
    check(
        list(taken.values())
        == [
            [b, "7", "The link asks for any amount."],
            [b, "12345678.123456789", "The link asks for 12345678.123456789 OMB."],
            [b, "2.5", "The link asks for 2.5 OMB: “Zoë: What for?”."],
            [b, "12345678.123456789", "The link asks for 12345678.123456789 OMB: “1 + 1 = 2?”."],
        ],
        "a payment link in the field for the address fills in the address and the exact amount, and says what it is for",
        str(taken),
    )
    page.click("Check the payment")
    poor = t.problem(page)

    page.click("More options")
    c = t.record["wallets"][2]["address"]
    now = lambda: [*fields(), t.value(page, "Note"), page.run("document.querySelector('.field + .hint').textContent")]
    kept = []
    for typed in (("", ""), ("7", "for me")):
        page.fill("To", "")
        for label, value in zip(("Amount in OMB", "Note"), typed):
            page.fill(label, value)
        for text in (f"ombre:{b}?tx_amount=2.5&tx_description=rent" if not typed[0] else f"ombre:{b}", c):
            page.fill("To", text)
            kept.append(now())
    check(
        kept
        == [
            [b, "2.5", "rent", "The link asks for 2.5 OMB: “rent”."],
            [c, "", "", ""],
            [b, "7", "for me", "The link asks for any amount."],
            [c, "7", "for me", ""],
        ],
        "when another address takes the place of a payment link, the amount and the note that the link brought go with it; "
        "what the person typed stays",
        str(kept),
    )
    page.fill("Note", "")
    page.click("More options")

    damaged = {
        f"ombre:{b[:50]}": "its address is not complete",
        "ombre:": "its address is not complete",
        f"ombre:{b}?tx_amount=1,5": "its amount is “1,5”",
        f"ombre:{b}?tx_amount=1e3": "its amount is “1e3”",
        f"ombre:{b}?tx_amount=1&tx_amount=2": "“tx_amount=2” cannot be read",
        f"ombre:{b}?tx_description=%E0%A4": "“tx_description=%E0%A4” cannot be read",
        f"ombre:{b}?tx_amount": "“tx_amount” cannot be read",
    }
    wrong = {}
    for link, why in damaged.items():
        page.fill("To", "")
        page.fill("To", link)
        if (got := t.problem(page)) != f"This payment link is damaged: {why}.":
            wrong[link[-30:]] = got
    page.fill("To", f"ombre:{b}?tx_payment_id={'1' * 16}")
    old = t.problem(page)
    page.fill("To", f"monero:{b}")
    page.fill("Amount in OMB", "1")
    page.click("Check the payment")
    foreign = t.problem(page)
    check(
        poor == "The wallet does not hold that much, counting the fee."
        and not wrong
        and "separate payment ID" in old
        and foreign.startswith("This is not an address of Ombre's testnet."),
        f"{len(damaged)} damaged links are refused, each with its reason, and so are one with a payment ID of its own and "
        "one of another coin",
        f"{poor!r} {wrong} {old!r} {foreign!r}",
    )

    # the camera; the film shows a link
    ended = lambda: page.run("window.__streams.flatMap(s => s.getTracks()).map(t => t.readyState)")
    page.fill("To", "")
    page.fill("Amount in OMB", "")
    page.click("Scan a QR code")
    page.wait_text("The link asks for", 60)
    scanned = [*fields(), page.run("document.querySelector('.field + .hint').textContent")]
    own_reader = page.run("'BarcodeDetector' in window ? BarcodeDetector.getSupportedFormats() : []")
    off = ended()
    check(
        scanned == [t.film[0], t.film[1], f"The link asks for {t.film[1]} OMB: “{t.film[2]}”."] and off == ["ended"],
        f"the camera reads a payment link off a picture ({'the browser' if own_reader else 'this page'} reads the code), "
        "and is off as soon as it has it",
        f"{scanned} {off}",
    )

    # what other devices do. A browser that reads codes itself, one that lacks a part for that and one that finds nothing;
    # a camera without a picture at first. The page's own reader is a program that the page loads when it needs it
    page.run("window.__film = window.createImageBitmap")
    link = f"ombre:{b}?tx_amount=1.25"
    reads = """window.BarcodeDetector = class { detect(video) { return %s; }
      static async getSupportedFormats() { return ["ean_13", "qr_code"]; } }"""
    no_picture = "new DOMException('The provided element has no picture.', 'InvalidStateError')"
    devices = {
        "reads": reads % f"Promise.resolve([{{ rawValue: {json.dumps(link)} }}])",
        "lacks a part": reads % "Promise.reject(new DOMException('service unavailable', 'NotSupportedError'))",
        "finds nothing": reads % "Promise.resolve([])",
        "no picture at first": f"""delete window.BarcodeDetector; window.__looks = 0;
          window.createImageBitmap = (...given) => ++window.__looks < 5 ? Promise.reject({no_picture}) : __film(...given)""",
    }
    got = {}
    for name, device in devices.items():
        page.run(f"(() => {{ {device}; window.__streams = []; performance.clearResourceTimings(); }})()")
        page.fill("To", "")
        page.fill("Amount in OMB", "")
        page.click("Scan a QR code")
        page.wait_text("The link asks for", 60)
        loaded = page.run("performance.getEntriesByType('resource').some((r) => r.name.includes('/reader.'))")
        got[name] = [*fields(), "this page" if loaded else "the browser", *ended()]
    from_film = [*t.film[:2], "this page", "ended"]
    check(
        got == {name: from_film for name in devices} | {"reads": [b, "1.25", "the browser", "ended"]}
        and page.run("window.__looks") >= 5,
        "a browser that reads codes itself does so; where it fails or finds nothing, and where a camera needs a moment to "
        "its first picture, this page reads the code",
        str(got),
    )

    # the page's reader is not there, because the site has a newer version by now. The page can hear of that before it has a
    # picture for the reader
    page.run("""window.createImageBitmap = async (...given) => {
      await new Promise((next) => setTimeout(next, 700)); return __film(...given); }""")
    reader = next((t.server.folder / "assets").glob("reader.*.js"))
    reader.rename(reader.with_suffix(".gone"))
    page.send("Network.clearBrowserCache")
    page.run("window.__streams = []")
    page.click("Scan a QR code")
    unread = [t.problem(page), *ended()]
    reader.with_suffix(".gone").rename(reader)
    page.run("window.createImageBitmap = __film")
    check(
        unread
        == [
            "The camera does not work: the program that reads QR codes did not load. You can paste the address instead.",
            "ended",
        ],
        "when the program that reads QR codes does not load, the page says so and switches the camera off",
        str(unread),
    )

    # with a reader that finds nothing, the camera stays on until something ends it. It is hard to find nothing in this
    # film, so the readers get no picture
    page.run(BLIND)
    states = {}

    def scan(why: str, how) -> None:
        page.run("window.__streams = []")
        page.click("Scan a QR code")
        page.wait("window.__streams.length && document.querySelector('video')?.readyState > 1", "the camera's picture")
        on = ended()
        how()
        states[why] = (on, ended(), page.run("Boolean(document.querySelector('video'))"))

    def another_field() -> None:
        page.click("More options")
        page.click("Add another receiver")
        page.click("Scan a QR code")  # the first field's button is gone while its camera looks
        page.wait("window.__streams.length === 2 && document.querySelector('video')?.readyState > 1", "its picture")
        both.extend([*ended(), page.run("document.querySelectorAll('video').length")])
        page.click("Stop the camera")
        page.click("Remove this receiver")
        page.click("More options")

    both = []
    scan("the button", lambda: page.click("Stop the camera"))
    scan("the camera itself", lambda: page.run("__streams[0].getTracks()[0].dispatchEvent(new Event('ended'))"))
    unplugged = [t.problem(page)]
    page.fill("To", b)
    unplugged.append(page.run("document.querySelector('.scan .problem').textContent"))
    scan("another field", another_field)
    scan("somebody who types", lambda: page.fill("To", b))
    page.fill("Amount in OMB", "1")
    scan("the payment to check", lambda: t.review(page))
    page.click("Change it")
    scan("another part of the wallet", lambda: page.click("History"))
    page.click("Send")
    hide = lambda state: page.run(
        f"(Object.defineProperty(document, 'visibilityState', {{ configurable: true, get: () => '{state}' }}),"
        " document.dispatchEvent(new Event('visibilitychange')))"
    )
    scan("another tab", lambda: hide("hidden"))
    hide("visible")
    scan("the lock", lambda: (page.click("Lock"), page.wait_text("Open your wallet")))
    check(
        states.pop("another field") == (["live"], ["ended"] * 2, False)
        and both == ["ended", "live", 1]
        and all(state == (["live"], ["ended"], False) for state in states.values())
        and len(states) == 7
        and unplugged == ["The camera does not work: it was switched off. You can paste the address instead.", ""],
        "the camera goes off with its button, when it looks for the code of another field, when somebody types the address, "
        "when the payment is checked, when the person goes to another part of the wallet or to another tab, and with the "
        "lock; and the page says so when it goes off by itself, until there is an address",
        f"{states} {both} {unplugged!r}",
    )
    t.unlock(page)
    page.click("Send")
    said = []
    for name in ("NotAllowedError", "NotFoundError"):
        page.run(f"navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('', '{name}'))")
        page.click("Scan a QR code")
        said.append(t.problem(page))
    check(
        said
        == [
            "The browser does not let this page use the camera. You can allow it beside the page's address. You can paste "
            "the address instead.",
            "This device has no camera. You can paste the address instead.",
        ],
        "without a camera, or without the permission for it, the page says what is wrong and what to do",
        str(said),
    )
    none = t.restored(1, "Object.defineProperty(Navigator.prototype, 'mediaDevices', { get: () => undefined });")
    none.click("Send")
    check(
        "Check the payment" in none.text() and "Scan a QR code" not in none.text(),
        "in a browser that has cameras switched off for all pages, there is no button for one",
    )
    t.pages += [page, none]


# ---------------------------------------------------------------- 9: sending
def sending(t: Pages) -> None:
    """Fees and several receivers"""
    page = t.restored(2)
    b = [t.wallet.rpc("create_address", {"account_index": 0})["address"] for _ in range(3)]
    page.click("Send")
    page.click("More options")
    fees = {}
    for speed in ("Default", "Low", "Normal", "Fast"):
        page.fill("To", b[0])
        page.fill("Amount in OMB", "1")
        t.choose(page, "Fee", speed)
        fees[speed] = units_of(dict(t.review(page))["Fee"])
        page.click("Change it")
    ratio = {speed: round(fee / fees["Low"]) for speed, fee in fees.items()}  # they weigh a few bytes more or less
    check(
        ratio == {"Default": 1, "Low": 1, "Normal": 4, "Fast": 16},
        "a normal fee is 4 times the low one, a fast one 16 times; while blocks are empty, the default is the low one",
        f"{fees} {ratio}",
    )

    # three receivers, two of them with addresses that are wrong at first
    amounts = [3 * COIN + 1, 5 * COIN + 20, 7 * COIN + 300]
    t.choose(page, "Fee", "Low")
    page.click("Add another receiver")
    page.click("Add another receiver")
    page.click("Add another receiver")
    page.run(
        "[...document.querySelectorAll('button')].filter(b => b.textContent === 'Remove this receiver').at(-1).click()"
    )
    page.fill("Amount in OMB", omb(amounts[0]))
    for i in (1, 2):
        page.fill(f"To receiver {i + 1}", b[i] if i == 1 else b[i][:-1])
        page.fill(f"Amount in OMB for receiver {i + 1}", omb(amounts[i]))
    page.click("Check the payment")
    page.wait("document.querySelector('[aria-invalid]')", "a refusal")
    wrong = page.run("document.querySelector('[aria-invalid]').closest('.field').querySelector('label').textContent")
    page.fill("To receiver 3", f"ombre:{b[2]}?tx_amount={omb(amounts[2])}")
    page.fill("Note", ODD)
    lines = t.review(page)
    fee = units_of(dict(lines)["Fee"])
    check(
        wrong == "To receiver 3"
        and lines
        == [
            *((f"To receiver {i + 1}", f"{b[i]} {shown(amounts[i])}") for i in range(3)),
            ("To all 3 receivers", shown(sum(amounts))),
            ("Fee", shown(fee)),
            ("Together", shown(sum(amounts) + fee)),
        ],
        "with three receivers, the page shows each one with its amount, their sum, the fee and all of it together; a wrong "
        "address is said at its receiver",
        f"{wrong} {lines}",
    )
    before = t.wallet.rpc("get_balance", {"account_index": 0})["balance"]
    tx_hash = t.send(page, sum(amounts))
    t.mine(10, page)
    t.wallet.rpc("refresh")
    got = t.wallet.rpc("get_transfer_by_txid", {"txid": tx_hash})["transfers"]
    page.click("History")
    page.click("Sent")
    lines = sorted(line for line in t.lines(page) if line[0] in ("To", "Fee"))
    check(
        sorted(one["amount"] for one in got) == amounts
        and t.wallet.rpc("get_balance", {"account_index": 0})["balance"] == before + sum(amounts)
        and t.balance(page) == shown(t.total(2) - sum(amounts) - fee)
        and lines == sorted([("Fee", shown(fee)), *(("To", f"{b[i]} {shown(amounts[i])}") for i in range(3))])
        and t.entries(page)[0] == ("Sent", ODD, "−" + shown(sum(amounts))),
        "each of the three gets its amount in one transaction, and the history shows all of them with the note that was "
        "written with the payment",
        f"{[one['amount'] for one in got]} {lines} {t.entries(page)[0]}",
    )

    t.paid[2] = sum(amounts) + fee

    # no more than fifteen, and two payment IDs do not fit into one payment
    page.click("Send")
    page.click("Start a new payment")
    page.click("More options")
    for _ in range(14):
        page.click("Add another receiver")
    full = page.run(
        "[...document.querySelectorAll('button')].find(b => b.textContent === 'Add another receiver').disabled"
    )
    many = [t.wallet.rpc("create_address", {"account_index": 0})["address"] for _ in range(15)]
    for i, address in enumerate(many):
        page.fill(f"To receiver {i + 1}" if i else "To", address)
        page.fill(f"Amount in OMB for receiver {i + 1}" if i else "Amount in OMB", omb(i + 1))
    fifteen = dict(t.review(page))
    page.click("Change it")
    for _ in range(13):
        page.click("Remove this receiver")
    with_id = [
        t.wallet.rpc("make_integrated_address", {"standard_address": address, "payment_id": digit * 16})[
            "integrated_address"
        ]
        for address, digit in ((t.record["wallets"][1]["address"], "1"), (t.record["wallets"][3]["address"], "2"))
    ]
    page.fill("To", with_id[0])
    page.run("__find('field', 'To receiver').focus()")
    page.fill("To receiver", with_id[1])
    page.click("Check the payment")
    two_ids = t.problem(page)
    check(
        full and fifteen["To all 15 receivers"] == shown(sum(range(1, 16))) and "it can only be paid alone" in two_ids,
        "a payment has fifteen receivers at most; two addresses with payment IDs are refused in one payment",
        f"{full} {fifteen.get('To all 15 receivers')} {two_ids!r}",
    )

    # one of them can be paid, and the receiver sees the payment ID
    page.click("Remove this receiver")
    page.fill("Amount in OMB", "2.5")
    lines = t.review(page)
    fee = units_of(dict(lines)["Fee"])
    tx_hash = t.send(page, 2_500_000_000)
    t.mine(10, page)
    t.wallet.rpc("refresh")
    got = t.wallet.rpc("get_transfer_by_txid", {"txid": tx_hash})["transfer"]
    page.click("History")
    page.click("Sent")
    shows = dict(reversed(t.lines(page)))  # an older payment is open below it
    check(
        lines[0] == ("To", with_id[0])
        and (got["amount"], got["payment_id"]) == (2_500_000_000, "1" * 16)
        and shows["To"] == with_id[0]
        and t.entries(page)[0] == ("Sent", "", "−" + shown(2_500_000_000)),
        "a payment to an address with a payment ID arrives, and ombre-wallet-rpc finds the ID in it",
        f"{lines} {got} {shows}",
    )
    t.paid[2] += 2_500_000_000 + fee
    page.click("Sent")

    # the wallet's own address stays its own with a payment ID in it: the payment costs the fee only
    page.click("Receive")
    page.click("Address with a payment ID")
    page.fill("Payment ID", "2" * 16)
    page.click("Make the address")
    page.wait_text("Payment ID 2222222222222222:")
    mine = page.run("[...document.querySelectorAll('p.address')].at(-1).textContent")
    page.click("Send")
    page.click("Start a new payment")
    page.fill("To", mine)
    page.fill("Amount in OMB", "4")
    fee = units_of(dict(t.review(page))["Fee"])
    named = "An address of this wallet." in page.text()
    t.send(page, 4 * COIN)
    t.mine(10, page)
    t.paid[2] += fee
    page.click("History")
    entry = t.entries(page)[0]
    page.click("Search and export")
    page.click("Save them as a table (CSV)")
    row = next(csv.DictReader(io.StringIO(t.download(page, "*.csv").read_text("utf-8-sig"), newline="")))
    page.click("Search and export")
    check(
        named
        and entry == ("Sent to this wallet", "", shown(4 * COIN))
        and (row["Kind"], row["Paid to"], row["Balance change (OMB)"]) == ("self", mine, f"-{omb(fee)}")
        and t.balance(page) == shown(t.total(2)),
        "a payment to the wallet's own address with a payment ID is one to itself, which costs the fee only",
        f"{named} {entry} {row} {t.balance(page)} != {shown(t.total(2))}",
    )

    # the fee that was chosen for the page is that of a new payment
    page.click("Settings")
    page.click("Preferences")
    t.choose(page, "Fee of a new payment", "Normal")
    page.click("Send")
    t.reopen(page)
    t.ready(page)
    page.click("Send")
    page.click("More options")
    check(t.value(page, "Fee") == "normal", "a new payment starts with the fee that was chosen for the page")
    t.pages.append(page)


# ---------------------------------------------------------------- 10: notes, search and the table
def history(t: Pages) -> None:
    """Notes, search and the history as a table"""
    page = t.restored(3)
    d = t.record["wallets"][3]
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    page.fill("What is the new address for?", 'Rent, "flat"')
    page.click("Make another address")
    page.wait_text('Rent, "flat"')
    rent = t.expect_sub(d["spend_secret"], 0, 1)
    t.pay(page, b_address, TO_B := 2_000_000_003)
    sent = t.send(page, TO_B)
    t.mine(1, page)
    t.wallet.rpc("refresh")
    paid = t.wallet.rpc("transfer", {"destinations": [{"amount": 4_000_000_004, "address": rent}], "account_index": 0})
    t.look(page)
    page.click("History")
    page.wait_text("Waits for a block")

    # notes: their own time stamp, any text, several lines; one that others see nothing of
    page.click("Moved over")
    page.click("Insert date and time")
    stamp = t.value(page, "Note")
    now = time.time()
    page.run("document.execCommand('insertText', false, 'the claim')")
    page.click("Save the note")
    page.wait("[...document.querySelectorAll('.written')].some(e => e.textContent.endsWith('the claim'))", "the note")
    page.click("Moved over")
    page.click("Sent")
    page.fill("Note", ODD + "\n=1+1")
    page.click("Save the note")
    page.wait("document.querySelectorAll('.written').length === 2", "the second note")
    page.click("Sent")
    page.click("Received")
    page.fill("Note", "=HYPERLINK(1)")
    page.click("Save the note")
    page.wait("document.querySelectorAll('.written').length === 3", "the third note")
    store = json.dumps(page.run(c46.READ_STORE)).encode()
    t.mine(1, page)
    t.reopen(page)
    t.ready(page)
    page.click("History")
    page.wait("document.querySelectorAll('.written').length === 3", "the notes")
    times = {time.strftime("%Y-%m-%d %H:%M ", time.localtime(now - back)) for back in (0, 60)}
    entries = t.entries(page)
    check(
        stamp in times
        and [note for _, note, _ in entries] == ["=HYPERLINK(1)", ODD + "\n=1+1", stamp + "the claim"]
        and entries[0][0] == 'Received for Rent, "flat"'
        and b"claim" not in store
        and base64.b64encode(b"the claim")[:8] not in store,
        "notes of any text, with the time from a button, are there after the wallet was locked, and cannot be read in "
        "what the browser stores",
        f"{stamp!r} {entries}",
    )

    # what is shown
    page.click("Search and export")
    found = {}
    for kind, words in (
        *(("All", ""), ("Received", ""), ("Sent", ""), ("Waiting", "")),
        *(("All", "CLAIM"), ("All", "flat"), ("All", b_address[20:40]), ("All", sent[:12]), ("Sent", "flat")),
    ):
        t.choose(page, "Show", kind)
        page.fill("Search", words)
        found[kind, words] = len(t.entries(page)), page.run("document.querySelector('.fold .hint[role]').textContent")
    check(
        [count for count, _ in found.values()] == [3, 2, 1, 0, 1, 1, 1, 1, 0]
        and found["All", ""][1] == "3 payments."
        and found["Sent", ""][1] == "1 payment of 3."
        and "No payment fits." in page.text(),
        "the history shows what was received or sent, or waits, and finds notes, names, addresses and transactions",
        str(found),
    )

    # the table
    def table(kind: str) -> tuple[str, list[dict[str, str]]]:
        t.choose(page, "Show", kind)
        page.fill("Search", "")
        page.click("Save them as a table (CSV)")
        file = t.download(page, "*.csv")
        data = file.read_bytes().decode()
        if data[0] != "\ufeff" or data.count("\n") != data.count("\r\n") + data.count("🌱\n"):
            raise ValueError("no mark for UTF-8, or lines that do not end with CR LF")
        return file.name, list(csv.DictReader(io.StringIO(data[1:], newline="")))

    name, rows = table("All")
    transfer = t.wallet.rpc("get_transfer_by_txid", {"txid": sent})["transfer"]
    times = {n: t.daemon.rpc("get_block_header_by_height", {"height": n})["block_header"]["timestamp"] for n in (1,)}
    fee = t.daemon.transaction(sent)["tx"]["rct_signatures"]["txnFee"]
    units = lambda text: (
        (-1 if text.startswith("-") else 1)
        * (int(text.lstrip("-").split(".")[0]) * COIN + int((text.split(".") + [""])[1].ljust(9, "0") or 0))
    )
    changes = [units(row["Balance change (OMB)"]) for row in rows]
    top = {"Status": "confirmed", "Account": "Main account"}
    want = [
        top
        | {"Direction": "in", "Kind": "received", "Amount (OMB)": "4.000000004", "Fee (OMB)": "0"}
        | {"Transaction": paid["tx_hash"], "Address label": 'Rent, "flat"', "Paid to": "", "Note": "'=HYPERLINK(1)"}
        | {"Payment ID": ""},
        top
        | {"Direction": "out", "Kind": "sent", "Amount (OMB)": "2.000000003", "Fee (OMB)": omb(fee)}
        | {"Transaction": sent, "Address label": "", "Paid to": b_address, "Note": ODD + "\n=1+1"},
        top
        | {"Direction": "in", "Kind": "claim", "Amount (OMB)": omb(d["total"]), "Fee (OMB)": "0", "Block": "1"}
        | {"Date (UTC)": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(times[1]))}
        | {"Transaction": t.record["block1"]["claims_tx_hash"], "Note": stamp + "the claim"},
    ]
    check(
        name == f"My-wallet-{time.strftime('%Y-%m-%d', time.gmtime())}.csv"
        and len(rows) == 3
        and all(row[key] == value for row, one in zip(rows, want) for key, value in one.items())
        and rows[1]["Block"] == str(transfer["height"])
        and sum(changes) == d["total"] + 4_000_000_004 - 2_000_000_003 - fee == units_of(t.balance(page)),
        "the table has every payment with its exact amounts, and its changes add up to the balance; a note that a "
        "spreadsheet would run as a formula is text",
        f"{name} {rows} {changes} {t.balance(page)}",
    )
    t.paid[3] = 2_000_000_003 + fee - 4_000_000_004
    _, rows = table("Received")
    check([row["Kind"] for row in rows] == ["received", "claim"], "a table of what is shown holds only that", str(rows))
    page.close()

    # an amount of more units than a JavaScript number can count, from the library to the table
    t.browser.worker_script = c46.LIBRARY.replace(
        "return done(__fail",
        'text = text.replace(/"amount":\\d+/g, `"amount":' + str(HUGE) + "`);\n return done(__fail",
    )
    page = t.restored(3)
    t.browser.worker_script = ""
    page.click("History")
    page.click("Search and export")
    amounts = [amount for *_, amount in t.entries(page)]
    _, rows = table("Received")
    page.click("Moved over")
    check(
        amounts[-1] == "+" + shown(HUGE) and rows[-1]["Amount (OMB)"] == rows[-1]["Balance change (OMB)"] == omb(HUGE),
        "amounts beyond 2^53 units come through the wallet, the page and the table without a digit changed",
        f"{amounts} {rows[-1:]}",
    )
    page.close()


# ---------------------------------------------------------------- 11: accounts
def accounts(t: Pages) -> None:
    page = t.restored(0)
    one = page.run("document.querySelector('.account').hidden")
    page.click("Settings")
    page.click("Accounts")
    page.click("Add an account")
    nameless = t.problem(page)
    page.fill("Name of the new account", ODD[:40])
    page.click("Add an account")
    page.wait_text("All 2 accounts together")
    odd_name = page.run("[...document.querySelectorAll('.codes li > span:first-child')].map(e => e.textContent)")
    page.run("[...document.querySelectorAll('.codes button')].at(-1).click()")
    page.fill("Name of this account", "Savings")
    page.click("Save the name")
    page.wait("document.querySelector('#account').options[1]?.text.startsWith('Savings')", "the account's new name")
    check(
        one
        and nameless == "Give the account a name."
        and odd_name == ["Main account", ODD[:40].strip()]
        and page.run("[...document.querySelector('#account').options].map(o => o.text)")
        == [f"Main account: {omb(t.total(0))} OMB", "Savings: 0 OMB"],
        "a wallet with one account shows no list of them; a second one gets a name, and another one, and is in the list",
        f"{one} {nameless!r} {odd_name}",
    )

    # from the first to the second, and part of it back
    page.click("Send")
    page.click("More options")
    t.choose(page, "Pay into an account", "Savings")
    into = t.value(page, "To")
    page.fill("Amount in OMB", "100.5")
    lines = dict(t.review(page))
    text = page.text()
    first = units_of(lines["Fee"])
    t.send(page, 100_500_000_000)
    t.mine(10, page)
    main = t.total(0) - 100_500_000_000 - first
    page.click("History")
    there = t.entries(page)[0]
    page.click("Sent to")
    known = "Your own account “Savings”." in page.text()
    options = "[...document.querySelector('#account').options].map(o => o.text)"
    both = page.run(options)
    t.choose(page, "Account", "Savings")
    page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(100_500_000_000))}", "the savings")
    here = t.entries(page)[0]
    page.click("Receive")
    its_address = page.run("document.querySelector('p.address').textContent")
    no_id = page.run(
        "![...document.querySelectorAll('summary')].some(e => e.checkVisibility() && e.innerText.startsWith('Address with'))"
    )
    check(
        into == its_address == t.expect_sub(t.record["wallets"][0]["spend_secret"], 1, 0)
        and lines["From"] == "Main account"
        and "Your own account “Savings”." in text
        and there == ("Sent to Savings", "", "−" + shown(100_500_000_000))
        and here == ("Received from Main account", "", "+" + shown(100_500_000_000))
        and known
        and both == [f"Main account: {omb(main)} OMB", "Savings: 100.5 OMB"]
        and f"All 2 accounts together hold {omb(main + 100_500_000_000)} OMB." in page.text()
        and no_id,
        "a payment into another account of the wallet: chosen from a list, named when it is checked and in both "
        "histories, and only its fee is gone from the whole",
        f"{into} {its_address} {lines} {there} {here} {both}",
    )
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    before = t.wallet.rpc("get_balance", {"account_index": 0})["balance"]
    page.click("Send")
    page.click("Start a new payment")
    page.fill("To", b_address)
    page.fill("Amount in OMB", "60")
    t.review(page)
    # the account changes while the page asks about the payment: the payment is forgotten
    t.choose(page, "Account", "Main account")
    page.wait_text("Check the payment")
    page.wait("!document.body.innerText.includes('Together')", "the form again")
    pool = t.daemon.rpc("get_info")["tx_pool_size"]
    t.choose(page, "Account", "Savings")
    page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(100_500_000_000))}", "the savings")
    second = units_of(dict(t.review(page))["Fee"])
    t.send(page, 60 * COIN)
    t.mine(1, page)
    t.wallet.rpc("refresh")
    left = [main, 100_500_000_000 - 60 * COIN - second]
    page.click("Settings")
    page.click("Accounts")
    listed = page.run("[...document.querySelectorAll('.codes li > .money')].map(e => e.textContent)")
    check(
        pool == 0
        and t.wallet.rpc("get_balance", {"account_index": 0})["balance"] == before + 60 * COIN
        and listed == [shown(units) for units in left]
        and t.balance(page) == shown(left[1]),
        "a payment from the second account is paid from its coins alone; one that waited for its answer is forgotten when "
        "another account is chosen",
        f"{pool} {listed} != {[shown(units) for units in left]}",
    )

    # what ombre-wallet-rpc says of the same wallet
    with tn.Wallet(t.args.ombre_bin, WORK / "accounts", t.daemon) as native:
        c46.from_keys(native, "a", t.record["wallets"][0])
        seen = native.rpc("get_accounts")["subaddress_accounts"]
    check(
        [one["balance"] for one in seen] == left, "ombre-wallet-rpc has the same two balances for these keys", str(seen)
    )
    t.reopen(page)
    kept = page.run(options)
    again = t.restored(0)
    found = again.run(options)
    check(
        kept == [f"Main account: {omb(left[0])} OMB", f"Savings: {omb(left[1])} OMB"]
        and found == [f"Main account: {omb(left[0])} OMB", f"Account 1: {omb(left[1])} OMB"],
        "the accounts are there again when the wallet is opened, and from the 25 words, without their names",
        f"{kept} {found}",
    )

    # forms that somebody leaves without an end: as long as one is open, the list under it does not change
    forms = lambda: again.run(
        "[...document.querySelectorAll('section label')].filter(e => e.checkVisibility()).map(e => e.innerText)"
        ".filter(e => /^(Name of this account|Address of the node)$/.test(e))"
    )
    t.settings(again, "Accounts", "Rename")
    again.fill("Name of this account", "half a na")
    again.click("Nodes")
    t.settled(again)
    extra = f"https://localhost:{tn.free_port()}"  # where nobody answers
    t.others.append(extra)
    again.fill("Address of another node", extra)
    again.click("Add this node")
    again.wait_text("Waits until the wallet is opened again.")
    t.press(again, extra, "Change")
    left_open = [forms()]
    again.click("History")
    again.click("Settings")
    left_open.append(forms())
    names = again.run("[...document.querySelectorAll('.codes li > span:first-child')].map(e => e.textContent)")
    # and a wallet can be removed while one is open
    again.click("Rename")
    left_open.append(forms())
    again.click("Remove this wallet")
    again.tick("I have the 25 words")
    again.click("Remove wallet")
    again.wait_text("was removed from this browser")
    again.wait_text("Create a new wallet")
    check(
        left_open == [["Name of this account", "Address of the node"], [], ["Name of this account"]]
        and names == ["Main account", "Account 1"],
        "a name or an address that somebody began to change is let go when they go elsewhere, and the lists are up to date "
        "again; a wallet can be removed in the middle of it",
        f"{left_open} {names}",
    )
    t.pages += [page, again]


# ---------------------------------------------------------------- 12: backup files
def seal(about: dict, keys: bytes, cache: bytes) -> bytes:
    """A backup file with a right checksum, as site/src/backup.ts describes it."""
    lines = [about[k] for k in ("format", "app", "network", "name", "created", "exported", "kind")]
    head = "".join(f"{line}\n" for line in [*lines, len(keys), len(cache)]).encode()
    parts = {"keys": base64.b64encode(keys).decode(), "cache": base64.b64encode(cache).decode()}
    return json.dumps(about | parts | {"sha256": hashlib.sha256(head + keys + cache).hexdigest()}).encode()


def backups(t: Pages) -> None:
    """Backup files"""
    page = t.restored(2)
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    page.fill("What is the new address for?", "the baker")
    page.click("Make another address")
    page.wait_text("the baker")
    t.pay(page, b_address, 3 * COIN)
    page.click("Change it")
    page.click("More options")
    page.fill("Note", ODD)
    t.review(page)
    tx_hash = t.send(page, 3 * COIN)
    t.mine(1, page)
    whole = units_of(t.balance(page))
    reminded = page.run("!document.querySelector('.reminder').hidden")
    page.click("Make one")
    page.wait_text("This wallet was never saved to a file.")
    page.click("Save a backup file")
    page.wait_text("Last saved to a file on")
    full = t.download(page, "My-wallet.ombre")
    after = page.run("!document.querySelector('.reminder').hidden")
    page.tick("only the keys")
    page.click("Save a backup file")
    small = t.download(page, "My-wallet.ombre")
    about = {file: json.loads(file.read_text()) for file in (full, small)}
    kinds = []
    for file, made in about.items():
        keys, cache = (base64.b64decode(made.pop(part)) for part in ("keys", "cache"))
        right = json.loads(seal(made, keys, cache))["sha256"] == made["sha256"]
        kinds.append((made["format"], made["app"], made["network"], made["name"], made["kind"], bool(cache), right))
    check(
        reminded
        and not after
        and kinds
        == [(1, "ombre-web-wallet", "testnet", "My wallet", kind, kind == "full", True) for kind in ("full", "keys")]
        and small.stat().st_size < 4_000 < 100_000 < full.stat().st_size
        and not any(
            secret in file.read_bytes() for file in about for secret in (b"baker", ODD.encode(), PASSWORD.encode())
        ),
        f"backup files with everything ({full.stat().st_size:,} bytes) and with the keys only ({small.stat().st_size:,}): "
        "their checksums are right, and nothing in them can be read; the page reminds of a backup until there is one",
        f"{reminded} {after} {kinds}",
    )

    # into Ombre's own wallet, by way of bin/unpack_backup.py
    unpack = lambda *given: subprocess.run(
        [sys.executable, "bin/unpack_backup.py", *map(str, given)], capture_output=True, text=True
    )
    c = t.record["wallets"][2]
    with tn.Wallet(t.args.ombre_bin, WORK / "native", t.daemon) as native:
        folder = WORK / "native" / "wallets"
        seen = {}
        for file, name in ((full, "full"), (small, "small")):
            ran = unpack(shutil.copy(file, WORK / f"{name}.ombre"), folder)
            files = sorted(p.name for p in folder.glob(f"{name}*"))
            native.rpc("open_wallet", {"filename": name, "password": PASSWORD})
            height = native.rpc("get_height")["height"] if name == "full" else 0
            native.rpc("refresh")
            seen[name] = {
                "ran": (ran.returncode, files),
                "address": native.rpc("get_address", {"account_index": 0})["addresses"][0]["address"],
                "labels": [one["label"] for one in native.rpc("get_address", {"account_index": 0})["addresses"][1:]],
                "balance": native.rpc("get_balance", {"account_index": 0})["balance"],
                "note": native.rpc("get_tx_notes", {"txids": [tx_hash]})["notes"],
                "height": height,
            }
            native.rpc("close_wallet")
        twice = unpack(WORK / "full.ombre", folder)
    same = {"address": c["address"], "balance": whole}
    check(
        seen["full"]
        == same
        | {"ran": (0, ["full", "full.keys"]), "labels": ["the baker"], "note": [ODD], "height": t.daemon.height()}
        and {k: v for k, v in seen["small"].items() if k in same} == same
        and seen["small"]["ran"][0] == 0
        and seen["small"]["note"] == [""]
        and twice.returncode == 1
        and "is there already" in twice.stderr,
        "bin/unpack_backup.py takes the wallet's own files out of both; ombre-wallet-rpc opens them, with the balance, "
        "and of the full one with names, notes and the scanned chain too. It writes over nothing",
        f"{seen} {twice.stderr}",
    )

    # back into the page, in another browser
    def choose(other, file: Path) -> str:
        other.click("Open a backup or wallet files")
        other.choose_file("Keys file or backup file", file)
        other.wait_text("A backup of")
        return other.run("document.querySelector('form [role=status]').textContent")

    # a slow or absent node shows what the file itself brings
    t.node.holds.add("/getblocks.bin")
    other = t.open(WATCH)
    said = [choose(other, full)]
    named = t.value(other, "Name")
    cache_field = other.run(
        "[...document.querySelectorAll('label')].some(e => e.checkVisibility() && e.innerText.startsWith('Wallet file'))"
    )
    other.fill("Password", "wrong password")
    other.click("Open wallet")
    refused = t.problem(other)
    other.fill("Password", PASSWORD)
    other.click("Open wallet")
    other.wait("document.querySelector('.balance')", "the wallet")
    at_once = t.balance(other)
    other.click("History")
    noted = t.entries(other)[0]
    t.node.holds.clear()
    t.look(other)
    t.ready(other)
    no_reminder = other.run("document.querySelector('.reminder').hidden")
    other.click("Settings")
    other.click("Backup file")
    remembered = "Last saved to a file on" in other.text()
    third = t.open()
    said.append(choose(third, small))
    third.fill("Password", PASSWORD)
    third.click("Open wallet")
    t.ready(third)
    third.click("History")
    third.wait("document.querySelector('.history li')", "the history")
    day = time.localtime()
    date = f"{day.tm_mday} {time.strftime('%B %Y', day)}"
    check(
        said
        == [
            f"A backup of My wallet, saved on {date}, with everything.",
            f"A backup of My wallet, saved on {date}, with only the keys: the wallet scans the chain again.",
        ]
        and named == "My wallet"
        and not cache_field
        and refused == "This password does not open the wallet."
        and at_once == t.balance(third) == shown(whole)
        and noted == ("Sent", ODD, "−" + shown(3 * COIN))
        and [note for _, note, _ in t.entries(third)] == [""] * len(t.entries(third))
        and no_reminder
        and remembered,
        "in another browser, the page says what a backup holds and opens it with its password: the full one with "
        "balance and notes before a node has said anything, the small one after a scan",
        f"{said} {named!r} {refused!r} {at_once} {noted} {t.entries(third)}",
    )

    # files that are not right
    made = json.loads(full.read_text())
    keys, cache = (base64.b64decode(made[part]) for part in ("keys", "cache"))
    head = {k: v for k, v in made.items() if k not in ("keys", "cache", "sha256")}
    flipped = bytes([keys[0] ^ 1]) + keys[1:]
    damaged = "This backup is damaged: what it holds does not fit its checksum. Use another copy of it."
    cases = {
        "one bit of the keys": (json.dumps(made | {"keys": base64.b64encode(flipped).decode()}), damaged),
        "another name": (json.dumps(made | {"name": "Yours"}), damaged),
        "no base64": (json.dumps(made | {"cache": "?"}), damaged),
        "an unknown kind": (seal(head | {"kind": "some"}, keys, cache).decode(), damaged),
        "a name that is a number": (seal(head | {"name": 5}, keys, cache).decode(), damaged),
        "no format": (json.dumps({part: made[part] for part in made if part != "format"}), damaged),
        "a format that is no number": (json.dumps(made | {"format": True}), damaged),
        "nothing else in it": (json.dumps({"app": "ombre-web-wallet"}), damaged),
        "a newer format": (
            seal(head | {"format": 2}, keys, cache).decode(),
            "A newer version of this page has made this backup.",
        ),
        "another network": (
            seal(head | {"network": "mainnet"}, keys, cache).decode(),
            "This backup is of a wallet of Ombre's mainnet. This page is for the testnet.",
        ),
    }
    folder, wrong = WORK / "bad", {}
    folder.mkdir()
    forget = "document.querySelectorAll('.problem').forEach((e) => { e.textContent = ''; })"
    fourth = t.open()
    fourth.click("Open a backup or wallet files")
    for name, (content, sentence) in cases.items():
        (folder / f"{name}.ombre").write_text(content)
        fourth.choose_file("Keys file or backup file", folder / f"{name}.ombre")
        got = [t.problem(fourth)]
        fourth.run(forget)
        fourth.fill("Password", PASSWORD)
        fourth.click("Open wallet")
        got.append(t.problem(fourth))
        fourth.run(forget)
        if got != [sentence] * 2:
            wrong[name] = got
    (folder / "cut.ombre").write_text(full.read_text()[:-20])  # it was cut off
    fourth.choose_file("Keys file or backup file", folder / "cut.ombre")
    fourth.click("Open wallet")
    cut = fourth.wait(
        "[...document.querySelectorAll('form > fieldset > .problem')].map(e => e.innerText).find(Boolean)", "a refusal"
    )
    check(
        not wrong and cut == "These are not the files of a wallet, or they are damaged.",
        f"{len(cases) + 1} files that are damaged, newer, of another network or cut off are refused, each with its reason",
        f"{wrong} {cut!r}",
    )
    refusals = {}
    for name in cases:
        ran = unpack(folder / f"{name}.ombre", folder / name)
        refusals[name] = (ran.returncode, ran.stderr.split(": ", 1)[-1].strip())
    (folder / "none.ombre").write_bytes(keys)
    ran = unpack(folder / "none.ombre", folder / "none")
    check(
        refusals
        == {
            **dict.fromkeys(
                (
                    *("one bit of the keys", "another name", "no base64", "a name that is a number", "no format"),
                    *("a format that is no number", "nothing else in it"),
                ),
                (1, "it is damaged: what it holds does not fit its checksum"),
            ),
            "an unknown kind": (0, ""),  # it only takes out what is there
            "a newer format": (1, "a newer version of the wallet page has made this backup"),
            "another network": (0, ""),
        }
        and (ran.returncode, ran.stderr.split(": ", 1)[-1].strip()) == (1, "this is not a backup of the wallet page"),
        "bin/unpack_backup.py refuses the same damaged files",
        f"{refusals} {ran.stderr}",
    )

    # one that another program made, of a wallet without a password
    t.wallet.rpc("refresh")
    t.wallet.rpc("store")
    stamp = "2026-12-01T12:00:00.000Z"
    about = {"format": 1, "app": "ombre-web-wallet", "network": "testnet", "name": "Bé's wallet", "kind": "full"}
    files = [(WORK / "wallets" / name).read_bytes() for name in ("b.keys", "b")]
    (folder / "b.ombre").write_bytes(seal(about | {"created": stamp, "exported": stamp}, *files))
    sixth = t.open()
    said = choose(sixth, folder / "b.ombre")
    sixth.click("Open wallet")
    short = sixth.wait(
        "[...document.querySelectorAll('form > fieldset > .problem')].map(e => e.innerText).find(Boolean)", "a refusal"
    )
    sixth.fill("Longer password", PASSWORD)
    sixth.fill("Longer password again", PASSWORD)
    sixth.click("Open wallet")
    t.ready(sixth)
    check(
        said == "A backup of Bé's wallet, saved on 1 December 2026, with everything."
        and "too short to protect a wallet in a browser" in short
        and sixth.run("document.querySelector('h1').textContent") == "Bé's wallet"
        and units_of(t.balance(sixth)) == t.wallet.rpc("get_balance", {"account_index": 0})["balance"],
        "a backup that another program made opens as well; one without a password gets one before the browser stores it",
        f"{said!r} {short!r} {t.balance(sixth)}",
    )

    # a name in letters that run from right to left: whole in the file's name, and it takes nothing along in a sentence
    persian = "\u06a9\u06cc\u0641 \u067e\u0648\u0644 \u06f2"
    sixth.click("Settings")
    sixth.click("Name and password")
    sixth.fill("Name of the wallet", persian)
    sixth.click("Save the name")
    sixth.wait(f"document.querySelector('h1').textContent === {json.dumps(persian)}", "the new name")
    sixth.click("Backup file")
    sixth.click("Save a backup file")
    file = t.download(sixth, "*.ombre")
    sixth.click("Lock")
    sixth.wait_text("Open your wallet")
    sixth.click("Open")
    heading = sixth.wait(
        "document.querySelector('h1').textContent.startsWith('Open ') && document.querySelector('h1').textContent",
        "its name",
    )
    check(
        file.name == persian.replace(" ", "-") + ".ombre"
        and json.loads(file.read_text())["name"] == persian
        and heading == f"Open \u2068{persian}\u2069",
        "a wallet can have a name in any letters, and so has its backup file",
        f"{file.name!r} {heading!r}",
    )
    t.pages.append(sixth)

    # "Not now" ends the reminder for a month
    fifth = t.restored(3)
    shown_first = fifth.run("!document.querySelector('.reminder').hidden")
    fifth.click("Not now")
    fifth.wait("document.querySelector('.reminder').hidden", "no reminder")
    t.reopen(fifth)
    t.ready(fifth)
    hidden = fifth.run("document.querySelector('.reminder').hidden")
    t.browser.worker_script = "(() => { const now = Date.now; Date.now = () => now.call(Date) + 31 * 86_400_000; })()"
    t.reopen(fifth)
    later = fifth.wait("!document.querySelector('.reminder').hidden", "the reminder")
    t.browser.worker_script = ""
    check(
        shown_first and hidden and later,
        "whoever does not want to hear of a backup now is reminded again after a month, not before",
    )
    t.pages += [page, other, third, fourth, fifth]


# ---------------------------------------------------------------- 13: password, name, keys, missing coins
def maintenance(t: Pages) -> None:
    """Password, name, keys, and scanning again"""
    page = t.restored(3, f"{WATCH};{CUT}")
    d = t.record["wallets"][3]
    want = t.expect.wallet("testnet", d["spend_secret"], "0" * 16)
    page.click("Settings")
    page.click("Name and password")
    page.fill("Name of the wallet", "")
    page.click("Save the name")
    nameless = t.problem(page)
    page.fill("Name of the wallet", "For the trip")
    page.click("Save the name")
    page.wait("document.querySelector('h1').textContent === 'For the trip'", "the new name")
    beside = page.run("[...document.querySelectorAll('section [autocomplete=username]')].map(e => e.value)")
    said = {}
    for name, old, new, again in (
        ("wrong", "not the password", SECOND, SECOND),
        ("short", PASSWORD, "short", "short"),
        ("different", PASSWORD, SECOND, SECOND + "!"),
    ):
        page.fill("Password now", old)
        page.fill("New password", new)
        page.fill("New password again", again)
        page.click("Change the password")
        said[name] = t.problem(page)
    page.fill("New password again", SECOND)
    page.click("Change the password")
    page.wait_text("The wallet has its new password.")
    empty = page.run("[...document.querySelectorAll('[type=password]')].every(e => !e.value)")
    page.reload()  # without locking it first: the browser has stored the wallet with the new password by now
    page.wait_text("Open your wallet")
    listed = "For the trip" in page.text()
    page.click("Open")
    page.fill("Password", PASSWORD)
    page.click("Open")
    old = t.problem(page)
    page.fill("Password", SECOND)
    page.click("Open")
    t.ready(page)
    check(
        nameless == "Give the wallet a name."
        and listed
        and said["wrong"] == "This is not the wallet's password."
        and "needs 12 characters" in said["short"]
        and said["different"] == "The two passwords differ."
        and empty
        and beside == ["For the trip"] * 3
        and old == "This password does not open the wallet."
        and t.balance(page) == shown(t.total(3)),
        "the wallet gets another name, also for programs that keep passwords, and another password, and only the new one "
        "opens it from then on; a wrong, a short and a misspelt one are refused",
        f"{nameless!r} {listed} {said} {empty} {beside} {old!r}",
    )

    page.click("Settings")
    page.click("Keys to watch")
    page.fill("Password", PASSWORD)
    page.click("Show the keys")
    refused = t.problem(page)
    page.fill("Password", SECOND)
    page.click("Show the keys")
    page.wait_text("Private view key")
    keys = dict(t.lines(page))
    gone = []
    for away in (lambda: (page.click("History"), page.click("Settings")), lambda: page.click("Keys to watch")):
        away()
        gone.append(page.wait(f"!document.body.textContent.includes({json.dumps(want['view'])})", "the keys gone"))
        if not page.run("[...document.querySelectorAll('details[open]')].some(e => e.innerText.startsWith('Keys'))"):
            page.click("Keys to watch")
        page.fill("Password", SECOND)
        page.click("Show the keys")
        page.wait_text("Private view key")
    page.click("Hide them")
    check(
        refused == "This is not the wallet's password."
        and keys
        == {
            "Address": d["address"],
            "Private view key": want["view"],
            "Public view key": want["public_view"],
            "Public spend key": want["public_spend"],
            "Scan the chain from": "block 0",
        }
        and gone == [True, True]
        and d["spend_secret"] not in json.dumps(keys),
        "the keys that show the wallet's payments to others are the right ones; they come with the password only, never "
        "with the key that spends, and are gone when somebody has been elsewhere",
        f"{refused!r} {keys} {gone}",
    )

    # spent or not: the node is asked only when somebody wants that
    b_address = t.wallet.rpc("create_address", {"account_index": 0})["address"]
    page.click("Receive")
    page.fill("What is the new address for?", "the baker")
    page.click("Make another address")
    page.wait_text("the baker")
    lines = t.pay(page, b_address, 9 * COIN)
    fee = units_of(lines["Fee"])
    t.send(page, 9 * COIN)
    page.click("Settings")
    page.click("Missing coins")
    page.click("Ask what is spent")
    waiting = t.problem(page)
    # the node forgets the payment, and nine minutes pass: it got lost, and its coins are free again
    page.click("History")
    before = t.entries(page)[0]
    t.daemon.rpc("flush_txpool", {})
    t.look(page)
    time.sleep(1)
    early = "did not go through" in page.text()
    page.run_in_worker("(() => { const now = Date.now.bind(Date); Date.now = () => now() + 540_000; })()")
    for _ in range(40):
        t.look(page)
        time.sleep(0.5)
        if "It did not go through; the coins are still in the wallet." in page.text():
            break
    free = [t.balance(page), page.run("document.querySelector('.balance + p').textContent")]
    check(
        before[0] == "Sent" and not early and free == [shown(t.total(3)), ""],
        "a payment that the network lost is given up after nine minutes, without a new block, and its coins can be spent",
        f"{before} {early} {free} {page.text()[:900]!r}",
    )
    page.click("Send")
    page.click("Start a new payment")
    fee = units_of(t.pay(page, b_address, 9 * COIN)["Fee"])
    t.send(page, 9 * COIN)
    page.click("Settings")
    t.mine(1, page)
    asked = [t.node.asked.count(("POST", "/is_key_image_spent"))]
    page.click("Ask what is spent")
    page.wait_text("The wallet had it right: nothing changed.")
    asked.append(t.node.asked.count(("POST", "/is_key_image_spent")))
    whole = t.total(3) - 9 * COIN - fee
    check(
        waiting.startswith("A payment is still on its way.") and asked == [0, 1] and t.balance(page) == shown(whole),
        "a node is asked what is spent only when somebody wants that, and not while a payment is on its way",
        f"{waiting!r} {asked} {t.balance(page)}",
    )

    # the chain again: from its last blocks, and from the first one
    page.click("History")
    page.click("Sent")
    page.fill("Note", "bread")
    page.click("Save the note")
    page.wait_text("bread")
    t.mine(5, page)
    lost = [entry[2] for entry in t.entries(page)]
    before = [[entry for entry in t.entries(page) if entry[2] != shown(9 * COIN)], t.lines(page)]
    page.click("Settings")
    said = {}
    for typed in ("", "x", "999999"):
        page.fill("From block", typed)
        page.click("Scan the chain again")
        said[typed] = t.problem(page)
    late = str(t.daemon.height() - 2)
    page.fill("From block", late)
    page.click("Scan the chain again")
    page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(0))}", "an empty wallet")
    t.ready(page)
    page.click("History")
    page.click("Settings")
    noted = t.value(page, "From block")
    page.fill("From block", "0")
    page.run("window.__cut = 'rescanChain'")
    page.click("Scan the chain again")
    page.wait_text("The wallet scans the chain again.")
    page.reload()
    page.wait_text("Open your wallet")
    t.unlock(page, SECOND)
    page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(whole))}", "the balance")
    t.ready(page)
    page.click("History")
    page.click("Sent")
    after = [t.entries(page), t.lines(page)]
    page.click("Receive")
    check(
        lost[1] == shown(9 * COIN),
        "in the history, the payment that got lost stands where its time puts it, below the one that came after it",
        str(lost),
    )
    check(
        said[""] == said["x"] == "Enter the number of a block, such as 12000."
        and said["999999"].startswith("The chain has")
        and noted == late
        and after == before
        and ("To", b_address) in before[1]
        and before[0][0] == ("Sent", "bread", "−" + shown(9 * COIN))
        and "the baker" in page.text(),
        "scanned again from one of the last blocks, the wallet finds nothing; from the first block, also if the page is "
        "loaded again in the middle, it has its balance and its history, and still knows whom it paid, notes and names",
        f"{said} {noted} {before} -> {after}",
    )
    t.pages.append(page)


# ---------------------------------------------------------------- 14: on a phone
def misfits(page) -> list:
    """The width of the page and of its window, what stands out of a phone's screen, and fields that are too narrow to read
    what one types; nothing if all is well."""
    out = page.run("""(() => {
      const page = document.documentElement;
      const out = [...document.querySelectorAll("#page *")].filter((e) => {
        const box = e.getBoundingClientRect();
        const narrow = e.matches("textarea, select, input:not([type=radio], [type=checkbox])") && box.width < 100;
        return box.width && (box.right > 360.5 || box.left < -0.5 || narrow) && !e.closest(".unseen")
          && getComputedStyle(e).visibility !== "hidden";
      }).map((e) => `${e.tagName}.${e.className} ${e.textContent.slice(0, 30)}`);
      return [page.scrollWidth, innerWidth, ...out.slice(0, 3)];
    })()""")
    return out if out[0] > 360 or len(out) > 2 or out[1] != 360 else []


def phone(t: Pages) -> None:
    """The page on a phone"""
    page = t.open(WATCH)
    manifest = page.send("Page.getAppManifest")
    errors = page.send("Page.getInstallabilityErrors")["installabilityErrors"]
    check(
        manifest["url"] == t.server.url + "/manifest.webmanifest"
        and not manifest["errors"]
        and {error["errorId"] for error in errors} <= {"in-incognito"},  # as this check's pages are
        "the browser reads the manifest without a complaint and can install the page",
        f"{manifest.get('errors')} {errors}",
    )
    page.send(
        "Emulation.setDeviceMetricsOverride", {"width": 360, "height": 740, "deviceScaleFactor": 2, "mobile": True}
    )
    wide = {}

    def fits(name: str) -> None:
        if out := misfits(page):
            wide[name] = out

    fits("start")
    page.click("Settings")
    for name in ("Preferences", "Nodes"):
        page.click(name)
    page.click("Reset the settings")
    t.settled(page)
    fits("settings of the page")
    page.click("Back")
    page.click("Open a backup or wallet files")
    fits("files")
    page.click("Back")
    page.click("Create a new wallet")
    fits("a new wallet")
    page.click("Back")
    t.restore(page, t.words(1))
    t.ready(page)
    page.fill("What is the new address for?", "a name as long as a name can be, for somebody with a long one")
    page.click("Make another address")
    page.wait("document.querySelector('.codes li')", "the address")
    for name in ("Ask for an amount", "QR code", "Address with a payment ID", "Make the address"):
        page.click(name)
    page.wait_text("Payment ID ")
    fits("receive")
    page.click("Settings")
    parts = ("The 25 words", "Backup file", "Files for ombre-wallet-cli", "Accounts", "Name and password")
    parts += ("Keys to watch", "Missing coins", "Nodes", "Preferences", "Remove this wallet")
    for name in parts:
        page.click(name)
    page.fill("Name of the new account", "an account with quite a long name here")
    page.click("Add an account")
    page.wait_text("All 2 accounts together")
    t.settled(page)
    fits("settings")
    page.run("document.querySelectorAll('section details[open]').forEach((e) => { e.open = false; })")
    page.click("Keys to watch")
    page.fill("Password", PASSWORD)
    page.click("Show the keys")
    page.wait_text("Private view key")
    page.click("The 25 words")
    page.fill("Password", PASSWORD)
    page.click("Show the 25 words")
    page.wait_text("Hide them")
    fits("words and keys")
    page.click("Send")
    page.click("More options")
    page.click("Add another receiver")
    fits("send")
    page.click("Remove this receiver")
    t.choose(page, "Pay into an account", "an account")
    page.fill("Amount in OMB", "1234.123456789")
    page.fill("Note", "a note with a verylongwordthatdoesnotfitintothewidthofaphonesscreenwithoutbeingbroken")
    t.review(page)
    fits("a payment to check")
    t.send(page, 1_234_123_456_789)
    fits("sent")
    page.click("History")
    page.click("Sent to")
    page.click("Search and export")
    fits("history")
    page.click("Send")
    page.click("Start a new payment")
    page.run(BLIND)
    page.click("Scan a QR code")
    page.wait("document.querySelector('video')", "the camera")
    fits("camera")
    page.click("Stop the camera")
    page.run("""(() => { // all the OMB that there will ever be
      const [balance, one] = [".balance .rest", ".balance .group"].map((what) => document.querySelector(what));
      document.querySelectorAll(".balance .group").forEach((group) => { if (group !== one) group.remove(); });
      one.textContent = "1";
      for (let i = 0; i < 3; i++) one.after(Object.assign(one.cloneNode(), { textContent: "000" }));
      balance.textContent = ".000000000"; })()""")
    fits("the largest balance")
    page.click("Settings")
    page.click("Name and password")
    page.fill("Name of the wallet", "Averylongnamewithoutanyspacesinitatallxx")
    page.click("Save the name")
    page.wait_text("Averylongname")
    page.click("Lock")
    page.wait_text("Open your wallet")
    fits("a long name")
    check(not wide, "every part of the page fits a screen that is 360 pixels wide", str(wide))
    t.mine(1, None)
    t.pages.append(page)


# ---------------------------------------------------------------- 15: who is asked, and what the headers stop
def defences(t: Pages) -> None:
    """Who is asked, and what the headers stop"""
    asked = {
        re.match(r"\w+://[^/]*", r["url"])[0]
        for page in t.pages
        for r in page.requests
        if not r["url"].startswith(("data:", "blob:"))
    }
    check(
        asked <= {t.server.url, *t.origins, *t.others} and sum(len(page.requests) for page in t.pages) > 50,
        f"in {sum(len(p.requests) for p in t.pages)} requests the page and its workers asked only the site, its nodes and "
        "those that were added",
        str(asked - {t.server.url, *t.origins, *t.others}),
    )
    noise = re.compile(
        r"net::ERR_CONNECTION_REFUSED|net::ERR_ABORTED|/probe\b|status of 404 .*/assets/reader\."
    )  # a node that is not there; own_nodes(); addresses()
    odd = [line for page in t.pages for line in page.console if not noise.search(line)]
    broken = [v for page in t.pages for v in page.violations if "/probe" not in v]
    check(
        not odd and not broken,
        "no error, warning or message in the console, and nothing that the headers had to stop",
        str((odd + broken)[:6]),
    )


PARTS = [library_links, settings, own_nodes, silent_nodes, lock_times, addresses, sending, history, accounts, backups]
PARTS += [maintenance, phone, defences]


def page_checks(args, record: dict, expect, parts: list) -> None:
    """Runs `parts` with the programs, a site and a browser that has a camera."""
    browser_name = args.browser or next((b for b in c45.BROWSERS if shutil.which(b)), None)
    if not check(
        browser_name is not None and shutil.which(browser_name) is not None,
        "a Chromium for the page (Debian: apt install chromium)",
        f"none of {c45.BROWSERS}",
    ):
        return
    port = tn.free_port()
    data = tn.copy_chain(Path(args.chain), WORK)
    b = record["wallets"][1]
    film = (b["address"], "12345678.123456789", "Zoë & co")
    text = f"ombre:{film[0]}?tx_amount={film[1]}&tx_description=Zo%C3%AB%20%26%20co"
    camera_film(args, WORK / "camera.y4m", text)
    camera = (
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        f"--use-file-for-fake-video-capture={(WORK / 'camera.y4m').resolve()}",
    )
    with (
        tn.Daemon(args.ombre_bin, data, WORK / "logs", cors_origin=f"http://127.0.0.1:{port}") as daemon,
        tn.Wallet(args.ombre_bin, WORK, daemon) as wallet,
    ):
        daemon.mine(max(0, c45.UNLOCK_HEIGHT - daemon.height()), record["burn_address"])
        c46.from_keys(wallet, "b", b)
        live, node, live_server = serve(c46.Node, daemon_url=daemon.restricted_url)
        origins = [live, f"http://127.0.0.1:{tn.free_port()}"]  # nobody listens on the second one
        site = {"network": "testnet", "site": f"http://127.0.0.1:{port}", "nodes": origins, "explorer": ""}
        made = ss.make_site(args.node, WORK / "site", site)
        if not check(
            made.returncode == 0, "bin/make_site.mjs makes a site for this computer", made.stdout + made.stderr
        ):
            return
        with (
            ss.SiteServer(WORK / "site", port) as server,
            br.Browser(browser_name, WORK / "browser", args.dark, camera) as browser,
        ):
            say(f"{browser.version}")
            t = Pages(args, record, expect, daemon, wallet, browser, server, node)
            t.live, t.origins, t.others, t.pages, t.film = live_server, origins, [], [], film
            t.genesis = daemon.rpc("on_get_block_hash", [0])
            t.expect_sub = lambda key, account, index: next(
                s[2] for s in expect.wallet("testnet", key, "0" * 16)["subaddresses"] if s[:2] == [account, index]
            )
            for part in parts:
                if args.only and part.__name__ not in args.only:
                    continue
                say((part.__doc__ or part.__name__.replace("_", " ")).splitlines()[0])
                with Section(part.__name__):
                    part(t)
                for page in t.pages:
                    page.close()
                browser.worker_script = ""
        live_server.shutdown()
        live_server.server_close()


def begin(about: str) -> argparse.Namespace:
    """The options of a check, once what it needs is there, and an empty folder for it (WORK)."""
    p = argparse.ArgumentParser(description=about)
    p.add_argument("--ombre", required=True, help="Ombre's source folder, with its programs in build/release/bin")
    p.add_argument("--ombre-bin", help="Ombre's programs (default <Ombre source>/build/release/bin)")
    p.add_argument("--chain", default=str(tn.CHAIN), help=f"the test chain (default {tn.CHAIN})")
    p.add_argument("--node", default="node", help="Node.js 20 or newer (default: node on PATH)")
    p.add_argument("--browser", help=f"Chromium or Chrome (default: the first of {', '.join(c45.BROWSERS)} on PATH)")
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
    if not Path("build/site-parts/reader.js").is_file():
        sys.exit("build/site-parts is not built, or by an older commit: run bin/build_all.sh first.")
    if not (Path(args.chain) / "chain.json").is_file():
        sys.exit(f"The test chain is not built in {args.chain}: run tests/ombre/run-tests.py chain first.")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    return args


def run(args, alone: list, parts: list) -> int:
    """Runs what needs no browser and then the parts that do, and says what came of it."""
    for part in alone:
        if not args.only or part.__name__ in args.only:
            with Section(part.__name__):
                part(args)
    with Section("page_checks"):
        record = json.loads((Path(args.chain) / "chain.json").read_text())
        page_checks(args, record, c45.Expect(args.ombre), parts)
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


def main() -> int:
    about = "Commit 4.7 check: what the wallet page can do besides, in a real browser against a private testnet."
    return run(begin(about), [bundles, site_files, qr_codes], PARTS)


if __name__ == "__main__":
    sys.exit(main())
