#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Commit 4.5 check: Ombre's WebAssembly wallet library, monero-ts v0.11.23 ported to Ombre. Standard library only.
#
# It needs dist/ built by bin/build_all.sh (from an Ombre source folder, OMBRE_DIR), node_modules (npm ci), Node.js
# 20 or newer, Chromium, and the test chain of tests/ombre/ombre_testnet.py. It copies the chain, starts ombred
# (testnet, offline, --fixed-difficulty 1, allowing the browser page's origin) and ombre-wallet-rpc, and runs
# tests/ombre/wallet-check.cjs, which drives the WebAssembly wallet in Node.js and writes down what it saw; then it
# bundles tests/ombre/browser-check.js with webpack and runs it in a headless Chromium. This script works out every
# expected value on its own, from Ombre's utils/ombre/block1.py, Ombre's word list, ombred and ombre-wallet-rpc, and
# compares:
#   1  the commit's files: 10^9 atomic units in C++ and TypeScript, 9 decimals, monero-cpp vendored without
#      submodules, the core taken from OMBRE_DIR (only its translations header from its build), unbound.h from the
#      build machine, long numbers quoted before block and transaction JSON is parsed, dist/ not in git
#   2  dist/ exists, is newer than the sources it is built from, and was built with the empty crypto/wallet/ops.h
#   3  version 0.11.23-ombre.1; AU_PER_XMR 10^9; atomic units to OMB and back, exact up to their documented limits
#   4  keys wallets of mainnet, testnet and stagenet: view keys, public keys, primary addresses, subaddresses and
#      integrated addresses equal block1.py's; seeds equal Ombre's word list encoding and restore the same keys
#   5  a random testnet wallet: its address has testnet's prefix and its own keys
#   6  address validation accepts Ombre addresses of the right network and refuses other networks', Monero's and a
#      broken checksum
#   7  the daemon RPC client on ombred's restricted port: testnet, height, block 1 and its 9,004 claims, hard fork 16;
#      block 1's amounts by binary RPC and from transaction JSON; a claim above 2^53 atomic units stays exact
#   8  a full wallet restored from test wallet 1's keys syncs and sees its block 1 claim, locked, then unlocked
#   9  its transaction to ombre-wallet-rpc's subaddress: RingCT type 6 (Bulletproofs+), view tags, rings of 16, the
#      fee it reported; ombre-wallet-rpc proves the amount with check_tx_key
#  10  ombre-wallet-rpc's payment to its integrated address arrives with the payment ID
#  11  final balances of both wallets, to the atomic unit
#  12  the wallet saved as data reopens with the same address, height and balance; a wrong password is refused
#  13  in Chromium, through the browser's web worker and CORS, on a page without cross-origin isolation: the same
#      wallet syncs to the same balance and sends a RingCT type 6 transaction that ombre-wallet-rpc proves
#
# Run from the web wallet's source folder, after the chain is built (the runner does both):
#   python3.15 tests/ombre/commit-4.5-check.py --ombre <Ombre source folder>
import sys
if sys.version_info < (3, 15):
    sys.exit(f"This check needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, http.server, json, os, re, shutil, signal, subprocess, threading, time, zlib
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ombre_testnet as tn

WORK = Path("build/check-4.5")
PASSWORD = "ombre web wallet check"
PAYMENT_ID = "0123456789abcdef"
AMOUNT_AB = 1_234_567_891_234                   # 1,234.567891234 OMB: A (WebAssembly) to B (ombre-wallet-rpc)
AMOUNT_BA = 777_000_000_777                     # 777.000000777 OMB: B to A
AMOUNT_BROWSER = 2_000_000_002                  # 2.000000002 OMB: A, in Chromium, to B
BIG = 12_345_678_123_456_789                    # 12,345,678.123456789 OMB: above 2^53 atomic units
BROWSERS = ("chromium", "chromium-browser", "google-chrome")
UNLOCK_HEIGHT = 80                              # block 1's claims unlock at 61; 80 leaves room for decoys
SPENDABLE_AGE = 10                              # CRYPTONOTE_DEFAULT_TX_SPENDABLE_AGE
SUBADDRESSES = [[0, 1], [1, 0], [2, 3]]
COIN = 10**9

results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> bool:
    results.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok or not detail else f": {detail}"), flush=True)
    return bool(ok)


