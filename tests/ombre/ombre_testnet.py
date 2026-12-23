#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# The private Ombre testnet that the web wallet's checks run on, and the Ombre programs they start. Standard library
# only; needs Python 3.15 or newer. The checks import it; run on its own, it builds the chain.
#
# The chain (build/testnet-chain, made once by build_chain, then copied by every check):
#   block 1   the synthetic testnet claims block of Ombre's utils/ombre/block1.py: 9,004 outputs whose transaction
#             hash is testnet's BLOCK1_CLAIMS_TX_HASH, mined through ombred's calc_pow RPC. Four of the claims
#             belong to test wallets whose private keys are public (block1.py's synthetic_testnet_keys).
# The chain ends at block 1; a check mines further blocks on its copy, to an address nobody can spend from (made of
# block1.py's filler point), with ombred's --fixed-difficulty 1, so any nonce does. chain.json records block 1, the
# test wallets and that address. It takes Ombre's programs from <Ombre source>/build/release/bin and block1.py from
# <Ombre source>.
#
# Daemon starts ombred, testnet, offline, with --fixed-difficulty 1, on a copy of that chain: its unrestricted RPC
# port mines, and its restricted RPC port serves the wallets, as a public node would. --disable-rpc-ban keeps a
# wallet that sends what ombred refuses (a Monero wallet asks for blocks after Monero's genesis block) from getting
# 127.0.0.1 banned, and with it the check's own calls. Wallet starts ombre-wallet-rpc on the restricted port. Both
# listen on free ports of 127.0.0.1 only and stop when their `with` block ends.
#
# Build the chain on its own, from the web wallet's source folder:
#   python3.15 tests/ombre/ombre_testnet.py --ombre <Ombre source folder>
#   (or: uv run --python 3.15 tests/ombre/ombre_testnet.py --ombre <Ombre source folder>)
import sys
if sys.version_info < (3, 15):
    sys.exit(f"This script needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, importlib.util, json, random, shutil, socket, subprocess, time
import urllib.request
from pathlib import Path

CHAIN = Path("build/testnet-chain")


given: set[int] = set()                             # the ports of free_port() so far


def free_port() -> int:
    """A free port of 127.0.0.1, another one every time. It is below those that Linux gives to outgoing connections
    (32768 and up): one of them could take it before the program that it is for."""
    for port in random.sample(range(21_000, 29_000), 1_000):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        if port not in given:
            given.add(port)
            return port
    raise RuntimeError("no free port between 21000 and 29000")


def load_block1(ombre: Path):
    spec = importlib.util.spec_from_file_location("block1", ombre / "utils" / "ombre" / "block1.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def json_rpc(url: str, method: str, params=None, timeout: float = 600):
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(f"http://{url}/json_rpc", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        reply = json.load(r)
    if "error" in reply:
        raise RuntimeError(f"{method}: {reply['error']}")
    return reply["result"]


def other_rpc(url: str, path: str, params: dict, timeout: float = 600) -> dict:
    """A daemon RPC call that is not JSON-RPC, such as /get_transactions."""
    req = urllib.request.Request(f"http://{url}/{path}", json.dumps(params).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def wait_rpc(url: str, method: str, proc: subprocess.Popen, seconds: float = 300):
    end = time.monotonic() + seconds
    while True:
        try:
            return json_rpc(url, method, timeout=10)
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError(f"{method}: the program ended with exit code {proc.returncode}")
            if time.monotonic() > end:
                raise
            time.sleep(1)


class Program:
    """A program that logs to a file; stopped with SIGTERM, then SIGKILL. It stays in the test's process group, so a
    runner that stops the test stops it too."""

    def __init__(self, name: str, cmd: list[str], log: Path):
        self.name, self.cmd, self.log_path = name, cmd, log
        self.proc: subprocess.Popen | None = None

    def start(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log = open(self.log_path, "w")
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT)
        return self

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.log.close()

    def output(self) -> str:
        self.log.flush()
        return self.log_path.read_text(errors="replace")

    def __exit__(self, *exc):
        self.stop()


class Daemon(Program):
    """ombred, testnet, offline, --fixed-difficulty 1, on the daemon folder `data`. `url` is its unrestricted RPC
    port, `restricted_url` its restricted one, both on 127.0.0.1. With `cors_origin`, its RPC answers pages of that
    origin (--rpc-access-control-origins), as a node that serves browser wallets does."""

    def __init__(self, ombre_bin: Path, data: Path, logs: Path, cors_origin: str | None = None):
        self.rpc_port, self.restricted_port, p2p = free_port(), free_port(), free_port()
        self.url = f"127.0.0.1:{self.rpc_port}"
        self.restricted_url = f"127.0.0.1:{self.restricted_port}"
        super().__init__("ombred", [str(ombre_bin / "ombred"), "--testnet", "--offline", "--non-interactive",
                                    "--fixed-difficulty", "1", "--no-zmq", "--data-dir", str(data.resolve()),
                                    "--rpc-bind-ip", "127.0.0.1", "--rpc-bind-port", str(self.rpc_port),
                                    "--rpc-restricted-bind-port", str(self.restricted_port),
                                    "--p2p-bind-ip", "127.0.0.1", "--p2p-bind-port", str(p2p),
                                    "--igd", "disabled", "--disable-rpc-ban", "--log-level", "0"],
                         logs / f"ombred-{self.rpc_port}.log")
        if cors_origin:
            self.cmd += ["--rpc-access-control-origins", cors_origin]

    def rpc(self, method: str, params=None):
        return json_rpc(self.url, method, params)

    def height(self) -> int:
        return self.rpc("get_info")["height"]

    def mine(self, blocks: int, address: str) -> None:
        """Adds `blocks` blocks paying `address`; under --fixed-difficulty 1 the template's own nonce does. The first one
        takes every transaction of the pool: ombred gives one to miners a moment after it got it, so this waits."""
        end = time.monotonic() + 30
        while len(self.rpc("get_miner_data").get("tx_backlog", [])) < self.rpc("get_info")["tx_pool_size"]:
            if time.monotonic() > end:
                raise RuntimeError("the daemon keeps a transaction of its pool from miners")
            time.sleep(0.05)
        for _ in range(blocks):
            t = self.rpc("get_block_template", {"wallet_address": address, "reserve_size": 0})
            if self.rpc("submit_block", [t["blocktemplate_blob"]]).get("status") != "OK":
                raise RuntimeError(f"the daemon refused block {t['height']}")

    def transaction(self, tx_hash: str) -> dict:
        """A confirmed or pooled transaction: get_transactions' entry, with its JSON decoded into "tx"."""
        r = other_rpc(self.url, "get_transactions", {"txs_hashes": [tx_hash], "decode_as_json": True})
        if r.get("status") != "OK" or not r.get("txs"):
            raise RuntimeError(f"the daemon does not know transaction {tx_hash}: {r.get('missed_tx', r)}")
        entry = r["txs"][0]
        entry["tx"] = json.loads(entry["as_json"])
        return entry

    def __enter__(self):
        self.start()
        wait_rpc(self.url, "get_info", self.proc)
        wait_rpc(self.restricted_url, "get_info", self.proc)
        return self


def copy_chain(chain: Path, folder: Path) -> Path:
    """A copy of the chain's daemon folder in `folder`, for a daemon that will add blocks to it."""
    target = folder / "daemon"
    shutil.copytree(chain / "daemon", target, ignore=shutil.ignore_patterns("*.log"))
    return target


class Wallet(Program):
    """ombre-wallet-rpc on the daemon's restricted port, its wallets in <folder>/wallets, without RPC login."""

    def __init__(self, ombre_bin: Path, folder: Path, daemon: Daemon):
        self.port = free_port()
        self.url = f"127.0.0.1:{self.port}"
        wallets = (folder / "wallets").resolve()
        wallets.mkdir(parents=True, exist_ok=True)
        super().__init__("ombre-wallet-rpc", [str(ombre_bin / "ombre-wallet-rpc"), "--testnet", "--daemon-address",
                                              daemon.restricted_url, "--wallet-dir", str(wallets),
                                              "--shared-ringdb-dir", str((folder / "ringdb").resolve()),
                                              "--rpc-bind-ip", "127.0.0.1", "--rpc-bind-port", str(self.port),
                                              "--disable-rpc-login", "--log-level", "0"],
                         folder / "ombre-wallet-rpc.log")

    def rpc(self, method: str, params=None):
        if method == "transfer":            # by itself it looks at the chain every 20 seconds only, and would not know
            json_rpc(self.url, "refresh")   # that its coins can be spent again
        return json_rpc(self.url, method, params)

    def __enter__(self):
        self.start()
        wait_rpc(self.url, "get_version", self.proc)
        return self


def build_chain(ombre: Path, ombre_bin: Path, chain: Path = CHAIN, say=print) -> dict:
    """Builds the test chain in `chain` and returns its record, chain.json."""
    record_path = chain / "chain.json"
    if record_path.is_file():
        return json.loads(record_path.read_text())
    shutil.rmtree(chain, ignore_errors=True)                # a run that was stopped half way
    chain.mkdir(parents=True)
    block1 = load_block1(ombre)
    wallets = block1.synthetic_testnet_keys()
    filler = block1.pt_encode(block1.synthetic_filler_point())
    burn = block1.address(block1.network_config("testnet")["standard"], filler, filler)
    started = time.monotonic()
    with Daemon(ombre_bin, chain / "daemon", chain / "logs") as daemon:
        claims = block1.claims_transaction(block1.synthetic_testnet_manifest(), "testnet")
        say(f"claims transaction {claims['hash'].hex()}, {time.monotonic() - started:.0f} s")
        blob, _ = block1.mine(daemon.url, claims, wallets[0]["address"], int(time.time()) - 3600)
        if daemon.rpc("submit_block", [blob.hex()]).get("status") != "OK":
            raise RuntimeError("the daemon refused block 1")
        header = daemon.rpc("get_block_header_by_height", {"height": 1})["block_header"]
        height = daemon.height()
    record = {"network": "testnet", "wallets": wallets, "height": height, "burn_address": burn,
              "block1": {"hash": header["hash"], "claims_tx_hash": header["miner_tx_hash"],
                         "claims": block1.SYNTHETIC_CLAIMS, "claims_total": claims["total"]}}
    say(f"block 1 {header['hash']}, claims transaction {header['miner_tx_hash']}, "
        f"{time.monotonic() - started:.0f} s")
    record_path.write_text(json.dumps(record, indent=1))
    return record


def main() -> int:
    p = argparse.ArgumentParser(description="Builds the private Ombre testnet that the web wallet's checks run on.")
    p.add_argument("--ombre", required=True, help="Ombre's source folder, with its programs in build/release/bin")
    p.add_argument("--ombre-bin", help="Ombre's programs (default <Ombre source>/build/release/bin)")
    p.add_argument("--chain", default=str(CHAIN), help=f"folder for the chain (default {CHAIN})")
    args = p.parse_args()
    ombre = Path(args.ombre).expanduser()
    ombre_bin = Path(args.ombre_bin).expanduser() if args.ombre_bin else ombre / "build" / "release" / "bin"
    if not (ombre / "utils" / "ombre" / "block1.py").is_file() or not (ombre_bin / "ombred").is_file():
        sys.exit(f"{ombre} is not an Ombre source folder with its programs built in {ombre_bin}")
    record = build_chain(ombre, ombre_bin, Path(args.chain), lambda s: print(s, flush=True))
    print(f"CHAIN READY: height {record['height']}, block 1 {record['block1']['hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
