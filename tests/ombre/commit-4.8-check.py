#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Commit 4.8 check: wallets that people make from keys, wallets that can only watch, and proofs and signatures.
# Standard library only.
#
# It needs what the 4.7 check needs and works as that one does, with its programs (tests/ombre/commit-4.7-check.py): a
# copy of the test chain, ombred, ombre-wallet-rpc, and a headless Chromium that a person's clicks and keys go to.
# ombre-wallet-cli writes and reads the files that a wallet which can only watch needs. It checks:
#   1  the texts in which people hand each other proofs, also when a mail program has broken their lines
#   2  bin/unpack_backup.py refuses backups in a format that there never was
#   3  whole wallets from their keys: with 25 words, without them (from utils/ombre/legacy.py), and with a single key;
#      what is typed wrongly is said at its field; wallets that commit 4.7 stored
#   4  wallets that can only watch, from the address and the view key, and from files of this page and of Ombre's other
#      wallets: what they show, what they do not have, and that no way leads to a wallet whose view key can spend
#   5  key images: with them, a watching wallet shows what the whole one shows, account by account, and so says
#      ombre-wallet-cli of the page's own file; backups; wrong files change nothing; a wallet that is never online
#   6  proofs of payments, of who paid, and transaction keys: made in the page and checked by ombre-wallet-rpc, made
#      there and checked in the page; wrong ones, forgeable ones, and payments that the node or the wallet does not know.
#      Since commit 4.9: no proof of what a wallet has paid to itself
#   7  proofs of what a wallet has, also with more coins than a public node tells of at once. Since commit 4.10: also
#      while a payment waits for its block
#   8  signed messages
#   9  a wallet program that breaks: the page says so, and the wallet opens again as it was stored
#  10  the camera: a scan that was stopped takes nothing away from the next one
#  11  the new parts on a screen of 360 pixels, with fields that are wide enough
#  12  nobody else is asked, the console stays empty, and the headers had nothing to stop
#
# Run from the web wallet's source folder, after the chain is built (the runner does both):
#   python3.15 tests/ombre/commit-4.8-check.py --ombre <Ombre source folder>
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This check needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import importlib.util, json, re, shutil, subprocess, textwrap, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("commit_4_7_check", HERE / "commit-4.7-check.py")
c47 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c47)
c46, tn, br, Pages = c47.c46, c47.tn, c47.br, c47.Pages
check, COIN, PASSWORD, WATCH = c47.check, c47.COIN, c47.PASSWORD, c47.WATCH
omb, shown, units_of = c47.omb, c47.shown, c47.units_of
WORK = c47.WORK = Path("build/check-4.8")

# throwaway seeds of legacy Ombre's wallet, from commit 3.12b's check in Ombre's sources: a wallet with a long address,
# and one with a short address, which has a single key
LONG = "testing rogue faxed injury bounced sword eclipse album inundate ahead nutshell delayed gopher kisses"
SHORT = "hashing snug myriad lunar assorted voice ecstatic hesitate justice womanly adapt gigantic anchor hoisting"
SINGLE = (
    "This wallet has a single key, so whoever could watch it with that key could also spend its coins. Restore it from "
    "its keys instead (More ways), with this key in both places."
)


# ---------------------------------------------------------------- 1: texts to hand on
def evidence(args) -> None:
    script = """
      const ts = require("typescript"), fs = require("fs");
      const options = { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 };
      const code = ts.transpileModule(fs.readFileSync("site/src/evidence.ts", "utf8"), { compilerOptions: options });
      const made = {}, { write, read, sort } = JSON.parse(fs.readFileSync(0, "utf8"));
      new Function("exports", code.outputText)(made);
      process.stdout.write(JSON.stringify({
        write: write.map((one) => made.writeEvidence(one)),
        read: read.map((text) => made.readEvidence(text) ?? null),
        sort: sort.map((proof) => made.sortOf(proof) ?? (made.isForgeable(proof) ? "forgeable" : "")),
      }));"""

    def ask(write=(), read=(), sort=()) -> dict:
        order = json.dumps({"write": write, "read": read, "sort": sort})
        ran = subprocess.run([args.node, "-e", script], input=order, capture_output=True, text=True, check=True)
        return json.loads(ran.stdout)

    hash_, address = (
        "5c" * 32,
        "FN52hUK3HrGZtUt4zZMPGBbYHWUkXzt8EVYhqkfBvdYtZQpYGa5hD3L9dyEeM8ZruyYJj61PcxRhHh23XaCW4BF71sH",
    )
    odd = "Address: of mine\nMessage: hello, Zoë 🌱\n\n  Proof: none"  # a text may say anything
    given = [
        {"transaction": hash_, "address": address, "proof": "OutProofV2" + "x" * 300, "message": odd},
        {"transaction": hash_, "address": address, "proof": "ab" * 32 + "cd" * 32},
        {"transaction": hash_, "proof": "SpendProofV1" + "y" * 900, "message": "one line"},
        {"address": address, "proof": "ReserveProofV2" + "z" * 200, "message": ""},
        {"address": address, "proof": "SigV2" + "w" * 90, "message": odd},
    ]
    texts = ask(write=given)["write"]
    names = [
        [line.split(":")[0] for line in text.splitlines() if re.match(r"[A-Z][a-z ]+: ", line)][:3] for text in texts
    ]
    # a mail program breaks lines where it likes, may indent them, and keeps nothing apart from the text's own lines
    broken = []
    for text, one in zip(texts, given):
        head, found, message = text.partition("\nMessage: ")
        broken.append("Hello,\n\n" + re.sub(r"(\S{40})", r"\1\n  ", head) + (found + message if found else ""))
    whole = [{part: value for part, value in one.items() if value} for one in given]
    others = ["OutProofV2abc", address, "", f"SigV2abc\nAddress: {address}\nMessage: x", "proof:\nOutProofV2abc\n"]
    back = ask(read=[*texts, *broken, *(text.replace("\n", "\r\n") for text in texts[:4]), *others])["read"]
    check(
        names
        == [
            ["Transaction", "Address", "Proof"],
            ["Transaction", "Address", "Transaction key"],
            ["Transaction", "Proof", "Message"],
            ["Address", "Proof"],
            ["Address", "Signature", "Message"],
        ]
        and back[:10] == [*whole, *whole]
        and [one["proof"] for one in back[10:14]] == [one["proof"] for one in whole[:4]]
        and back[14:]
        == [None, None, None, {"proof": "SigV2abc", "address": address, "message": "x"}, {"proof": "OutProofV2abc"}],
        "a proof and what it is about go into one text and come out of it again, also when its lines were broken on the "
        "way; the message keeps its lines, whatever they say",
        f"{names} {[one for one in zip(back, whole + whole) if one[0] != one[1]][:2]} {back[10:]}",
    )
    sorts = {
        **{"OutProofV2abc": "payment", "InProofV2abc": "payment", "SpendProofV1abc": "spend"},
        **{"ReserveProofV2abc": "reserve", "SigV1abc": "signature", "SigV2abc": "signature"},
        **{"0123456789abcdefABCDEF0123456789" * 2: "key", "ab" * 96: "key", " \n" + "ab" * 32 + "\n": "key"},
        **{"OutProofV1abc": "forgeable", "InProofV1abc": "forgeable", " ReserveProofV1abc": "forgeable"},
        **{"ab" * 31: "", "ab" * 33: "", "xy" * 32: "", address: "", "OutProofV3abc": "", "": ""},
        "SpendProofV1": "",  # wallet2 found this one right for every mined transaction, until core commit 3.17
    }
    found = ask(sort=list(sorts))["sort"]
    check(
        found == list(sorts.values()),
        "the page knows every sort of proof by its beginning, and those of the first version that can be forged",
        str(dict(zip(sorts, found))),
    )


# ---------------------------------------------------------------- 2: backups in a format that there never was
def old_backups(args) -> None:
    about = {"app": "ombre-web-wallet", "network": "testnet", "name": "x", "kind": "keys"}
    stamp = "2026-12-01T12:00:00.000Z"
    folder, came = WORK / "formats", {}
    folder.mkdir()
    for number in (1, 0, -1):
        file = folder / f"format {number}.ombre"
        file.write_bytes(c47.seal({"format": number, **about, "created": stamp, "exported": stamp}, b"keys", b""))
        out = folder / f"out {number}"
        ran = subprocess.run([sys.executable, "bin/unpack_backup.py", file, out], capture_output=True, text=True)
        came[number] = (
            ran.returncode,
            ran.stderr.split(": ", 1)[-1].strip(),
            out.is_dir() and len(list(out.iterdir())),
        )
    damaged = "it is damaged: what it holds does not fit its checksum"
    check(
        came[1][:2] == (0, "")
        and came[1][2]
        and all(came[number] in ((1, damaged, 0), (1, damaged, False)) for number in (0, -1)),
        "bin/unpack_backup.py refuses a backup of format 0 or -1, as the page does, although its checksum is right",
        str(came),
    )


# ---------------------------------------------------------------- the page
def way(page, name: str) -> None:
    """From the start screen to one of the ways that are folded away."""
    page.click("More ways")
    page.click(name)


def fill_keys(page, address: str, spend: str | None, view: str, password: str = PASSWORD) -> None:
    """Fills in the form for a wallet from its keys; `spend` is None in the one for a wallet that can only watch."""
    typed = {"Address": address, "Private spend key": spend, "Private view key": view}
    for label, value in typed.items():
        if value is not None:
            page.fill(label, value)
    page.fill("Password", password)
    page.fill("Password again", password)


def complaint(page) -> tuple[str, str]:
    """The field that the page complains of, which has to have the focus, and what it says there."""
    return tuple(
        page.wait(
            """(() => {
              const e = [...document.querySelectorAll(".field")].find(
                (e) => e.checkVisibility() && e.querySelector(".problem").textContent);
              return e && [e.contains(document.activeElement) ? e.querySelector("label").innerText : "not in focus",
                e.querySelector(".problem").innerText];
            })()""",
            "a field that the page complains of",
        )
    )


def above_button(page) -> str:
    """What is wrong with a form as a whole."""
    return page.wait(
        "[...document.querySelectorAll('form > fieldset > .problem')].filter(e => e.checkVisibility())"
        ".map(e => e.innerText).find(Boolean)",
        "a refusal",
    )


