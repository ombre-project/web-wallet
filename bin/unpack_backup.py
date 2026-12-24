#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Takes the wallet's own files out of a backup of the wallet page, <name>.ombre, for ombre-wallet-cli and ombre-wallet-rpc.
# Standard library only; needs Python 3.15 or newer.
#
#   python3.15 bin/unpack_backup.py My-wallet.ombre [folder]     (or: uv run --python 3.15 bin/unpack_backup.py ...)
#
# It compares the backup with its checksum and writes <name>.keys, and <name> if the backup has the wallet's cache too,
# into the folder (default: the one that the backup is in). It writes over nothing, and it needs no password: the files
# stay encrypted with the password that the wallet had when the backup was made. Then, for a testnet wallet:
#
#   ombre-wallet-cli --testnet --wallet-file My-wallet
#
# site/src/backup.ts describes the format. Exit code: 0, or 1 with the reason if the backup cannot be used.
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This script needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, base64, hashlib, json
from pathlib import Path

FIELDS = ("format", "app", "network", "name", "created", "exported", "kind")  # in the order in which they are hashed


def read_backup(data: bytes) -> tuple[dict, bytes, bytes]:
    """What the backup says of itself, the keys file and the cache; ValueError if it cannot be used."""
    try:
        about = json.loads(data)
        if about["app"] != "ombre-web-wallet":
            raise KeyError("app")
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise ValueError("this is not a backup of the wallet page") from error
    written = about.get("format")
    if type(written) in (int, float) and written > 1:  # a bool is no number here
        raise ValueError("a newer version of the wallet page has made this backup")
    try:
        if type(written) is not int or written != 1:
            raise TypeError("no format that there ever was")
        if not all(isinstance(about[part], str) for part in (*FIELDS[1:], "sha256")):
            raise TypeError("a part of another type")
        keys, cache = (base64.b64decode(about[part], validate=True) for part in ("keys", "cache"))
        lines = [*(about[field] for field in FIELDS), len(keys), len(cache)]
        head = "".join(f"{line}\n" for line in lines).encode()
        right = hashlib.sha256(head + keys + cache).hexdigest() == about["sha256"]
    except ValueError, KeyError, TypeError:
        right = False
    if not right:
        raise ValueError("it is damaged: what it holds does not fit its checksum")
    return about, keys, cache


def main() -> int:
    p = argparse.ArgumentParser(description="Takes the wallet's own files out of a backup of the wallet page.")
    p.add_argument("backup", type=Path, help="the backup, <name>.ombre")
    p.add_argument("folder", type=Path, nargs="?", help="where to write the files (default: the backup's folder)")
    args = p.parse_args()
    folder = args.folder or args.backup.parent
    try:
        about, keys, cache = read_backup(args.backup.read_bytes())
        files = {folder / f"{args.backup.stem}.keys": keys} | ({folder / args.backup.stem: cache} if cache else {})
        if there := [str(file) for file in files if file.exists()]:
            raise ValueError(f"{', '.join(there)} is there already; name another folder")
        folder.mkdir(parents=True, exist_ok=True)
        for file, data in files.items():
            file.touch(mode=0o600, exist_ok=False)
            file.write_bytes(data)
    except (OSError, ValueError) as error:
        print(f"{args.backup}: {error}", file=sys.stderr)
        return 1
    name, network, exported = (
        "".join(
            letter if letter.isprintable() else "?" for letter in str(about[field])
        )  # nothing that a terminal obeys
        for field in ("name", "network", "exported")
    )
    print(f"{name}, a wallet of Ombre's {network}, saved {exported}")
    for file, data in files.items():
        print(f"{file}: {len(data):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