def say(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


# ---------------------------------------------------------------- expected values, from Ombre's own sources
class Expect:
    def __init__(self, ombre: Path):
        self.b1 = tn.load_block1(ombre)
        self.cfg = {n: self.b1.network_config(n) for n in self.b1.NETWORKS}
        text = (ombre / "src" / "mnemonics" / "english.h").read_text()
        self.words = re.findall(r'^\s*"([a-z]+)",?\s*$', text, re.M)
        if len(self.words) != 1626:
            raise RuntimeError(f"english.h: {len(self.words)} words, not 1626")
        config = (ombre / "src" / "cryptonote_config.h").read_text()
        self.subaddr_key = re.search(r'HASH_KEY_SUBADDRESS\[\] = "([^"]+)"', config)[1].encode() + b"\0"

    def encode(self, prefix: int, payload: bytes) -> str:
        """Base58 address of any payload (the block1.py encoding, which also takes a payment ID)."""
        b1 = self.b1
        data = b1.varint(prefix) + payload
        data += b1.keccak256(data)[:4]
        out = []
        for i in range(0, len(data), 8):
            block = data[i:i + 8]
            n, chars = int.from_bytes(block, "big"), []
            for _ in range(b1.B58_SIZES[len(block)]):
                n, r = divmod(n, 58)
                chars.append(b1.B58[r])
            out.append("".join(reversed(chars)))
        return "".join(out)

    def wallet(self, network: str, spend_hex: str, payment_id: str) -> dict:
        b1 = self.b1
        spend = int.from_bytes(bytes.fromhex(spend_hex), "little")
        view = b1.hash_to_scalar(spend.to_bytes(32, "little"))
        spend_pub, view_pub = b1.public_key(spend), b1.public_key(view)
        cfg = self.cfg[network]
        subs = []
        for account, index in SUBADDRESSES:
            m = b1.hash_to_scalar(self.subaddr_key + view.to_bytes(32, "little") + account.to_bytes(4, "little")
                                  + index.to_bytes(4, "little"))
            d = b1.pt_add(b1.pt_decode(spend_pub), b1.mul_g(m))
            c = b1.pt_mul(view, d)
            subs.append([account, index, self.encode(cfg["subaddress"], b1.pt_encode(d) + b1.pt_encode(c))])
        return {"view": view.to_bytes(32, "little").hex(), "public_spend": spend_pub.hex(),
                "public_view": view_pub.hex(), "primary": b1.address(cfg["standard"], spend_pub, view_pub),
                "subaddresses": subs,
                "integrated": self.encode(cfg["integrated"], spend_pub + view_pub + bytes.fromhex(payment_id)),
                "seed": self.seed(spend.to_bytes(32, "little"))}

    def seed(self, key: bytes) -> str:
        """Ombre's 25-word seed of a private spend key: src/mnemonics/electrum-words.cpp with the English list."""
        n, words = len(self.words), []
        for i in range(0, 32, 4):
            x = int.from_bytes(key[i:i + 4], "little")
            w1 = x % n
            w2 = (x // n + w1) % n
            w3 = (x // n // n + w2) % n
            words += [self.words[w1], self.words[w2], self.words[w3]]
        checksum = zlib.crc32("".join(w[:3] for w in words).encode()) % 24
        return " ".join(words + [words[checksum]])


def omb(au: int) -> float:
    """OMB as the JavaScript number that MoneroUtils.atomicUnitsToXmr gives (the nearest double)."""
    return float(Decimal(au) / COIN)


def omb_text(au: int) -> str:
    """OMB written exactly, all 9 decimals, for the check's own lines."""
    return f"{au // COIN:,}.{au % COIN:09d}"


# ---------------------------------------------------------------- 1, 2: the commit's files and dist/
def static_checks(ombre_dir: Path) -> None:
    def text(path: str) -> str:
        return Path(path).read_text(errors="replace")

    utils_h = text("external/monero-cpp/src/utils/monero_utils.h")
    check("XMR_AU_MULTIPLIER = 1000000000ULL;" in utils_h, "monero-cpp's C++ amounts: 10^9 atomic units per OMB")
    ts = text("src/main/ts/common/MoneroUtils.ts")
    check("static AU_PER_XMR = 1000000000n;" in ts and "toDecimalPlaces(9, Decimal.ROUND_HALF_UP).toNumber()" in ts
          and '"0.11.23-ombre.1"' in ts, "TypeScript amounts: AU_PER_XMR 10^9, 9 decimals; version 0.11.23-ombre.1")
    tracked = subprocess.run(["git", "ls-files", "-s"], capture_output=True, text=True).stdout.splitlines()
    gitlinks = [line for line in tracked if line.startswith("160000 ")]
    check(not Path(".gitmodules").exists() and not gitlinks
          and any(line.endswith("\texternal/monero-cpp/src/wallet/monero_wallet_full.cpp") for line in tracked)
          and not any("external/monero-cpp/docs/" in line for line in tracked),
          "monero-cpp is vendored: no submodules, no docs", f"submodules: {gitlinks}")
    cmake = text("CMakeLists.txt")
    check("OMBRE_DIR" in cmake and "external/monero-project" not in cmake and "~/unbound" not in cmake
          and "unbound.h" in cmake, "CMakeLists.txt: the core from OMBRE_DIR, unbound.h from the build machine")
    from_build = set(re.findall(r"/build/release/([A-Za-z_]+)", cmake))
    own_ops = ('"${MONERO_PROJECT_SRC}/crypto/wallet/empty.h.in" '
               '"${CMAKE_BINARY_DIR}/generated_include/crypto/wallet/ops.h"')
    check(from_build == {"translations"} and own_ops in cmake,
          "CMakeLists.txt takes only the translations header from Ombre's build, and makes its own empty "
          "crypto/wallet/ops.h (the host's has assembly)", f"from Ombre's build: {sorted(from_build)}")
    daemon_ts = text("src/main/ts/daemon/MoneroDaemonRpc.ts")
    check(daemon_ts.count("JSON.parse(GenUtils.stringifyBigInts(rpc") == 3
          and ts.count("JSON.parse(GenUtils.stringifyBigInts(") == 2,
          "the daemon client quotes long numbers before it parses block and transaction JSON")
    build_all = text("bin/build_all.sh")
    check("OMBRE_DIR" in build_all and "make release-static" not in build_all and "build_browser_tests" not in build_all
          and "npm ci" in build_all, "bin/build_all.sh: checks OMBRE_DIR, npm ci, no Monero build, no browser tests")
    dist_tracked = [line for line in tracked if line.split("\t")[-1].startswith("dist/")]
    check("/dist/" in text(".gitignore").splitlines() and not dist_tracked, "dist/ is built, not kept in git",
          f"{len(dist_tracked)} dist files tracked")
    built = [Path("dist") / f for f in ("monero.js", "monero.worker.js", "index.js",
                                         "src/main/ts/common/MoneroWebWorker.js")]
    missing = [str(p) for p in built if not p.is_file()]
    if not check(not missing, "dist/ is built: monero.js, monero.worker.js, index.js, the Node.js worker",
                 f"missing {missing}: run bin/build_all.sh"):
        return
    sources = [Path(p) for p in ("CMakeLists.txt", "external/monero-cpp/src/utils/monero_utils.h",
                                 "external/monero-cpp/src/wallet/monero_wallet_full.cpp",
                                 "src/main/ts/common/MoneroUtils.ts", "src/main/cpp/monero_wasm_bridge.cpp")]
    sources += [Path("src/main/ts/daemon/MoneroDaemonRpc.ts")]
    sources += [ombre_dir / p for p in ("src/cryptonote_config.h", "src/wallet/wallet2.cpp",
                                        "src/cryptonote_basic/cryptonote_format_utils.cpp")]
    wasm_time = min(Path("dist/monero.js").stat().st_mtime, Path("dist/index.js").stat().st_mtime)
    newer = [str(p) for p in sources if p.stat().st_mtime > wasm_time]
    check(not newer, "dist/ is newer than its sources here and in OMBRE_DIR", f"rebuild: newer {newer}")
    ops = Path("build/generated_include/crypto/wallet/ops.h")
    empty = ombre_dir / "src/crypto/wallet/empty.h.in"
    check(ops.is_file() and ops.read_bytes() == empty.read_bytes(),
          "the WebAssembly was built with Ombre's empty crypto/wallet/ops.h, not the host's",
          f"{ops} differs from {empty}" if ops.is_file() else f"{ops} is missing")


# ---------------------------------------------------------------- the run
def big_amount_json(record: dict, daemon: tn.Daemon) -> dict:
    """Block 1's JSON and its claims transaction's, as ombred gives them, with one output: the first claim, made BIG.
    Python's json keeps every digit; a mainnet block 1 can hold claims that large."""
    block = json.loads(daemon.rpc("get_block", {"height": 1})["json"])
    block["miner_tx"]["vout"] = [dict(block["miner_tx"]["vout"][0], amount=BIG)]
    tx = daemon.transaction(record["block1"]["claims_tx_hash"])["tx"]
    tx["vout"] = [dict(tx["vout"][0], amount=BIG)]
    return {"block_json": json.dumps(block), "tx_json": json.dumps(tx)}


def make_plan(expect: Expect, record: dict, daemon: tn.Daemon, wallet: tn.Wallet, b_subaddress: str) -> dict:
    b1 = expect.b1
    a = record["wallets"][0]
    extra_key = b1.hash_to_scalar(b"Ombre web wallet check: a public test key").to_bytes(32, "little").hex()
    keys = [{"network": n, "spend": k, "payment_id": PAYMENT_ID} for n in b1.NETWORKS for k in (a["spend_secret"],
                                                                                                    extra_key)]
    test = expect.wallet("testnet", a["spend_secret"], PAYMENT_ID)
    main = expect.wallet("mainnet", extra_key, PAYMENT_ID)
    spend_pub, view_pub = bytes.fromhex(test["public_spend"]), bytes.fromhex(test["public_view"])
    broken = test["primary"][:-1] + ("1" if test["primary"][-1] != "1" else "2")
    validate = [[test["primary"], "testnet"], [test["subaddresses"][0][2], "testnet"], [test["integrated"], "testnet"],
                [main["primary"], "mainnet"],
                [test["primary"], "mainnet"], [test["primary"], "stagenet"], [main["primary"], "testnet"],
                [b1.address(53, spend_pub, view_pub), "testnet"],      # Monero's testnet prefix
                [b1.address(18, spend_pub, view_pub), "mainnet"],      # Monero's mainnet prefix
                [broken, "testnet"]]
    return {"web_wallet": str(Path.cwd()), "payment_id": PAYMENT_ID, "daemon": f"http://{daemon.restricted_url}",
            "daemon_mining": f"http://{daemon.url}", "burn_address": record["burn_address"], "password": PASSWORD,
            "a": {"spend": a["spend_secret"], "integrated": test["integrated"]},
            "b": {"rpc": f"http://{wallet.url}", "subaddress": b_subaddress},
            "keys": keys, "subaddresses": SUBADDRESSES, "validate": validate,
            "units": {"to_omb": ["1", "1000000000", "1234567891", "500000000", "6000000000000",
                                 "8388607999999999"],            # the last 9-decimal amount below 2^23 OMB
                      "to_au": ["1.5", "0.000000001", "20", "0.0000000005", "0.0000000004", "12345.678901234",
                                "12345678.123456789", "999999999.999999999"]},
            "claims_tx_hash": record["block1"]["claims_tx_hash"], "big": big_amount_json(record, daemon),
            "unlock_height": UNLOCK_HEIGHT, "spendable_age": SPENDABLE_AGE,
            "amount_ab": str(AMOUNT_AB), "amount_ba": str(AMOUNT_BA), "amount_browser": str(AMOUNT_BROWSER)}


def run_node(node: str, plan_path: Path, seen_path: Path, minutes: float) -> int:
    proc = subprocess.Popen([node, "tests/ombre/wallet-check.cjs", str(plan_path), str(seen_path)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                            errors="replace")
    end = time.monotonic() + minutes * 60
    for line in proc.stdout:
        print(f"  node: {line.rstrip()}", flush=True)
        if time.monotonic() > end:
            proc.kill()
            break
    proc.wait()
    return proc.returncode


class Section:
    """A part of the judging: an exception in it, such as an RPC call that fails, is a failed check, not a crash."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if error is not None:
            check(False, f"{self.name}: judging stopped", f"{kind.__name__}: {error}")
        return True


def judge(expect: Expect, record: dict, plan: dict, seen: dict, daemon: tn.Daemon, wallet: tn.Wallet) -> None:
    for section in (judge_library, judge_daemon, judge_wallets):
        with Section(section.__name__):
            section(expect, record, plan, seen, daemon, wallet)


def judge_library(expect: Expect, record: dict, plan: dict, seen: dict, daemon: tn.Daemon, wallet: tn.Wallet) -> None:
    b1 = expect.b1

    # 3 version and amounts
    if "units" in seen:
        check(seen["version"] == "0.11.23-ombre.1", "getVersion() is 0.11.23-ombre.1", seen["version"])
        u = seen["units"]
        check(u["au_per_xmr"] == str(COIN), "MoneroUtils.AU_PER_XMR is 10^9", u["au_per_xmr"])
        want = [omb(int(x)) for x in plan["units"]["to_omb"]]
        check(u["to_omb"] == want,
              "atomicUnitsToXmr gives OMB with 9 decimals, every one of them up to 8,388,607.999999999",
              f"{u['to_omb']} != {want}")
        want_au = [str(int((Decimal(x) * COIN).quantize(Decimal(1), rounding="ROUND_HALF_UP")))
                   for x in plan["units"]["to_au"]]
        check(u["to_au"] == want_au, "xmrToAtomicUnits gives atomic units of OMB, exact from strings up to the supply",
              f"{u['to_au']} != {want_au}")

    # 4 keys wallets
    if "keys" in seen:
        bad = []
        for got in seen["keys"]:
            want = expect.wallet(got["network"], got["spend"], PAYMENT_ID)
            for field in ("view", "public_spend", "public_view", "primary", "subaddresses", "integrated", "seed"):
                if got[field] != want[field]:
                    bad.append(f"{got['network']} {got['spend'][:8]} {field}: {got[field]} != {want[field]}")
            if got["integrated_payment_id"] != PAYMENT_ID:
                bad.append(f"{got['network']} payment ID {got['integrated_payment_id']}")
            if got["restored_spend"] != got["spend"] or got["restored_primary"] != want["primary"]:
                bad.append(f"{got['network']} {got['spend'][:8]}: the seed restores other keys")
            if got["seed_language"] != "English":
                bad.append(f"seed language {got['seed_language']}")
        check(len(seen["keys"]) == len(plan["keys"]) and not bad,
              f"keys wallets of 3 networks: keys, addresses, subaddresses, integrated addresses, seeds "
              f"({len(seen['keys'])} wallets)", "; ".join(bad[:4]))
    if "random" in seen:
        r = seen["random"]
        spend = int.from_bytes(bytes.fromhex(r["spend"]), "little")
        view = b1.hash_to_scalar(spend.to_bytes(32, "little"))
        want = b1.address(expect.cfg["testnet"]["standard"], b1.public_key(spend), b1.public_key(view))
        check(r["primary"] == want and r["words"] == 25, "a random testnet wallet: testnet's prefix, its own keys, "
              "a 25-word seed", f"{r['primary']} != {want}, {r['words']} words")

    # 6 address validation: the first four are valid, the rest are not
    if "validate" in seen:
        verdicts = [v["error"] is None for v in seen["validate"]]
        want = [True] * 4 + [False] * (len(plan["validate"]) - 4)
        check(verdicts == want, "validateAddress: accepts Ombre addresses of the network; refuses other networks', "
              "Monero's and a broken checksum", f"{verdicts} != {want}")


def judge_daemon(expect: Expect, record: dict, plan: dict, seen: dict, daemon: tn.Daemon, wallet: tn.Wallet) -> None:
    # 7 daemon RPC client
    if "daemon" in seen:
        d = seen["daemon"]
        vout = json.loads(daemon.rpc("get_block", {"height": 1})["json"])["miner_tx"]["vout"]
        fork = daemon.rpc("hard_fork_info")["version"]
        check(d["network_type"] == 1 and d["restricted"] is True and d["height"] == record["height"],
              "daemon RPC client on the restricted port: testnet, restricted, the chain's height",
              f"{d['network_type']} {d['restricted']} {d['height']}")
        check(d["block1_hash"] == record["block1"]["hash"]
              and d["block1_miner_tx"] == record["block1"]["claims_tx_hash"]
              and d["block1_outputs"] == len(vout) == record["block1"]["claims"],
              f"block 1 through the client: its hash, the claims transaction, {record['block1']['claims']} outputs",
              f"{d['block1_hash']} {d['block1_miner_tx']} {d['block1_outputs']} outputs")
        check(d["hard_fork"] == fork == 16 and 0 < int(d["fee"]) < COIN,
              "hard fork version 16; a fee estimate above 0 and below 1 OMB per byte", f"{d['hard_fork']} {d['fee']}")
    if "amounts" in seen:
        got = seen["amounts"]
        vout = json.loads(daemon.rpc("get_block", {"height": 1})["json"])["miner_tx"]["vout"]
        want = [str(o["amount"]) for o in vout]
        check(got["binary_block1"] == want and got["claims_tx"] == want,
              f"block 1's {len(want):,} claim amounts through the client, by binary RPC and from the transaction's "
              f"JSON, equal ombred's", f"{len(got['binary_block1'])} and {len(got['claims_tx'])} amounts")
        check(got["big_block_json"] == [str(BIG)] and got["big_tx_json"] == [str(BIG)],
              f"a claim of {omb_text(BIG)} OMB, above 2^53 atomic units, stays exact in block and transaction JSON",
              f"block {got['big_block_json']}, transaction {got['big_tx_json']}, not {BIG}")


def judge_wallets(expect: Expect, record: dict, plan: dict, seen: dict, daemon: tn.Daemon, wallet: tn.Wallet) -> None:
    a, b = record["wallets"][0], record["wallets"][1]
    # 8 full wallet A: the claim
    claim = a["total"]
    if "a_first" in seen:
        f = seen["a_first"]
        claims_in = [t for t in f["incoming"] if t["tx"] == record["block1"]["claims_tx_hash"]]
        check(f["primary"] == a["address"] and f["integrated"] == plan["a"]["integrated"]
              and f["height"] == f["daemon_height"] == record["height"]
              and f["balance"] == str(claim) and f["unlocked"] == "0" and len(f["incoming"]) == 1
              and len(claims_in) == 1 and claims_in[0]["amount"] == str(claim) and claims_in[0]["height"] == 1
              and claims_in[0]["miner_tx"] and claims_in[0]["account"] == 0 and claims_in[0]["subaddress"] == 0,
              f"full wallet A: its integrated address; it syncs from block 0 and sees its block 1 claim of "
              f"{claim // COIN:,} OMB, still locked",
              json.dumps(f)[:400])
    if "a_unlocked" in seen:
        f = seen["a_unlocked"]
        check(f["height"] == UNLOCK_HEIGHT and f["balance"] == f["unlocked"] == str(claim),
              f"at height {UNLOCK_HEIGHT} the claim is unlocked", json.dumps(f))

    # 9 A's transaction (built by the WebAssembly wallet)
    fee_ab = None
    if "ab" in seen:
        ab = seen["ab"]
        entry = daemon.transaction(ab["hash"])
        tx = entry["tx"]
        rct, fee_ab = tx.get("rct_signatures", {}), int(seen["ab"]["fee"])
        rings = {len(i["key"]["key_offsets"]) for i in tx["vin"]}
        tagged = all("tagged_key" in o["target"] for o in tx["vout"])
        check(ab["relayed"] and not entry.get("in_pool", True) and entry.get("block_height") == ab["height_sent"],
              "A's transaction is relayed and mined in the next block", json.dumps(ab))
        check(tx["version"] == 2 and rct.get("type") == 6 and tagged and rings == {16} and len(tx["vout"]) >= 2
              and rct.get("txnFee") == fee_ab,
              "A's transaction: version 2, RingCT type 6 (Bulletproofs+), view tags, rings of 16, the fee it reported",
              f"version {tx['version']}, type {rct.get('type')}, tags {tagged}, rings {rings}, fee {rct.get('txnFee')} "
              f"vs {fee_ab}")
        proof = wallet.rpc("check_tx_key", {"txid": ab["hash"], "tx_key": ab["key"],
                                            "address": plan["b"]["subaddress"]})
        check(proof["received"] == AMOUNT_AB and not proof["in_pool"] and proof["confirmations"] >= SPENDABLE_AGE,
              "ombre-wallet-rpc's check_tx_key proves A's payment to the subaddress with A's transaction key",
              json.dumps(proof))

    # 10 B's payment to A's integrated address
    fee_ba = None
    if "ba" in seen:
        ba = seen["ba"]
        entry = daemon.transaction(ba["hash"])
        rct, fee_ba = entry["tx"].get("rct_signatures", {}), int(ba["fee"])
        check(rct.get("type") == 6 and rct.get("txnFee") == fee_ba and entry.get("block_height") == ba["height_sent"],
              "B's payment (ombre-wallet-rpc, sent through the library's RPC client) is mined, with its fee",
              json.dumps(ba))
    if "a_final" in seen and "ab" in seen and "ba" in seen:
        f = seen["a_final"]
        got = {t["hash"]: t for t in f["incoming"]}
        claims_tx, pay = got.get(record["block1"]["claims_tx_hash"]), got.get(seen["ba"]["hash"])
        check(claims_tx is not None and claims_tx["amount"] == str(claim) and claims_tx["miner_tx"]
              and pay is not None and pay["amount"] == str(AMOUNT_BA) and pay["payment_id"] == PAYMENT_ID
              and pay["height"] == seen["ba"]["height_sent"],
              f"A sees B's {omb_text(AMOUNT_BA)} OMB with payment ID {PAYMENT_ID}, and its claim",
              json.dumps(f["incoming"]))
        out = f["outgoing"]
        check(len(out) == 1 and out[0]["confirmed"] and out[0]["fee"] == seen["ab"]["fee"]
              and out[0]["amount"] == str(AMOUNT_AB) and out[0]["height"] == seen["ab"]["height_sent"],
              "A lists its own transaction: confirmed, its amount and fee", json.dumps(out))

        # 11 balances to the atomic unit
        want_a = claim - AMOUNT_AB - fee_ab + AMOUNT_BA
        check(f["balance"] == f["unlocked"] == str(want_a),
              f"A's final balance: claim - {omb_text(AMOUNT_AB)} - fee + {omb_text(AMOUNT_BA)} "
              f"= {omb_text(want_a)} OMB, unlocked",
              f"{f['balance']} / {f['unlocked']} != {want_a}")
        native = wallet.rpc("get_balance", {"account_index": 0})
        want_b = b["total"] + AMOUNT_AB - AMOUNT_BA - fee_ba
        check(native["balance"] == native["unlocked_balance"] == want_b
              and seen["b_final"]["balance"] == str(want_b),
              f"B's final balance (ombre-wallet-rpc, and through the library's RPC client): {omb_text(want_b)} OMB",
              f"{native} / {seen['b_final']} != {want_b}")

    # 12 saved and reopened
    if "reopened" in seen and "a_final" in seen:
        r, f = seen["reopened"], seen["a_final"]
        check(min(seen["data_bytes"]) > 0 and r["primary"] == a["address"] and r["height"] == f["height"]
              and r["balance"] == r["synced_balance"] == f["balance"],
              "A, saved as keys and cache data, reopens with the same address, height and balance", json.dumps(r))
        w = seen.get("wrong_password", "")
        check(w.startswith("refused") and "password" in w.lower(), "a wrong password is refused", w)


# ---------------------------------------------------------------- 13: the browser
def stop_leftovers(marker: str) -> None:
    """Stops the processes of this check's process group whose command line holds `marker`: the helpers a browser
    starts (such as its crash handler) can outlive it."""
    def matching() -> list[int]:
        pids = []
        for entry in os.scandir("/proc"):
            if entry.name.isdigit() and int(entry.name) != os.getpid():
                try:
                    if (os.getpgid(int(entry.name)) == os.getpgrp()
                            and marker in Path(entry.path, "cmdline").read_bytes().decode(errors="replace")):
                        pids.append(int(entry.name))
                except (OSError, ProcessLookupError):
                    pass
        return pids

    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in matching():
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        end = time.monotonic() + 5
        while matching() and time.monotonic() < end:
            time.sleep(0.2)


def wait_for_group(seconds: float = 15) -> None:
    """Waits until the processes this check started have ended: webpack's workers and a browser's helpers end a
    moment after the programs that started them, and the runner counts what is left in the process group."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        others = []
        for entry in os.scandir("/proc"):
            if entry.name.isdigit() and int(entry.name) != os.getpid():
                try:
                    if os.getpgid(int(entry.name)) == os.getpgrp():
                        others.append(entry.name)
                except (OSError, ProcessLookupError):
                    pass
        if not others:
            return
        time.sleep(0.2)


def browser_part(args, record: dict, plan: dict, seen: dict, daemon: tn.Daemon, wallet: tn.Wallet,
                 page_port: int) -> None:
    browser = args.browser or next((b for b in BROWSERS if shutil.which(b)), None)
    if not check(browser is not None and shutil.which(browser) is not None,
                 "a Chromium to run the browser part (Debian: apt install chromium)", f"none of {BROWSERS}"):
        return
    site = Path("build/browser-check")
    shutil.rmtree(site, ignore_errors=True)
    say("webpack: tests/ombre/browser-check.js and the library, for the browser")
    built = subprocess.run([args.node, "node_modules/webpack/bin/webpack.js", "--config",
                            "tests/ombre/webpack.browser-check.js"], capture_output=True, text=True, errors="replace")
    if not check(built.returncode == 0 and (site / "bundle.js").is_file(), "webpack bundles the browser part",
                 (built.stdout + built.stderr)[-600:]):
        return
    shutil.copy("dist/monero.worker.js", site / "monero.worker.js")
    (site / "index.html").write_text('<!doctype html><meta charset="utf-8"><title>Ombre web wallet check</title>'
                                     '<script src="/bundle.js"></script>\n')
    (site / "plan.json").write_text(json.dumps(plan))
    got: dict = {}

    class Page(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(site), **k)

        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            if self.path == "/log":
                say(f"browser: {body.get('text')}")
            elif self.path == "/result":
                got.update(body)
            self.send_response(204)
            self.end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", page_port), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = (WORK / "browser-home").resolve()           # the browser writes its profile and caches only here
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"))
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", "--disable-background-networking", "--disable-component-update",
           "--disable-breakpad", "--disable-crash-reporter",
           f"--user-data-dir={home / 'profile'}", f"http://127.0.0.1:{page_port}/index.html"]
    if os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")               # Chromium's sandbox does not run as root
    say(f"{browser}: the WebAssembly wallet in the browser")
    with open(WORK / "logs" / "chromium.log", "w") as out:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env)
        end = time.monotonic() + args.minutes * 60
        while not got and proc.poll() is None and time.monotonic() < end:
            time.sleep(0.5)
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    stop_leftovers(str(home))
    server.shutdown()
    seen["browser"] = got
    if not check(got.get("done") is True, "the browser part finished",
                 got.get("error", f"no result; {browser} exited with {proc.returncode}, see {WORK}/logs")[:600]):
        return
    say(f"browser: {got['user_agent']}")
    final = seen.get("a_final", {})
    check(got["version"] == "0.11.23-ombre.1" and got["one_au"] == 1e-9
          and got["primary"] == record["wallets"][0]["address"]
          and got["height"] == daemon.height() and got["balance"] == got["unlocked"] == final.get("balance"),
          "in Chromium, through the web worker and CORS, A syncs to the balance it has in Node.js",
          json.dumps({k: got[k] for k in ("version", "one_au", "primary", "height", "balance", "unlocked")}))
    check(got["cross_origin_isolated"] is False and got["shared_array_buffer"] is False,
          "the page has no cross-origin isolation and no SharedArrayBuffer: a site needs no COOP/COEP headers",
          f"crossOriginIsolated {got['cross_origin_isolated']}, SharedArrayBuffer {got['shared_array_buffer']}")
    tx = got["tx"]
    entry = daemon.transaction(tx["hash"])
    rct = entry["tx"].get("rct_signatures", {})
    rings = {len(i["key"]["key_offsets"]) for i in entry["tx"]["vin"]}
    check(tx["relayed"] and rct.get("type") == 6 and rings == {16} and rct.get("txnFee") == int(tx["fee"])
          and all("tagged_key" in o["target"] for o in entry["tx"]["vout"]),
          "A's transaction from Chromium: relayed, RingCT type 6, view tags, rings of 16, its fee",
          f"type {rct.get('type')}, rings {rings}, fee {rct.get('txnFee')} vs {tx['fee']}")
    daemon.mine(1, record["burn_address"])
    proof = wallet.rpc("check_tx_key", {"txid": tx["hash"], "tx_key": tx["key"], "address": plan["b"]["subaddress"]})
    check(proof["received"] == AMOUNT_BROWSER and not proof["in_pool"] and proof["confirmations"] >= 1,
          "ombre-wallet-rpc's check_tx_key proves the payment from Chromium", json.dumps(proof))


def main() -> int:
    p = argparse.ArgumentParser(description="Commit 4.5 check: Ombre's WebAssembly wallet against a private testnet.")
    p.add_argument("--ombre", required=True, help="Ombre's source folder, with its programs in build/release/bin")
    p.add_argument("--ombre-bin", help="Ombre's programs (default <Ombre source>/build/release/bin)")
    p.add_argument("--chain", default=str(tn.CHAIN), help=f"the test chain (default {tn.CHAIN})")
    p.add_argument("--node", default="node", help="Node.js 20 or newer (default: node on PATH)")
    p.add_argument("--browser", help=f"Chromium or Chrome (default: the first of {', '.join(BROWSERS)} on PATH)")
    p.add_argument("--minutes", type=float, default=30, help="longest time the wallet run may take (30)")
    p.add_argument("--keep", action="store_true", help=f"keep {WORK} after a run that passed")
    args = p.parse_args()
    ombre = Path(args.ombre).expanduser().resolve()
    ombre_bin = (Path(args.ombre_bin).expanduser() if args.ombre_bin else ombre / "build" / "release" / "bin").resolve()
    chain = Path(args.chain)
    if not Path("src/main/ts/common/MoneroUtils.ts").is_file():
        sys.exit("Run this from the web wallet's source folder.")
    if not (chain / "chain.json").is_file():
        sys.exit(f"The test chain is not built in {chain}: run tests/ombre/run-tests.py chain first.")
    version = subprocess.run([args.node, "--version"], capture_output=True, text=True).stdout.strip()
    major = int(re.match(r"v(\d+)", version)[1]) if re.match(r"v(\d+)", version) else 0
    say(f"Node.js {version or 'not found'}; Ombre {ombre}")

    static_checks(ombre)
    if major < 20 or not Path("node_modules/web-worker").is_dir() or not Path("dist/index.js").is_file():
        check(False, "Node.js 20 or newer, node_modules and dist/ are there", f"Node.js {version or 'missing'}")
        return 1
    expect = Expect(ombre)
    record = json.loads((chain / "chain.json").read_text())
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    data = tn.copy_chain(chain, WORK)
    page_port = tn.free_port()                       # the browser part's page; ombred allows its origin
    with (tn.Daemon(ombre_bin, data, WORK / "logs", cors_origin=f"http://127.0.0.1:{page_port}") as daemon,
          tn.Wallet(ombre_bin, WORK, daemon) as wallet):
        b = record["wallets"][1]
        wallet.rpc("generate_from_keys", {"filename": "b", "password": "", "address": b["address"],
                                          "spendkey": b["spend_secret"], "viewkey": b["view_secret"],
                                          "restore_height": 0})
        b_sub = wallet.rpc("create_address", {"account_index": 0})["address"]
        wallet.rpc("refresh")
        plan = make_plan(expect, record, daemon, wallet, b_sub)
        plan_path, seen_path = (WORK / "plan.json").resolve(), (WORK / "seen.json").resolve()
        plan_path.write_text(json.dumps(plan, indent=1))
        say("wallet-check.cjs: the WebAssembly wallet in Node.js")
        started = time.monotonic()
        code = run_node(args.node, plan_path, seen_path, args.minutes)
        seen = json.loads(seen_path.read_text()) if seen_path.is_file() else {}
        say(f"wallet-check.cjs ended with exit code {code} after {time.monotonic() - started:.0f} s; "
            f"steps: {', '.join(f'{s['seconds']:.0f} s' for s in seen.get('steps', []))}")
        judge(expect, record, plan, seen, daemon, wallet)
        check(code == 0 and seen.get("done") is True, "wallet-check.cjs finished every step",
              seen.get("error", f"exit code {code}")[:600])
        with Section("browser_part"):
            browser_part(args, record, plan, seen, daemon, wallet, page_port)
    wait_for_group()
    failed = [name for ok, name in results if not ok]
    print()
    if failed:
        print(f"{len(failed)} OF {len(results)} CHECKS FAILED; logs and wallet data in {WORK}")
        return 1
    print(f"ALL {len(results)} CHECKS PASSED")
    if not args.keep:
        shutil.rmtree(WORK, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