def parts_of_settings(page) -> list[str]:
    """The names of the wallet's settings."""
    return page.run(
        "[...document.querySelectorAll('section > div > .fold > summary > span:first-child')].map(e => e.textContent)"
    )


def settings(page, *names: str) -> None:
    """Goes to the wallet's settings and opens these parts of them; those that are open already stay so."""
    page.click("Settings")
    for name in names:
        if not page.run(f"__find('button', {json.dumps(name)}).closest('details').open"):
            page.click(name)


def tabs(page) -> list[str]:
    return page.run("[...document.querySelectorAll('nav button')].map(e => e.textContent)")


def badge(page) -> str:
    return page.run(
        "[...document.querySelectorAll('.badge')].filter(e => e.checkVisibility()).map(e => e.innerText).join()"
    )


def with_copy_button(page) -> list[str]:
    """The names in the page's lists that have a button which copies what stands there."""
    return page.run(
        "[...document.querySelectorAll('section dl > div')].filter(e => e.checkVisibility() && e.querySelector('button'))"
        ".map(e => e.querySelector('dt').textContent)"
    )


def legacy_keys(t: Pages, seed: str) -> dict:
    """The keys that Ombre's utils/ombre/legacy.py makes of a seed of the old Ombre."""
    program = [
        sys.executable,
        str(t.args.ombre / "utils" / "ombre" / "legacy.py"),
        "seed",
        "--json",
        "--network",
        "testnet",
    ]
    made = json.loads(subprocess.run(program, input=seed, capture_output=True, text=True, check=True).stdout)
    return {"address": made["ombre_address"], "spend": made["spend_key"], "view": made["view_key"]}


def balance_of(wallet: tn.Wallet, account: int = 0) -> int:
    wallet.rpc("refresh")
    return wallet.rpc("get_balance", {"account_index": account})["balance"]


def pay(t: Pages, page, address: str, units: int) -> str:
    """Pays somebody, and returns the transaction."""
    page.click("Send")
    if page.run("Boolean(__find('button', 'Start a new payment'))"):
        page.click("Start a new payment")
    page.fill("To", address)
    page.fill("Amount in OMB", omb(units))
    t.review(page)
    return t.send(page, units)


# ---------------------------------------------------------------- 3: whole wallets from their keys
def whole_wallets(t: Pages) -> None:
    """Wallets from their private keys"""
    a, b = t.record["wallets"][0], t.record["wallets"][1]
    spend, view = a["spend_secret"], a["view_secret"]
    page = t.open(WATCH)
    way(page, "Restore a wallet from its keys")
    fill_keys(page, "", "", "")
    not_ours = "This is not an address of Ombre's testnet. Copy the whole address again."
    digits = "A private key has 64 characters, each one of 0 to 9 and a to f."
    not_its = "does not belong to this address. Compare both; it must be the wallet's main address."
    mainnet = t.expect.wallet("mainnet", spend, "0" * 16)["primary"]
    cases = [
        (("", spend, view), "Address", "Enter the wallet's address."),
        ((a["address"], "", view), "Private spend key", "Enter the private spend key."),
        ((a["address"], spend, ""), "Private view key", "Enter the private view key."),
        ((mainnet, spend, view), "Address", not_ours),
        ((a["address"][:-1], spend, view), "Address", not_ours),
        ((a["address"], spend[:-1], view), "Private spend key", digits),
        ((a["address"], spend, "g" + view[1:]), "Private view key", digits),
        (
            (a["address"], "f" * 64, view),
            "Private spend key",
            "No wallet can have this private spend key. Compare it again.",
        ),
        (
            (a["address"], spend, "f" * 64),
            "Private view key",
            "No wallet can have this private view key. Compare it again.",
        ),
        ((a["address"], b["spend_secret"], view), "Private spend key", f"This private spend key {not_its}"),
        ((a["address"], spend, b["view_secret"]), "Private view key", f"This private view key {not_its}"),
        ((a["address"], view, spend), "Private spend key", f"This private spend key {not_its}"),
        ((t.expect_sub(spend, 0, 1), spend, view), "Private spend key", f"This private spend key {not_its}"),
    ]
    wrong = []
    for typed, *said in cases:
        for label, value in zip(("Address", "Private spend key", "Private view key"), typed):
            page.fill(label, value)
        page.click("Restore wallet")
        if (got := list(complaint(page))) != said:
            wrong.append((said, got))
    check(
        not wrong,
        f"{len(cases)} addresses and keys that are missing, damaged, of another network or of another wallet are refused, "
        "each one at its field",
        str(wrong),
    )

    # as people copy them: with spaces, in capitals, over several lines
    page.fill("Address", "\n".join(textwrap.wrap(a["address"], 32)))
    page.fill("Private spend key", " ".join(textwrap.wrap(spend.upper(), 8)))
    page.fill("Private view key", f" {view}\n")
    page.click("Restore wallet")
    t.ready(page)
    page.click("Settings")
    listed = parts_of_settings(page)
    page.click("The 25 words")
    page.fill("Password", PASSWORD)
    page.click("Show the 25 words")
    page.wait("document.querySelector('.words li')", "the words")
    words = page.run("[...document.querySelectorAll('.words li')].map(e => e.innerText).join(' ')")
    check(
        t.balance(page) == shown(t.total(0)) and words == t.words(0) and listed[0] == "The 25 words",
        "a wallet from its address and both keys has its coins, and shows the 25 words that these keys have",
        f"{t.balance(page)} {listed} {words == t.words(0)}",
    )
    t.pages.append(page)

    # the files of one that ombre-wallet-rpc made from its keys, which says in no way in which language its words are
    t.wallet.rpc("store")
    rpcs = t.open()
    rpcs.click("Open a backup or wallet files")
    rpcs.choose_file("Keys file or backup file", WORK / "wallets" / "b.keys")
    rpcs.click("Open wallet")
    above_button(rpcs)  # it has no password, so the page wants one for its own copy
    rpcs.fill("Longer password", PASSWORD)
    rpcs.fill("Longer password again", PASSWORD)
    rpcs.click("Open wallet")
    t.ready(rpcs)
    settings(rpcs, "The 25 words")
    rpcs.fill("Password", PASSWORD)
    rpcs.click("Show the 25 words")
    rpcs.wait("document.querySelector('.words li')", "the words")
    words = rpcs.run("[...document.querySelectorAll('.words li')].map(e => e.innerText).join(' ')")
    check(
        words == t.words(1),
        "a wallet that ombre-wallet-rpc made from its keys shows its 25 words in the page",
        words,
    )
    t.pages.append(rpcs)

    # wallets of the old Ombre, which have no 25 words
    long, short = legacy_keys(t, LONG), legacy_keys(t, SHORT)
    order = [{"amount": 40 * COIN, "address": long["address"]}, {"amount": 25 * COIN, "address": short["address"]}]
    t.wallet.rpc("transfer", {"destinations": order})
    since = t.daemon.height()
    t.mine(11)
    page = t.open(WATCH)
    page.click("Restore a wallet from its 25 words")
    page.fill("The 25 words", LONG)
    page.fill("Password", PASSWORD)
    page.fill("Password again", PASSWORD)
    page.click("Restore wallet")
    hint = above_button(page)
    page.click("Back")
    way(page, "Restore a wallet from its keys")
    fill_keys(page, long["address"], long["spend"], long["view"])
    page.tick("a block")
    page.fill("Block", f"{since:,}")
    page.click("Restore wallet")
    t.ready(page)
    page.click("Settings")
    listed = parts_of_settings(page)
    page.click("The private keys")
    page.fill("Password", "not this one")
    page.click("Show the private keys")
    refused = t.problem(page)
    page.fill("Password", PASSWORD)
    page.click("Show the private keys")
    page.wait_text("Hide them")
    seen, copies = dict(t.lines(page)), with_copy_button(page)
    hides = lambda: page.wait(
        f"![{json.dumps(long['spend'])}, {json.dumps(long['view'])}].some(key => document.body.textContent.includes(key))",
        "no keys any more",
        10,
    )
    page.click("Hide them")
    hides()
    for away in (("The private keys",), ("History", "Settings")):  # folded away, or left for another part
        page.fill("Password", PASSWORD)
        page.click("Show the private keys")
        page.wait_text("Hide them")
        for name in away:
            page.click(name)
        hides()
        page.run("document.querySelector('.fold').open = true")
    check(
        hint.startswith("A wallet has 25 words. These are 14. Wallets of the old Ombre could have so many: legacy.py")
        and t.balance(page) == shown(40 * COIN)
        and listed[0] == "The private keys"
        and "The 25 words" not in listed
        and refused == "This is not the wallet's password."
        and seen
        == {
            "Address": long["address"],
            "Private spend key": long["spend"],
            "Private view key": long["view"],
            "Scan the chain from": f"block {since:,}",
        }
        and copies == ["Address", "Private view key"],
        "the 14 words of an old wallet lead to its keys, by legacy.py, and these to its coins; it has no 25 words, and "
        "shows its two private keys for the password, until somebody leaves them; no button copies the one that can spend",
        f"{hint!r} {t.balance(page)} {listed} {refused!r} {seen} {copies}",
    )
    before = balance_of(t.wallet)
    pay(t, page, b["address"], 3 * COIN)
    t.mine(1, page)
    came = balance_of(t.wallet) - before

    # what stands in the start screens about its keys, and a wallet that commit 4.7 stored, which did not write down what
    # it is made of
    page.click("Lock")
    page.wait_text("Open your wallet")
    kinds = lambda: page.run(f"({c46.READ_STORE}).then(found => found.wallets.map(one => one.kind ?? ''))")
    stored = kinds()
    page.click("Open")
    page.click("I have lost the password")
    lost = page.text()
    page.click("Remove this copy")
    page.wait_text("Remove My wallet from this browser")
    remove = page.text()
    page.click("Keep it")
    page.click("Open")
    page.click("I have lost the password")
    page.click("Restore from the keys")
    page.wait("document.querySelector('h1').textContent === 'Restore a wallet from its keys'", "the way to restore it")
    page.run("""(async () => {
      const done = (request) => new Promise((resolve, reject) => {
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      const database = await done(indexedDB.open("ombre-wallet", 1));
      const wallets = database.transaction("wallets", "readwrite").objectStore("wallets");
      for (const { kind, ...rest } of await done(wallets.getAll())) await done(wallets.put(rest));
      database.close();
    })()""")
    page.reload()
    page.wait_text("Open your wallet")
    older = kinds()
    t.unlock(page)
    t.ready(page)
    page.click("Settings")
    listed = parts_of_settings(page)
    page.click("Lock")
    page.wait_text("Open your wallet")
    check(
        came == 3 * COIN
        and stored == kinds() == ["keys"]
        and older == [""]
        and listed[0] == "The private keys"
        and "Restore the wallet from its keys, with a new password" in lost
        and "only the keys or a backup file can reach them" in remove
        and "I have the keys of this wallet" in remove,
        "it can pay; the start screens speak of its keys, not of 25 words; one that commit 4.7 stored is known for what "
        "it is as soon as it is opened",
        f"{came} {stored} {older} {kinds()} {listed} {lost[-300:]!r} {remove[-300:]!r}",
    )
    t.pages.append(page)

    # one key for both
    page = t.open(WATCH)
    way(page, "Watch a wallet that this device")
    fill_keys(page, short["address"], None, short["view"])
    page.click("Watch wallet")
    no_watcher = complaint(page)
    page.click("Back")
    way(page, "Restore a wallet from its keys")
    fill_keys(page, short["address"], short["spend"], short["view"])
    page.click("Restore wallet")
    t.ready(page)
    whole = t.balance(page)
    settings(page, "Keys to watch the wallet with")
    text = page.text()
    offers = [name for name in ("Show the keys", "Save a watch-only copy", "Save the key images") if name in text]
    page.click("The private keys")
    page.fill("Password", PASSWORD)
    page.click("Show the private keys")
    page.wait_text("Hide them")
    copies, says = with_copy_button(page), "a single key, which is both private keys. Whoever has it can" in page.text()
    before = balance_of(t.wallet)
    pay(t, page, b["address"], 2 * COIN)
    t.mine(1, page)
    came = balance_of(t.wallet) - before
    t.wallet.rpc("store")
    with tn.Wallet(t.args.ombre_bin, WORK / "native", t.daemon) as native:
        about = {"address": short["address"], "viewkey": short["view"], "password": PASSWORD, "restore_height": since}
        native.rpc("generate_from_keys", {"filename": "short", **about})
    other = t.open()
    other.click("Open a backup or wallet files")
    other.choose_file("Keys file or backup file", WORK / "native" / "wallets" / "short.keys")
    other.fill("Password", PASSWORD)
    other.click("Open wallet")
    no_file = above_button(other)
    check(
        no_watcher == ("Private view key", SINGLE)
        and whole == shown(25 * COIN)
        and "There are none. This wallet has a single key" in text
        and not offers
        and says
        and copies == ["Address"]
        and came == 2 * COIN
        and no_file == SINGLE,
        "a wallet with a single key works as well, and nothing in the page hands that key out as one that can only watch: "
        "neither its settings, nor the form for such wallets, nor a file of ombre-wallet-rpc",
        f"{no_watcher} {whole} {offers} {says} {copies} {came} {no_file!r}",
    )
    t.pages += [page, other]


