#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Lets you try the wallet page on this computer with play money, before anything is hosted. Standard library only.
#
# It starts a private testnet on a copy of the checks' chain (ombred: offline, --fixed-difficulty 1), adds a block to
# it every 20 seconds, makes the page for http://127.0.0.1:8080 and serves it with the headers that it will have on the
# web. It prints the 25 words and the keys of two test wallets that own coins on that chain. These are public test keys,
# in Ombre's utils/ombre/block1.py. Nothing leaves this computer. Any browser on it can open the page, in any account.
#
# Run from the web wallet's source folder, after bin/build_all.sh and the runner's chain mode; Ctrl+C ends it:
#   python3.15 tests/ombre/try-site.py --ombre <Ombre source folder>
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This script needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, importlib.util, json, shutil, socket, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ombre_testnet as tn
import site_server as ss

spec = importlib.util.spec_from_file_location("commit_4_5_check", HERE / "commit-4.5-check.py")
c45 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c45)
WORK = Path("build/try-site")


def main() -> int:
    p = argparse.ArgumentParser(
        description="Serves the wallet page on this computer, with a private testnet behind it."
    )
    p.add_argument("--ombre", required=True, help="Ombre's source folder, with its programs in build/release/bin")
    p.add_argument("--chain", default=str(tn.CHAIN), help=f"the test chain (default {tn.CHAIN})")
    p.add_argument("--node", default="node", help="Node.js 20 or newer (default: node on PATH)")
    p.add_argument("--port", type=int, default=8080, help="the page's port on this computer (8080)")
    p.add_argument("--block-time", type=float, default=20, help="seconds from one block to the next (20)")
    args = p.parse_args()
    ombre = Path(args.ombre).expanduser().resolve()
    record_file = Path(args.chain) / "chain.json"
    if not record_file.is_file():
        sys.exit(f"The test chain is not built in {args.chain}: run tests/ombre/run-tests.py chain first.")
    record = json.loads(record_file.read_text())
    words = c45.Expect(ombre)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server below does
        try:
            probe.bind(("127.0.0.1", args.port))
        except OSError as error:
            sys.exit(f"The page cannot use port {args.port}: {error}. Choose another one with --port.")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    address = f"http://127.0.0.1:{args.port}"
    with tn.Daemon(
        ombre / "build" / "release" / "bin", tn.copy_chain(Path(args.chain), WORK), WORK / "logs", cors_origin=address
    ) as daemon:
        made = ss.make_site(
            args.node,
            WORK / "site",
            {"network": "testnet", "site": address, "nodes": [f"http://{daemon.restricted_url}"], "explorer": ""},
        )
        if made.returncode:
            sys.exit(made.stdout + made.stderr)
        daemon.mine(max(0, c45.UNLOCK_HEIGHT - daemon.height()), record["burn_address"])
        with ss.SiteServer(WORK / "site", args.port):
            print(
                f"\nThe wallet page is at  {address}  on this computer. Ctrl+C ends it.\n\n"
                f"Two test wallets with coins, to restore from their words or their keys, or to watch with the address "
                f"and the\nview key alone (scan from the first block):\n"
            )
            for wallet in record["wallets"][:2]:
                print(f"  {wallet['total'] // c45.COIN:,} OMB\n  {words.seed(bytes.fromhex(wallet['spend_secret']))}")
                for name, part in (("address", "address"), ("spend key", "spend_secret"), ("view key", "view_secret")):
                    print(f"  {name:<9}  {wallet[part]}")
                print()
            print(f"To try a node of your own (Settings, Nodes), add  http://localhost:{daemon.restricted_port}\n")
            print(f"A new block comes every {args.block_time:g} seconds. Blocks so far: {daemon.height()}", flush=True)
            try:
                while True:
                    time.sleep(args.block_time)
                    daemon.mine(1, record["burn_address"])
            except KeyboardInterrupt:
                print("\nEnding.")
    shutil.rmtree(WORK, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