# ---------------------------------------------------------------- 4: wallets that can only watch
def cli(t: Pages, wallet: Path, *command: str, password: str = "", online: bool = True) -> str:
    """What ombre-wallet-cli says to one command about a wallet; if not `online`, it cannot ask any node."""
    node = ["--daemon-address", t.daemon.url, "--trusted-daemon"] if online else ["--offline"]
    program = [str(t.args.ombre_bin / "ombre-wallet-cli"), "--testnet", "--wallet-file", str(wallet), *node]
    program += ["--password", password, "--log-file", str(WORK / "cli.log")]
    program += ["--shared-ringdb-dir", str(WORK / "cli-ringdb"), "--command", *command]
    ran = subprocess.run(program, input="\n" * 4, capture_output=True, text=True, timeout=300)
    return ran.stdout + ran.stderr


def copied(rpc: tn.Wallet, name: str) -> Path:
    """A copy for ombre-wallet-cli of a wallet of ombre-wallet-rpc, which keeps its own ones locked."""
    source = rpc.log_path.parent / "wallets"
    folder = source.with_name("cli")
    folder.mkdir(exist_ok=True)
    for ending in ("", ".keys"):
        shutil.copy(source / f"{name}{ending}", folder / f"{name}{ending}")
    return folder / name


def spent_money(t: Pages, rpc: tn.Wallet, keys: dict, name: str) -> None:
    """Opens a test wallet in ombre-wallet-rpc and pays with it: somebody else, an account of its own, and then all that
    this account has, and once more this account."""
    c46.from_keys(rpc, name, keys)
    b = t.record["wallets"][1]["address"]
    own = rpc.rpc("create_account", {"label": "Savings"})["address"]
    for units, to in ((3 * COIN, b), (7 * COIN, own)):
        rpc.rpc("transfer", {"destinations": [{"amount": units, "address": to}], "account_index": 0})
        t.mine(10)
    json_ = {"account_index": 1, "address": b}
    rpc.rpc("refresh")
    rpc.rpc("sweep_all", json_)
    rpc.rpc("transfer", {"destinations": [{"amount": 4 * COIN, "address": own}], "account_index": 0})
    t.mine(10)
    rpc.rpc("refresh")
    rpc.rpc("store")


def watcher(t: Pages, keys: dict, before: str = WATCH):
    """A page with a wallet that can only watch the one with these keys, at the chain's end."""
    page = t.open(before)
    way(page, "Watch a wallet that this device")
    fill_keys(page, keys["address"], None, keys["view_secret"])
    page.click("Watch wallet")
    t.ready(page)
    return page


def accounts_of(t: Pages, page) -> dict[str, tuple[int, list]]:
    """What the page shows of each account: its balance, and its payments. The first account is shown again in the end."""
    names = page.run("[...document.querySelector('#account').options].map(o => o.text.split(': ')[0])")
    page.click("History")
    seen = {}
    for name in (*names, *names[:1]):
        t.choose(page, "Account", name)
        page.wait(
            f"((list) => !list.disabled && list.selectedOptions[0].text.startsWith({json.dumps(name)}))"
            "(document.querySelector('#account'))",
            f"the account {name}",
        )
        seen[name] = (units_of(t.balance(page)), t.entries(page))
    return seen


def doubt(page) -> str:
    """What the page says of coins that may be spent already."""
    return page.run(
        "[...document.querySelectorAll('.doubt')].filter(e => e.checkVisibility()).map(e => e.innerText).join()"
    )


def open_files(page, file: Path, password: str = PASSWORD) -> str:
    """Opens a wallet from a file, and returns what the page says of the file."""
    page.click("Open a backup or wallet files")
    page.choose_file("Keys file or backup file", file)
    if file.suffix == ".ombre":
        page.wait_text("A backup of")
    page.fill("Password", password)
    page.click("Open wallet")
    return page.run("document.querySelector('form [role=status]').textContent")


def watching(t: Pages) -> None:
    """Wallets that can only watch"""
    d = t.record["wallets"][3]
    with tn.Wallet(t.args.ombre_bin, WORK / "watching", t.daemon) as rpc:
        spent_money(t, rpc, d, "d")
        rpc.rpc("close_wallet")
        about = {"address": d["address"], "viewkey": d["view_secret"], "password": PASSWORD, "restore_height": 0}
        rpc.rpc("generate_from_keys", {"filename": "view", **about})
        rpc.rpc("refresh")
        came = [one["balance"] for one in rpc.rpc("get_accounts")["subaddress_accounts"]]

    page = t.open(WATCH)
    way(page, "Watch a wallet that this device")
    no_field = "Private spend key" not in page.text()
    name = t.value(page, "Name")
    fill_keys(page, d["address"], None, t.record["wallets"][1]["view_secret"])
    page.click("Watch wallet")
    wrong = complaint(page)
    page.fill("Private view key", d["view_secret"])
    page.click("Watch wallet")
    t.ready(page)
    seen = {name: units for name, (units, _) in accounts_of(t, page).items()}
    unsure = doubt(page)
    rows = page.run("document.querySelectorAll('.history > li').length")
    proving = page.run(
        "[...document.querySelectorAll('.history details')].forEach(e => { e.open = true; }),"
        " document.body.innerText.includes('Prove this payment')"
    )
    check(
        no_field
        and name == "Watched wallet"
        and wrong[0] == "Private view key"
        and badge(page) == "Watch-only (cannot send)"
        and tabs(page) == ["Receive", "History", "Settings"]
        and list(seen.values()) == came
        and unsure.startswith(
            f"{omb(sum(came))} OMB in all accounts may be spent already. This wallet sees what comes in"
        )
        and rows > 0
        and not proving,
        "a wallet from its address and its view key says that it can only watch, has no way to send, and has what "
        "ombre-wallet-rpc has with the same keys: all that ever came in. It says that this may be spent already",
        f"{no_field} {name!r} {wrong} {badge(page)!r} {tabs(page)} {seen} {came} {unsure!r} {rows} {proving}",
    )

    # what its settings have, and what they do not
    page.click("Settings")
    listed = parts_of_settings(page)
    texts = {}
    for part in ("Keys to watch the wallet with", "Proofs and signatures", "Missing coins", "Name and password"):
        page.click(part)
        texts[part] = page.run("[...document.querySelectorAll('section > div > .fold[open]')].at(-1).innerText")
        page.click(part)
    page.click("Keys to watch the wallet with")
    page.fill("Password", PASSWORD)
    page.click("Show the keys")
    page.wait_text("Hide them")
    keys = dict(t.lines(page))
    secret = page.run(f"document.documentElement.innerHTML.includes({json.dumps(d['spend_secret'])})")
    page.click("Remove this wallet")
    remove = page.text()
    check(
        listed[0] == "Key images"
        and not {"The 25 words", "The private keys"} & set(listed)
        and "Check a proof or a signature" in texts["Proofs and signatures"]
        and not re.search("Sign a message|Prove what you have", texts["Proofs and signatures"])
        and "Scan the chain again" in texts["Missing coins"]
        and "Ask what is spent" not in texts["Missing coins"]
        and "The address and view key stay the same." in texts["Name and password"]
        and not re.search("Save a watch-only copy|Save the key images", texts["Keys to watch the wallet with"])
        and (keys["Address"], keys["Private view key"]) == (d["address"], d["view_secret"])
        and "Private spend key" not in keys
        and not secret
        and "The wallet that can spend the coins is not touched." in remove,
        "its settings begin with the key images that it needs, and have nothing that needs the private spend key: no 25 "
        "words, no signature, no proof of its own",
        f"{listed} {texts} {keys} {secret}",
    )
    page.click("Receive")
    page.fill("What is the new address for?", "the shop")
    page.click("Make another address")
    page.wait("document.querySelector('.codes code')", "the new address")
    fresh = page.run("document.querySelector('.codes code').textContent")
    page.click("Lock")
    page.wait_text("Open your wallet")
    line = page.run("document.querySelector('.wallets li').innerText")
    page.click("Open")
    page.click("I have lost the password")
    lost = page.text()
    page.click("Restore from the address and view key")
    page.wait("document.querySelector('h1').textContent === 'Watch a wallet'", "the way to watch it again")
    page.click("Back")
    t.unlock(page)
    t.ready(page)
    check(
        fresh == t.expect_sub(d["spend_secret"], 0, 1)
        and "Watch-only. Last used on" in line
        and "Restore the wallet from its address and view key" in lost
        and badge(page) == "Watch-only (cannot send)"
        and tabs(page) == ["Receive", "History", "Settings"],
        "it makes further addresses of the wallet, and is a wallet that can only watch in the list of this browser and "
        "when it is opened again, too",
        f"{fresh} {line!r} {lost[-300:]!r} {badge(page)!r} {tabs(page)}",
    )
    t.pages.append(page)

    # a copy that the page of the whole wallet makes, with the password that this has at the time
    whole = t.restored(3)
    settings(whole, "Keys to watch the wallet with")
    copies = []
    whole.click("Save a watch-only copy")
    copies.append(t.download(whole, "My-wallet-watch-only.ombre"))
    whole.click("Name and password")
    for label, value in (("Password now", PASSWORD), ("New password", c47.SECOND), ("New password again", c47.SECOND)):
        whole.fill(label, value)
    whole.click("Change the password")
    whole.wait_text("The wallet has its new password.")
    whole.click("Save a watch-only copy")
    copies.append(t.download(whole, "My-wallet-watch-only.ombre"))
    about = [json.loads(copy.read_text()) for copy in copies]
    clean = not any(d["spend_secret"].encode() in copy.read_bytes() for copy in copies)

    # and copies that Ombre's own programs make
    made = copied(rpc, "d")
    cli(t, made, "save_watch_only")
    files = [
        (copies[0], PASSWORD),
        (copies[1], c47.SECOND),
        (WORK / "watching" / "wallets" / "view.keys", PASSWORD),
    ]
    opened = {}
    for file, password in files:
        other = t.open()
        said = open_files(other, file, password)
        t.ready(other)
        opened[file.parent.name + file.name] = (
            said.split(", saved")[0],
            badge(other),
            tabs(other),
            [units for units, _ in accounts_of(t, other).values()],
        )
        t.pages.append(other)
    other = t.open()
    open_files(other, copies[1], PASSWORD)
    old_password = above_button(other)
    other.click("Back")
    other.click("Open a backup or wallet files")
    other.choose_file("Keys file or backup file", made.with_name("d-watchonly.keys"))
    other.click("Open wallet")
    above_button(other)  # it has no password, so the page wants one for its own copy
    other.fill("Longer password", PASSWORD)
    other.fill("Longer password again", PASSWORD)
    other.click("Open wallet")
    t.ready(other)
    from_cli = (badge(other), tabs(other), [units for units, _ in accounts_of(t, other).values()])
    want = ("Watch-only (cannot send)", ["Receive", "History", "Settings"], came)
    check(
        [one[0] for one in opened.values()] == ["A backup of My wallet (watch-only)"] * 2 + [""]
        and all(one[1:] == want for one in opened.values())
        and from_cli == want
        and old_password == "This password does not open the wallet."
        and clean
        and all((one["kind"], one["cache"]) == ("keys", "") for one in about),
        "copies that can only watch: two that the page of the whole wallet saved, before and after a new password, one of "
        "ombre-wallet-rpc and one of ombre-wallet-cli; each opens with its password, and none can send",
        f"{opened} {from_cli} {old_password!r} {clean}",
    )
    t.pages += [whole, other]


# ---------------------------------------------------------------- 5: key images
def read_images(page, file: Path) -> str:
    """Reads a file with key images in, and returns what the page says of it."""
    page.choose_file("File with key images", file)
    page.click("Read the key images in")
    return page.wait(
        "[...document.querySelectorAll('.fold[open] > div > p[role=status], .fold[open] .problem')]"
        ".filter(e => e.checkVisibility()).map(e => e.innerText).find(Boolean)",
        "what became of the key images",
    )


def scanned(t: Pages, page) -> None:
    """Waits for the end of a scan that a click has just started."""
    page.wait_text("Up to date at block", 90)
    page.wait("!document.querySelector('.status').innerText.startsWith('Scanning')", "the scan's end", 90)


def key_images(t: Pages) -> None:
    """Key images"""
    d = t.record["wallets"][3]
    b = t.record["wallets"][1]["address"]
    whole = t.restored(3)
    with tn.Wallet(t.args.ombre_bin, WORK / "images", t.daemon) as rpc:
        spent_money(t, rpc, d, "d")
        t.mine(0, whole)

        def truth() -> list[int]:
            rpc.rpc("refresh")
            return [one["balance"] for one in rpc.rpc("get_accounts")["subaddress_accounts"]]

        def save_images() -> Path:
            settings(whole, "Keys to watch the wallet with")
            whole.click("Save the key images")
            return t.download(whole, "My-wallet-key-images")

        page = watcher(t, d)
        before = accounts_of(t, page)
        page.click("Read key images in")  # beside the balance: it leads to the settings
        first = save_images()
        said = read_images(page, first)
        scanned(t, page)
        exact = accounts_of(t, page)
        want = accounts_of(t, whole)
        out = rpc.rpc("get_transfers", {"out": True, "account_index": 0})["out"]
        paid = sorted(units_of(amount) for what, _, amount in exact["Main account"][1] if what == "Sent")
        proving = {}
        for name, one in (("watching", page), ("whole", whole)):
            one.run("document.querySelectorAll('.history details').forEach((e) => { e.open = true; })")
            proving[name] = one.run("__find('button', 'Prove this payment')?.checkVisibility() ?? false")
        check(
            re.match(
                r"Those of \d+ coins were new\. The wallet scans the chain again now, and finds what was paid", said
            )
            and before != want
            and exact == want
            and [units for units, _ in exact.values()] == truth()
            and paid == sorted(one["amount"] for one in out)
            and proving == {"watching": False, "whole": True}
            and doubt(page) == "",
            "with the key images of the whole wallet, a watching one shows exactly what that shows: the balance and all "
            "payments of each account, as ombre-wallet-rpc has them. Only the whole one offers to prove a payment",
            f"{said!r} {before} {exact} != {want}, {truth()} {paid} {proving} {doubt(page)!r}",
        )

        # what comes and goes after that: the first payment is made of coins that the wallet knows, the second one of the
        # change of the first, which it does not know yet
        settings(page, "Key images")
        nothing_new = read_images(page, first)
        states = []
        for units in (5 * COIN, 6 * COIN):
            rpc.rpc("transfer", {"destinations": [{"amount": units, "address": b}], "account_index": 0})
            t.mine(10, page)
            states.append((units_of(t.balance(page)) - truth()[0], doubt(page).split(" OMB")[0]))
        t.mine(0, whole)
        second = save_images()
        read_images(page, second)
        scanned(t, page)
        t.reopen(page)
        t.ready(page)
        opened = accounts_of(t, page)
        settings(page, "Missing coins")
        page.fill("From block", "0")
        page.click("Scan the chain again")
        page.wait_text("The wallet scans the chain again.")
        scanned(t, page)
        again = accounts_of(t, page)
        want = accounts_of(t, whole)
        check(
            nothing_new.startswith("There was nothing new in this file.")
            and states[0][0] == 0
            and states[1][0] > 0
            and all(units_of(f"{float(doubted):.9f}\u00a0OMB") > 0 for _, doubted in states)
            and opened == again == want
            and [units for units, _ in again.values()] == truth()
            and doubt(page) == "",
            "a payment of coins that it knows is exact at once; one that it cannot see makes the page say so, until the "
            "next file; after that, opened again and after another scan of the chain, everything is right again",
            f"{nothing_new!r} {states} {opened == want} {again == want} {truth()} {doubt(page)!r}",
        )

        # its backups: with everything in it, a file brings the key images along
        settings(page, "Backup file")
        backups = []
        for content in ("everything", "only the keys"):
            page.tick(content)
            page.click("Save a backup file")
            backups.append(t.download(page, "Watched-wallet.ombre"))
        opened = []
        for file in backups:
            other = t.open(WATCH)
            open_files(other, file)
            t.ready(other)
            opened.append((badge(other), tabs(other), accounts_of(t, other) == want, doubt(other) == ""))
            t.pages.append(other)
        watches = ("Watch-only (cannot send)", ["Receive", "History", "Settings"])
        check(
            opened == [(*watches, True, True), (*watches, False, False)],
            "a full backup of a watching wallet opens elsewhere with its key images; one with the keys only needs them "
            "again, and says so",
            str(opened),
        )

        # wrong files, in a wallet that knows fewer coins than the file has, too
        folder = WORK / "images" / "files"
        folder.mkdir()
        (folder / "text").write_text("These are not key images.\n" * 20)
        data = bytearray(second.read_bytes())
        data[len(data) // 2] ^= 1
        (folder / "damaged").write_bytes(data)
        (folder / "short").write_bytes(second.read_bytes()[:60])
        rpc.rpc("store")
        rpc.rpc("close_wallet")
        c46.from_keys(rpc, "a", t.record["wallets"][0])
        rpc.rpc("store")
        cli(t, copied(rpc, "a"), "export_key_images", "all", str((folder / "of another").resolve()))
        settings(page, "Key images")
        page.click("Read the key images in")
        wrong = {"none": t.problem(page)}
        for name in ("text", "damaged", "short", "of another"):
            wrong[name] = read_images(page, folder / name)
        t.node.holds.add("/getblocks.bin")
        early = t.open(WATCH)
        way(early, "Watch a wallet that this device")
        fill_keys(early, d["address"], None, d["view_secret"])
        early.click("Watch wallet")
        early.wait("document.querySelector('.balance')", "the wallet")
        settings(early, "Key images")
        wrong["too early"] = read_images(early, second)
        t.node.holds.clear()
        early.close()
        late = t.open(WATCH)
        way(late, "Watch a wallet that this device")
        fill_keys(late, d["address"], None, d["view_secret"])
        late.tick("a block")
        late.fill("Block", str(t.daemon.height() - 12))
        late.click("Watch wallet")
        t.ready(late)
        settings(late, "Key images")
        wrong["later"] = read_images(late, second)
        other = "These key images are of another wallet, or the file is damaged."
        check(
            wrong
            == {
                "none": "Choose the file with the key images.",
                "text": "This is not a file with key images.",
                **dict.fromkeys(("damaged", "short", "of another"), other),
                "too early": "The wallet has not reached the end of the chain yet. Read the key images in when it has.",
                "later": "These key images do not fit the coins that this wallet knows. The other wallet may have scanned "
                "the chain from an earlier block, or further. Let this one scan it again from the same block (Missing "
                "coins).",
            }
            and accounts_of(t, page) == want,
            "files that are none, damaged, of another wallet, with more coins than the wallet has seen, or that come before "
            "its scan has ended, are refused, each with its reason, and change nothing",
            str(wrong),
        )

        # Ombre's own programs: their file in the page, and the page's file in ombre-wallet-cli
        made = copied(rpc, "d")
        cli(t, made, "export_key_images", "all", str((folder / "cli").resolve()))
        cli(t, made, "save_watch_only")
        their = made.with_name("d-watchonly")
        cli(t, their, "refresh")
        blind = cli(t, their, "balance")
        read = cli(t, their, "import_key_images", str(second.resolve()))
        seeing = cli(t, their, "balance")
        fifth = watcher(t, d)
        settings(fifth, "Key images")
        read_images(fifth, folder / "cli")
        scanned(t, fifth)
        main = f"{want['Main account'][0] / COIN:.9f}"
        check(
            accounts_of(t, fifth) == want
            and f"Balance: {main}" not in blind
            and "Signed key images imported to height" in read
            and f"Balance: {main}" in seeing,
            "the page reads the key images that ombre-wallet-cli saves, and ombre-wallet-cli reads those of the page",
            f"{accounts_of(t, fifth) == want} {blind[-300:]!r} {read[-300:]!r} {seeing[-300:]!r}",
        )

        # a wallet that can spend and is never online: it learns its coins from the page, and the page the rest from it
        rpc.rpc("close_wallet")
        rpc.rpc("auto_refresh", {"enable": False})  # every 20 seconds it asks the node: once it did so in between
        about = {"address": d["address"], "viewkey": d["view_secret"], "spendkey": d["spend_secret"], "password": ""}
        rpc.rpc("generate_from_keys", {"filename": "cold", **about, "restore_height": 1_000_000})
        rpc.rpc("store")
    cold = copied(rpc, "cold")
    sixth = watcher(t, d)
    settings(sixth, "Key images", "The wallet that can spend is never online")
    sixth.click("Save the list of coins")
    coins = t.download(sixth, "Watched-wallet-coins")
    learned = cli(t, cold, "import_outputs", str(coins.resolve()), online=False)
    cli(t, cold, "export_key_images", "all", str((folder / "cold").resolve()), online=False)
    read_images(sixth, folder / "cold")
    scanned(t, sixth)
    check(
        accounts_of(t, sixth) == want and re.search(r"\d+ outputs imported", learned),
        "with a wallet that can spend and never sees a node, the coins go there in a file, and its key images come back: "
        "the page shows everything then, too",
        f"{accounts_of(t, sixth)} {learned[-300:]!r}",
    )
    t.pages += [whole, page, late, fifth, sixth]


# ---------------------------------------------------------------- 6: proofs of payments
def handed(page) -> dict[str, dict[str, str]]:
    """The texts that the page hands on, by their titles, each one with what stands behind its labels."""
    texts = page.run(
        "[...document.querySelectorAll('.given')].filter(e => e.checkVisibility())"
        ".map(e => [document.querySelector(`label[for=${e.id}]`).innerText, e.value])"
    )
    found = {}
    for title, text in texts:
        head, said, message = text.partition("Message: ")
        found[title] = {"text": text, **dict(line.split(": ", 1) for line in head.splitlines())}
        if said:
            found[title]["Message"] = message
    return found


def judged(page, given: str, seconds: float = 60, **fields: str) -> str:
    """What the page says of a proof that somebody types or pastes, with what they type into the other fields."""
    settings(page, "Proofs and signatures", "Check a proof or a signature")
    page.fill("What you were given", given)
    for label, value in fields.items():
        page.fill(label, value)
    page.click("Check it")
    return told(page, seconds)


def told(page, seconds: float = 60) -> str:
    """What the page says of what it has checked."""
    return page.wait(
        "(() => { const form = __find('field', 'What you were given').closest('form'),"
        " shown = [...form.querySelectorAll('.problem'), form.nextElementSibling].filter(e => e.checkVisibility() && e.innerText);"
        " return !form.querySelector('fieldset').disabled && shown.map(e => e.innerText.replace(/\\s*\\n+\\s*/g, ' ')).join(' / '); })()",
        "what the page says of it",
        seconds,
    )


def proofs_of(page, message: str = "") -> dict[str, dict[str, str]]:
    """What the page makes to prove the latest payment that it sent."""
    page.click("History")
    page.run("document.querySelectorAll('.history details[open]').forEach((e) => { e.open = false; })")
    page.click("Sent")
    page.click("Prove this payment")
    page.fill("Message (you can leave this out)", message)
    page.click("Make the proofs")
    page.wait_text("Proof that you made it")
    return handed(page)


FALSE = "Wrong: it does not fit what you entered. Something was copied wrongly, or it is false."
ON_ITS_WAY = "A payment is still on its way. Until it is in a block, neither its coins nor its change can be proven."
TOO_MUCH = "This account does not hold that much."
UNKNOWN = "The node does not know this transaction. One that was sent a moment ago can take a minute to get there."


def second_account(page) -> None:
    """Adds an account to a wallet that has one."""
    if page.run("document.querySelector('#account').options.length < 2"):
        settings(page, "Accounts")
        page.fill("Name of the new account", "Savings")
        page.click("Add an account")
        page.wait_text("All 2 accounts together")


def payment_proofs(t: Pages) -> None:
    """Proofs of payments"""
    a, b = t.record["wallets"][0], t.record["wallets"][1]
    page, other = t.restored(0), t.restored(2)
    with_id = t.wallet.rpc("make_integrated_address", {"payment_id": "0123456789abcdef"})["integrated_address"]
    to = {
        t.wallet.rpc("create_address", {"account_index": 0})["address"]: 3 * COIN + 1,
        b["address"]: 5 * COIN,
        t.expect_sub(a["spend_secret"], 1, 0): 7 * COIN,  # the wallet's own second account, which it will have
    }
    account = list(to)[-1]
    others = {address: units for address, units in to.items() if address != account}
    second_account(page)
    page.click("Send")
    page.click("More options")
    page.click("Add another receiver")
    page.click("Add another receiver")
    for i, (address, units) in enumerate(to.items()):
        page.fill(f"To receiver {i + 1}" if i else "To", address)
        page.fill(f"Amount in OMB for receiver {i + 1}" if i else "Amount in OMB", omb(units))
    page.fill("To receiver 2", with_id)
    page.click("Check the payment")
    crowded = complaint(page)
    page.fill("To receiver 2", b["address"])
    t.review(page)
    hash_ = t.send(page, sum(to.values()))
    t.mine(2, page)
    message = "for Zoë, 23 December\nMessage: 2"
    made = proofs_of(page, message)
    key, spend = made["Transaction key"], made["Proof that you made it"]
    payments = {one["Address"]: one for title, one in made.items() if title.startswith("Proof of the payment to ")}

    def rpc(method: str, **given) -> dict | str:
        try:
            return t.wallet.rpc(method, {"txid": hash_, **given})
        except RuntimeError as error:
            return str(error)

    judge = {"message": message}
    proven = {
        address: rpc("check_tx_proof", address=address, signature=one["Proof"], **judge)
        for address, one in payments.items()
    }
    keyed = {address: rpc("check_tx_key", address=address, tx_key=key["Transaction key"]) for address in to}
    who = [
        rpc("check_spend_proof", signature=spend["Proof"], message=text)["good"] for text in (message, "for somebody")
    ]
    good = lambda seen, units: isinstance(seen, dict) and seen.get("good", True) and seen["received"] == units
    check(
        [one["Transaction"] for one in made.values()] == [hash_] * 4
        and set(payments) == set(others)
        and all(one["Message"] == message for one in (*payments.values(), spend))
        and all(good(proven[address], units) for address, units in others.items())
        and all(good(keyed[address], units) for address, units in to.items())
        and who == [True, False]
        and "Address" not in key
        and crowded
        == (
            "To receiver 2",
            "This address has a payment ID in it, so it can only be paid alone. Send it a payment of its own.",
        ),
        "one payment to two addresses of somebody else and an account of its own: a proof for each of the two, the "
        "transaction's key and the proof of who paid, all of them right for ombre-wallet-rpc; none for its own account, "
        "because that would give away the change",
        f"{list(made)} {proven} {keyed} {who} {crowded}",
    )

    # the same ones in another page, pasted as they are handed on
    paid = lambda units: (
        f"Right: this transaction paid {omb(units)} OMB to this address. It has been in the chain for 2 blocks."
    )
    said = {address: judged(other, payments[address]["text"]) for address in others}
    by_key = {address: judged(other, key["text"], Address=address) for address in to}
    own = judged(other, key["text"], Address=t.record["wallets"][2]["address"])
    maker = judged(other, spend["text"])
    visible = lambda: other.run(
        "[...__find('field', 'What you were given').closest('form').querySelectorAll('label')]"
        ".filter(e => e.checkVisibility()).map(e => e.innerText)"
    )
    fields = {}
    for name, text in (
        ("payment", "OutProofV2x"),
        ("key", "ab" * 32),
        ("spend", "SpendProofV1x"),
        ("sig", "SigV2x"),
        ("none", "x"),
    ):
        other.fill("What you were given", text)
        fields[name] = visible()
    check(
        by_key == {address: paid(units) for address, units in to.items()}
        and said == {address: by_key[address] for address in others}
        and own.startswith("This key shows no payment to this address.")
        and maker == "Right: whoever made this proof has also made the transaction."
        and fields
        == {
            "payment": ["What you were given", "Transaction", "Address", "Message"],
            "key": ["What you were given", "Transaction", "Address"],
            "spend": ["What you were given", "Transaction", "Message"],
            "sig": ["What you were given", "Address", "Message"],
            "none": ["What you were given"],
        },
        "another page reads them, asks for nothing that a proof does not need, and says the same; a key does not show a "
        "payment to an address that got none",
        f"{said} {by_key} {own!r} {maker!r} {fields}",
    )

    # what ombre-wallet-rpc makes: by the receiver, by the sender
    first = next(iter(to))
    received = t.wallet.rpc("get_tx_proof", {"txid": hash_, "address": first, "message": "it came"})["signature"]
    order = {"destinations": [{"amount": 2 * COIN, "address": a["address"]}], "account_index": 0, "get_tx_key": True}
    t.wallet.rpc("refresh")
    theirs = t.wallet.rpc("transfer", order)
    t.mine(2, other)
    about = {"txid": theirs["tx_hash"]}
    sent = t.wallet.rpc("get_tx_proof", {**about, "address": a["address"]})["signature"]
    maker = t.wallet.rpc("get_spend_proof", {**about, "message": "it is me"})["signature"]
    seen = [
        judged(other, received, Transaction=hash_, Address=first, Message="it came"),
        judged(other, sent, Transaction=theirs["tx_hash"].upper(), Address=a["address"], Message=""),
        judged(other, theirs["tx_key"], Transaction=theirs["tx_hash"], Address=a["address"]),
        judged(other, maker, Transaction=theirs["tx_hash"], Message="it is me\n"),
    ]
    chain = "It has been in the chain for"
    check(
        received.startswith("InProofV2")
        and seen
        == [
            f"Right: this transaction paid {omb(to[first])} OMB to this address. {chain} 4 blocks. The receiver has made this proof.",
            *[f"Right: this transaction paid 2 OMB to this address. {chain} 2 blocks."] * 2,
            "Right: whoever made this proof has also made the transaction.",
        ],
        "the page says of the proofs and the key that ombre-wallet-rpc makes what they show, by the receiver as well",
        str(seen),
    )

    # what is wrong with them. With one receiver, a proof is one signature; with several, it has more than it needs
    t.mine(8, page)
    alone = pay(t, page, with_id, 1_500_000_000)
    t.mine(1, page)
    right = proofs_of(page, message)["Proof of the payment"]
    with_payment_id = rpc("check_tx_proof", txid=alone, address=with_id, signature=right["Proof"], **judge)
    bent = lambda proof, at: proof[:at] + ("2" if proof[at] != "2" else "3") + proof[at + 1 :]
    stranger = "7d" * 32
    ask = {"Transaction": alone, "Address": with_id, "Message": message}
    cases = {
        "": "Paste what you were given.",
        "hello": "This is no proof, signature or key of Ombre's wallets.",
        "SpendProofV1": "This is no proof, signature or key of Ombre's wallets.",
        "OutProofV1"
        + right["Proof"][
            10:
        ]: "This proof is of an old kind that can be forged. Ask for one that a current wallet has made.",
        "InProofV1" + received[9:]: "This proof is of an old kind that can be forged.",
        "ReserveProofV1abc": "This proof is of an old kind that can be forged.",
    }
    wrong = {given[:16]: got for given, want in cases.items() if not (got := judged(other, given)).startswith(want)}
    false = {
        "a letter": judged(other, bent(right["Proof"], 60), **ask),
        "cut": judged(other, right["Proof"][:-10], **ask),
        "no letter of base58": judged(other, right["Proof"][:-1] + "0", **ask),
        "another message": judged(other, right["Proof"], **ask | {"Message": "for Zoe"}),
        "another address": judged(other, right["Proof"], **ask | {"Address": first}),
        "another transaction": judged(other, right["Proof"], **ask | {"Transaction": theirs["tx_hash"]}),
        "who paid, a letter": judged(other, bent(spend["Proof"], 99), Transaction=hash_, Message=message),
        "who paid, cut": judged(other, spend["Proof"][:-88], Transaction=hash_, Message=message),
        "who paid, another one": judged(other, spend["Proof"], Transaction=theirs["tx_hash"], Message=message),
    }
    at_fields = {}
    for name, change in {
        "no transaction": {"Transaction": ""},
        "half a transaction": {"Transaction": alone[:40]},
        "one that nobody made": {"Transaction": stranger},
        "no address": {"Address": ""},
        "half an address": {"Address": with_id[:50]},
    }.items():
        judged(other, right["Proof"], **ask | change)
        at_fields[name] = complaint(other)
    check(
        good(with_payment_id, 1_500_000_000)
        and judged(other, right["text"]).startswith(
            "Right: this transaction paid 1.5 OMB to this address. It has been in"
        )
        and not wrong
        and set(false.values()) == {FALSE}
        and at_fields
        == {
            "no transaction": ("Transaction", "Enter the number of the transaction."),
            "half a transaction": (
                "Transaction",
                "The number of a transaction has 64 characters, each one of 0 to 9 and a to f.",
            ),
            "one that nobody made": ("Transaction", UNKNOWN),
            "no address": ("Address", "Enter the address."),
            "half an address": ("Address", "This is not an address of Ombre's testnet. Copy the whole address again."),
        },
        f"{len(false)} proofs that were changed or do not belong to what was typed are wrong, those that can be forged "
        "are refused, and what is missing or damaged is said at its field",
        f"{with_payment_id} {wrong} {false} {at_fields}",
    )

    # a payment that no block has yet; a node that does not answer; the same wallet, restored: it does not know whom it paid
    t.mine(9, page)
    young = pay(t, page, b["address"], COIN)
    waits = judged(other, proofs_of(page)["Proof of the payment"]["text"])
    false_keys = {
        name: judged(other, key, Transaction=young, Address=b["address"]).split(".")[0]
        for name, key in {"above the curve's order": "ab" * 32, "ones": "f" * 64, "three": "ab" * 96}.items()
    }
    t.node.lose["/gettransactions"] = 1_000
    lost = judged(other, right["text"], 120)
    t.node.lose.clear()
    t.ready(other)
    found = judged(other, right["text"])
    t.mine(1, page)
    again = t.restored(0)
    alone = proofs_of(again, "still me")
    explained = "This wallet does not know whom the transaction paid" in again.text()
    who = t.wallet.rpc(
        "check_spend_proof",
        {"txid": young, "message": "still me", "signature": alone["Proof that you made it"]["Proof"]},
    )["good"]
    check(
        waits
        == "Right: this transaction paid 1 OMB to this address. It is not in a block yet, so it can still get lost."
        and set(false_keys.values()) == {"This key shows no payment to this address"}
        and lost == "The node does not answer as it should."
        and found.startswith("Right: this transaction paid 1.5 OMB")
        and list(alone) == ["Proof that you made it"]
        and explained
        and who,
        "a payment that waits for a block, false keys, and a node that does not answer are each told for what they are; a "
        "wallet that was restored after a payment can still prove that it made it",
        f"{waits!r} {false_keys} {lost!r} {found!r} {list(alone)} {explained} {who}",
    )

    # wallet2 forgets whom a wallet paid when it scans the chain again; the page has written that down
    settings(page, "Missing coins")
    page.fill("From block", "0")
    page.click("Scan the chain again")
    page.wait_text("The wallet scans the chain again.")
    scanned(t, page)
    still = proofs_of(page)
    check(
        judged(other, still["Proof of the payment"]["text"])
        == "Right: this transaction paid 1 OMB to this address. It has been in the chain for 1 block."
        and "Transaction key" in still,
        "after another scan of the chain, a wallet still proves whom it paid",
        str(list(still)),
    )

    # what goes only to the wallet itself needs no proof
    t.mine(9, page)
    pay(t, page, account, COIN)
    kept = proofs_of(page)
    explained = "This payment went to the wallet itself, so there is nobody to prove it to." in page.text()
    check(
        list(kept) == ["Transaction key", "Proof that you made it"] and explained,
        "of a payment to its own account the page says that there is nobody to prove it to",
        f"{list(kept)} {explained}",
    )

    # nobody finds them there later
    page.click("Receive")
    page.click("History")
    page.run("document.querySelectorAll('.history details').forEach((e) => { e.open = true; })")
    left = [handed(page), t.value(page, "Message (you can leave this out)")]
    judged(other, right["text"])
    other.click("Receive")
    settings(other, "Proofs and signatures", "Check a proof or a signature")
    left += [t.value(other, "What you were given"), "Right:" in other.text()]
    judged(other, right["text"])
    other.click("Proofs and signatures")
    other.click("Proofs and signatures")
    left += [t.value(other, "What you were given"), "Right:" in other.text()]
    check(
        left == [{}, "", "", False, "", False],
        "what was made or checked is gone when somebody has gone to another part of the wallet, or folded it away",
        str(left),
    )
    t.pages += [page, other, again]


# ---------------------------------------------------------------- 7: proofs of what a wallet has
def raw58(t: Pages, data: bytes) -> str:
    """Base58 as the proofs have it: in blocks of 8 bytes, without a checksum."""
    b1, out = t.expect.b1, ""
    for i in range(0, len(data), 8):
        block, text = data[i : i + 8], ""
        n = int.from_bytes(block, "big")
        for _ in range(b1.B58_SIZES[len(block)]):
            n, digit = divmod(n, 58)
            text = b1.B58[digit] + text
        out += text
    return out


def prove_holdings(page, message: str = "", amount: str = "") -> dict[str, str]:
    """What the page makes to prove what the wallet has, or at least an amount of it."""
    settings(page, "Proofs and signatures", "Prove what you have")
    page.tick("at least an amount" if amount else "everything in this wallet")
    if amount:
        page.fill("Amount in OMB", amount)
    page.fill("Message (you can leave this out)", message)
    page.click("Make the proof")
    page.wait("[...document.querySelectorAll('.given')].some(e => e.checkVisibility())", "the proof", 120)
    return handed(page)["Proof of what you have"]


def holdings(t: Pages) -> None:
    """Proofs of what a wallet has"""
    b, c = t.record["wallets"][1], t.record["wallets"][2]
    t.daemon.mine(101, c["address"])  # more coins than a public node tells of at once
    t.mine(61)
    page, other = t.restored(2), t.restored(3)
    has = units_of(t.balance(page))
    message = "for the books, 2026"
    whole = prove_holdings(page, message)
    part = prove_holdings(page, "", "5")
    judge = tn.Wallet(t.args.ombre_bin, WORK / "judge", t.daemon)
    judge.cmd[judge.cmd.index(t.daemon.restricted_url)] = t.daemon.url  # it asks for all the coins at once
    with judge:
        c46.from_keys(judge, "judge", b)

        def rpc(proof: dict[str, str]) -> tuple[bool, int, int]:
            about = {"address": proof["Address"], "message": proof.get("Message", ""), "signature": proof["Proof"]}
            seen = judge.rpc("check_reserve_proof", about)
            return seen["good"], seen.get("total", 0), seen.get("spent", 0)

        asked = len([1 for _, path in t.node.asked if path == "/gettransactions"])
        said = [judged(other, one["text"]) for one in (whole, part)]
        asked = len([1 for _, path in t.node.asked if path == "/gettransactions"]) - asked
        seen = [rpc(whole), rpc(part)]
        theirs = judge.rpc("get_reserve_proof", {"all": True, "message": ""})["signature"]
        said.append(judged(other, theirs, Address=b["address"]))
        have = judge.rpc("get_balance", {"account_index": 0})["balance"]
        check(
            has > c["total"]
            and whole["Address"] == part["Address"] == c["address"]
            and seen[0] == (True, has, 0)
            and seen[1][0]
            and 5 * COIN <= seen[1][1] < has
            and said
            == [
                f"Right: the wallet of this address has at least {omb(units)} OMB." for units in (has, seen[1][1], have)
            ],
            f"a proof of everything in a wallet of 102 coins, and one of at least 5 OMB, are right for ombre-wallet-rpc and "
            f"for another page, which asks its public node in {asked - 1} portions; and so is one of ombre-wallet-rpc",
            f"{has} {seen} {said}",
        )

        amounts = {}
        for typed in ("1000000000", "1,5", "0"):
            page.fill("Amount in OMB", typed)
            page.click("Make the proof")
            amounts[typed] = complaint(page)
        proof = whole["Proof"]
        point = bytes.fromhex(t.expect.wallet("testnet", c["spend_secret"], "0" * 16)["public_spend"])
        entry = lambda key: b"\x02" + key + b"\x01" * 64  # an address's key with a signature
        coin = b"\x00" + b"\x7d" * 32 + b"\x00" + point * 2 + b"\x01" * 128  # of a transaction that nobody made
        no_point = (2).to_bytes(32, "little")  # a key that is no point of the curve once ended the whole program
        crafted = [
            "ReserveProofV2" + raw58(t, b"\x00\x02" + first + second)
            for first, second in ((entry(point), entry(no_point)), (entry(no_point), entry(point)))
        ]
        crafted.append("ReserveProofV2" + raw58(t, b"\x01" + coin + b"\x01" + entry(point)))
        ask = {"Address": c["address"], "Message": message}
        false = {
            "a letter": judged(other, proof[:400] + ("2" if proof[400] != "2" else "3") + proof[401:], **ask),
            "cut": judged(other, proof[:-11], **ask),
            "another message": judged(other, proof, **ask | {"Message": "for the books, 2025"}),
            "another address": judged(other, proof, **ask | {"Address": b["address"]}),
            **{f"crafted {i}": judged(other, one, **ask) for i, one in enumerate(crafted)},
        }
        judged(other, proof, **ask | {"Address": t.expect_sub(c["spend_secret"], 0, 1)})
        sub = complaint(other)
        right_again = judged(other, whole["text"])
        check(
            amounts["1000000000"] == ("Amount in OMB", TOO_MUCH)
            and all(field == "Amount in OMB" for field, _ in amounts.values())
            and len({text for _, text in amounts.values()}) == 3
            and set(false.values()) == {FALSE}
            and sub == ("Address", "This proof needs the main address of the wallet that made it.")
            and right_again == said[0],
            f"{len(false)} false ones are wrong: changed ones, two that were made to end the program of whoever checks "
            "them, and one about a transaction that nobody knows; amounts that cannot be proven are refused",
            f"{amounts} {false} {sub} {right_again!r}",
        )

        def show(account: str, units: int) -> None:
            t.choose(page, "Account", account)
            page.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(units))}", "its balance")

        def show_first() -> None:
            t.choose(page, "Account", "Main account")
            page.wait("((e) => !e.disabled && e.selectedIndex === 0)(document.querySelector('#account'))", "it")

        def refused(units: int) -> tuple[str, str]:
            settings(page, "Proofs and signatures", "Prove what you have")
            page.tick("at least an amount")
            page.fill("Amount in OMB", omb(units))
            page.click("Make the proof")
            return complaint(page)

        # from another account of the wallet
        second_account(page)
        show("Savings", 0)
        nothing = refused(1)  # wallet2 calls it "Zero balance", as if the whole wallet were empty
        show_first()
        pay(t, page, t.expect_sub(c["spend_secret"], 1, 0), 3 * COIN)
        t.mine(1, page)
        show("Savings", 3 * COIN)
        second = prove_holdings(page, "", "2")
        show_first()
        check(
            nothing == ("Amount in OMB", TOO_MUCH)
            and second["Address"] == c["address"]
            and rpc(second) == (True, 3 * COIN, 0)
            and judged(other, second["text"]) == "Right: the wallet of this address has at least 3 OMB.",
            "a proof about the account that the page shows is made of the coins of this account only",
            f"{nothing} {second['Address']} {rpc(second)}",
        )

        # while a payment waits for its block
        had = units_of(t.balance(page))
        pay(t, page, b["address"], 2 * COIN)
        waiting = prove_holdings(page, message)
        now = rpc(waiting)
        why = [refused(now[1] + 1), refused(units_of(t.balance(page)) + 1)]
        show("Savings", 3 * COIN)  # nothing of this account is on its way
        why.append(refused(3 * COIN + 1))
        order = {"amount": COIN, "address": t.expect_sub(c["spend_secret"], 1, 0)}
        t.wallet.rpc("transfer", {"destinations": [order], "account_index": 0})  # and now a payment to it is
        t.look(page)
        show("Savings", 4 * COIN)
        why += [refused(4 * COIN), refused(4 * COIN + 1)]
        show_first()
        t.mine(1, page)
        check(
            now[0]
            and 0 < now[1] < units_of(t.balance(page)) < had
            and now[2] == 0
            and rpc(waiting) == now
            and why == [("Amount in OMB", text) for text in (ON_ITS_WAY, TOO_MUCH, TOO_MUCH, ON_ITS_WAY, TOO_MUCH)],
            "while a payment waits for its block, a proof leaves out its coins, so it is still right after that; when more "
            "cannot be proven, the page says whether the payment is the reason, or the account does not hold that much",
            f"{had} {now} {rpc(waiting)} {why}",
        )

        # when some of it is spent
        _, total, spent = rpc(whole)
        later = judged(other, whole["text"])
        check(
            spent > 0
            and later
            == f"Right: the wallet of this address has at least {omb(total - spent)} OMB. It had {omb(total)} OMB when it "
            f"made this proof, and has spent {omb(spent)} OMB of that since.",
            "after a payment, the page says of the same proof what is left of the coins in it",
            f"{total} {spent} {later!r}",
        )
    seven = "07" + "00" * 31
    keys = t.expect.wallet("testnet", seven, "0" * 16)
    poor = t.open(WATCH)
    way(poor, "Restore a wallet from its keys")
    fill_keys(poor, keys["primary"], seven, keys["view"])
    poor.click("Restore wallet")
    t.ready(poor)
    settings(poor, "Proofs and signatures", "Prove what you have")
    poor.click("Make the proof")
    nothing = above_button(poor)
    t.mine(9)  # the change of the last payment can be spent again
    order = {"amount": COIN, "address": keys["primary"]}
    t.wallet.rpc("transfer", {"destinations": [order], "account_index": 0})
    t.look(poor)
    poor.wait(f"document.querySelector('.balance').textContent === {json.dumps(shown(COIN))}", "its first payment")
    poor.click("Make the proof")
    coming = above_button(poor)
    check(
        (nothing, coming) == ("This wallet holds nothing that it could prove.", ON_ITS_WAY),
        "a wallet without a coin says that it has nothing to prove, and one with its first payment on its way says that",
        f"{nothing!r} {coming!r}",
    )
    t.pages += [page, other, poor]


# ---------------------------------------------------------------- 8: signed messages
def old_signature(t: Pages, secret: str, message: str) -> str:
    """A signature of the first kind, as wallet2 made them until 2021: over the text alone."""
    b1, key = t.expect.b1, int.from_bytes(bytes.fromhex(secret), "little")
    nonce = b1.hash_to_scalar(b"a number that is used once, for a public test key " + message.encode())
    head = b1.keccak256(message.encode()) + b1.public_key(key) + b1.pt_encode(b1.mul_g(nonce))
    challenge = b1.hash_to_scalar(head)
    answer = (nonce - challenge * key) % b1.L
    return "SigV1" + raw58(t, challenge.to_bytes(32, "little") + answer.to_bytes(32, "little"))


def signatures(t: Pages) -> None:
    """Signed messages"""
    a, b = t.record["wallets"][0], t.record["wallets"][1]
    page, other = t.restored(0), t.restored(2)
    message = "I am Zoë 🌱\nMessage: this is mine\n\n  Address: here"

    def sign(text: str = message) -> dict[str, str]:
        settings(page, "Proofs and signatures", "Sign a message")
        page.fill("Text to sign", text)
        page.click("Sign it")
        page.wait_text("Signed message")
        return handed(page)["Signed message"]

    settings(page, "Proofs and signatures", "Sign a message")
    alone = "Address that signs" in page.text()
    page.click("Sign it")
    empty = complaint(page)
    made = [sign()]
    page.click("Receive")
    page.fill("What is the new address for?", "the baker")
    page.click("Make another address")
    page.wait("document.querySelector('.codes li')", "the new address")
    settings(page, "Proofs and signatures", "Sign a message")
    t.choose(page, "Address that signs", "the baker")
    made.append(sign())
    second_account(page)
    t.choose(page, "Account", page.run("document.querySelector('#account').options[1].text"))
    page.wait("((e) => !e.disabled && e.selectedIndex === 1)(document.querySelector('#account'))", "the other account")
    made.append(sign())
    # somebody goes back to the first account, and signs before the page shows it: with the address that they saw
    page.fill("Text to sign", message)
    page.run("""(() => {
      const list = document.querySelector("#account");
      list.selectedIndex = 0;
      list.dispatchEvent(new Event("change", { bubbles: true }));
      __find("button", "Sign it").click();
    })()""")
    page.wait_text("Signed message")
    made.append(handed(page)["Signed message"])
    page.wait("((e) => !e.disabled && e.selectedIndex === 0)(document.querySelector('#account'))", "the first account")
    second = t.expect_sub(a["spend_secret"], 1, 0)
    want = [a["address"], t.expect_sub(a["spend_secret"], 0, 1), second, second]

    def rpc(one: dict[str, str], address: str = "", text: str = message) -> tuple:
        # its reader of JSON does not join the two halves in which an escaped emoji comes, so the text goes there as it is
        about = {"data": text, "address": address or one["Address"], "signature": one["Signature"]}
        order = json.dumps({"jsonrpc": "2.0", "id": 0, "method": "verify", "params": about}, ensure_ascii=False)
        with urllib.request.urlopen(f"http://{t.wallet.url}/json_rpc", order.encode(), 60) as answer:
            seen = json.load(answer)["result"]
        return seen["good"], seen.get("version"), seen.get("old"), seen.get("signature_type")

    can_spend = "Right: whoever signed this message can spend from this address."
    said = [judged(other, one["text"]) for one in made]
    check(
        not alone
        and empty == ("Text to sign", "Enter the text.")
        and [one["Address"] for one in made] == want
        and all(one["Message"] == message for one in made)
        and [rpc(one) for one in made] == [(True, 2, False, "spend")] * 4
        and not rpc(made[0], want[1])[0]
        and not rpc(made[0], text=message + ".")[0]
        and said == [can_spend] * 4,
        "a text of several lines signed with the main address, another one, and one of another account, also in the moment "
        "in which somebody leaves that account: right for ombre-wallet-rpc and for another page",
        f"{alone} {empty} {[one['Address'] for one in made]} {[rpc(one) for one in made]} {said}",
    )

    order = {"account_index": 0, "address_index": 0}
    spaced = " with a space at both ends "
    spend = t.wallet.rpc("sign", {**order, "data": spaced})["signature"]
    view = t.wallet.rpc("sign", {**order, "data": "it is me", "signature_type": "view"})["signature"]
    file = t.wallet.rpc("sign", {**order, "data": "a line in a file\n"})["signature"]
    old = old_signature(t, b["spend_secret"], "years ago")
    ask = {"Address": b["address"]}
    seen = {
        "by ombre-wallet-rpc": judged(other, spend, **ask, Message=spaced),
        "without its spaces": judged(other, spend, **ask, Message=spaced.strip()),
        "copied with a line too much": judged(other, made[0]["text"] + "\n \n"),
        "of a file": judged(other, file, **ask, Message="a line in a file"),
        "by the view key": judged(other, view, **ask, Message="it is me"),
        "of the old kind": judged(other, old, **ask, Message="years ago"),
        "another text": judged(other, made[0]["text"] + "!"),
        "another address": judged(other, made[0]["Signature"], **ask, Message=message),
        "a letter": judged(other, spend[:40] + ("2" if spend[40] != "2" else "3") + spend[41:], **ask, Message=spaced),
    }
    check(
        seen
        == {
            "by ombre-wallet-rpc": can_spend,
            "without its spaces": FALSE,
            **dict.fromkeys(("copied with a line too much", "of a file"), can_spend),
            "by the view key": "Right: the private view key of this address has signed this message. That does not show that "
            "the signer can spend: people give this key to those who may watch their wallet.",
            "of the old kind": f"{can_spend} The signature is of an old kind, which does not name the address that it was "
            "made for.",
            **dict.fromkeys(("another text", "another address", "a letter"), FALSE),
        }
        and rpc({"Address": b["address"], "Signature": old}, text="years ago") == (True, 1, True, "spend"),
        "signatures of ombre-wallet-rpc, with either key, and one of the old kind are told apart; every letter counts, but "
        "not what copying adds at the end",
        str(seen),
    )
    settings(other, "Proofs and signatures", "Check a proof or a signature")
    other.fill("What you were given", "")
    for letter in made[0]["text"]:
        other.send("Input.insertText", {"text": letter})
    slowly = t.value(other, "What you were given") == made[0]["text"]
    other.click("Check it")
    check(
        slowly and told(other) == can_spend and t.value(other, "Message") == message,
        "a signed message that is typed letter by letter is left alone until the person goes on",
        f"{slowly} {told(other)!r}",
    )
    page.click("Receive")
    settings(page, "Proofs and signatures", "Sign a message")
    check(
        handed(page) == {} and t.value(page, "Text to sign") == "",
        "the text and its signature are gone when somebody has gone to another part of the wallet",
        str(handed(page)),
    )
    t.pages += [page, other]


# ---------------------------------------------------------------- 9: when something goes wrong
def broken_program(t: Pages) -> None:
    """A wallet program that breaks"""
    ends = {
        "it ends itself": "LibraryUtils.getWasmModule().onAbort('a trial')",
        "after an answer of a node": "void Promise.reject(new WebAssembly.RuntimeError('a trial'))",
        "in a call of the page": "LibraryUtils.getWasmModule().sign_message = () => {"
        " throw new WebAssembly.RuntimeError('a trial'); }",
    }
    page = t.restored(0)
    whole = t.balance(page)
    seen = {}
    for name, break_it in ends.items():
        page.run_in_worker(f"{break_it}, 1")
        if "call" in name:
            settings(page, "Proofs and signatures", "Sign a message")
            page.fill("Text to sign", "x")
            page.click("Sign it")
        page.wait_text("The wallet stopped", 30)
        text = page.text()
        page.click("Start again")
        page.wait_text("Open your wallet")
        t.unlock(page)
        t.ready(page)
        told = "a trial" in text and "This browser has the wallet as it was stored last." in text
        seen[name] = (told, t.balance(page))
    check(
        set(seen.values()) == {(True, whole)},
        "if the wallet's program breaks, the page says so at once, and the wallet opens again as it was stored",
        str(seen),
    )
    page.close()


# ---------------------------------------------------------------- 10: the camera
def camera(t: Pages) -> None:
    """The camera, when one scan follows another"""
    page = t.restored(0)
    page.click("Send")
    page.run(c47.BLIND)
    # the first scan waits for its camera until __first() is called, as if the browser asked for a permission
    page.run("""(() => {
      const media = navigator.mediaDevices, ask = media.getUserMedia;
      let count = 0;
      media.getUserMedia = async (wanted) => {
        if (!count++) await new Promise((go) => { window.__first = go; });
        return ask(wanted);
      };
    })()""")
    page.click("Scan a QR code")
    page.wait("Boolean(window.__first)", "the first scan")
    page.click("Stop the camera")
    page.click("Scan a QR code")
    page.wait(
        "window.__streams.length === 1 && document.querySelector('video')?.readyState > 1", "the camera's picture"
    )
    page.run("__first()")
    page.wait("window.__streams.length === 2", "the camera of the first scan")
    states = "window.__streams.map((s) => s.getTracks()[0].readyState)"
    page.wait(f"{states}[1] === 'ended'", "the first scan's end")
    late = page.run(states)
    page.run(
        "(Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' }),"
        " document.dispatchEvent(new Event('visibilitychange')))"
    )
    check(
        late == ["live", "ended"]
        and page.run(states) == ["ended", "ended"]
        and not page.run("document.querySelector('video')"),
        "a scan that was stopped and ends late leaves the next one its camera, and the camera still goes off when "
        "the page is hidden",
        f"{late} {page.run(states)}",
    )
    t.pages.append(page)


# ---------------------------------------------------------------- 11: on a phone
def phone(t: Pages) -> None:
    """The new parts on a phone"""
    a, d = t.record["wallets"][0], t.record["wallets"][3]
    wide = {}

    def fits(page, name: str) -> None:
        if out := c47.misfits(page):
            wide[name] = out

    small = {"width": 360, "height": 740, "deviceScaleFactor": 2, "mobile": True}
    page = t.open(WATCH)
    page.send("Emulation.setDeviceMetricsOverride", small)
    page.click("More ways")
    fits(page, "more ways")
    page.click("Restore a wallet from its keys")
    fill_keys(page, a["address"], a["spend_secret"], "ab" * 40)
    page.click("Restore wallet")
    complaint(page)
    fits(page, "a wallet from its keys")
    for choice, label in (("a day", "Day"), ("a block", "Block")):  # these two were 26 pixels wide before commit 4.8
        page.tick(choice)
        page.wait(f"__find('field', {json.dumps(label)}).checkVisibility()", "its field")
        fits(page, choice)
    page.tick("the first block")
    page.fill("Private view key", a["view_secret"])
    page.click("Restore wallet")
    t.ready(page)
    pay(t, page, d["address"], 1_234_123_456_789)
    t.mine(1, page)
    made = proofs_of(page, "a message with a verylongwordthatdoesnotfitintothewidthofaphonesscreenwithoutbeingbroken")
    fits(page, "proofs of a payment")
    judged(page, made["Proof of the payment"]["text"])
    settings(page, "Keys to watch the wallet with", "Sign a message", "Prove what you have")
    page.tick("at least an amount")
    page.fill("Text to sign", "a text")
    page.click("Sign it")
    page.wait_text("Signed message")
    fits(page, "proofs and signatures")
    other = t.open(WATCH)
    other.send("Emulation.setDeviceMetricsOverride", small)
    way(other, "Watch a wallet that this device")
    fits(other, "a wallet to watch")
    fill_keys(other, d["address"], None, d["view_secret"])
    other.click("Watch wallet")
    t.ready(other)
    other.click("Settings")
    settings(other, *parts_of_settings(other))
    fits(other, "a watching wallet")
    other.click("Lock")
    other.wait_text("Open your wallet")
    other.click("Open")
    other.click("I have lost the password")
    fits(other, "a lost password")
    check(not wide, "every new part of the page fits a screen that is 360 pixels wide", str(wide))
    t.pages += [page, other]


PARTS = [whole_wallets, watching, key_images, payment_proofs, holdings, signatures, broken_program, camera, phone]
PARTS += [c47.defences]


def main() -> int:
    about = "Commit 4.8 check: wallets from keys, wallets that can only watch, proofs and signatures."
    return c47.run(c47.begin(about), [evidence, old_backups], PARTS)


if __name__ == "__main__":
    sys.exit(main())
