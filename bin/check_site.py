#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Compares the wallet page that a host serves with the one that bin/make_site.mjs made, and asks its nodes what the page
# will ask them. Standard library only; needs Python 3.15 or newer.
#
#   python3.15 bin/check_site.py build/site            (or: uv run --python 3.15 bin/check_site.py build/site)
#
# It takes the addresses of the site and its nodes from build/site/index.html. For the site: every file of SHA256SUMS
# arrives as it was made, with its own headers of _headers, and nothing was put into it on the way; the manifest and the
# icons for a phone's home screen are among them. For every node: it answers, it has block 0 of the page's network and is
# up to date, it allows the page's address and no other, and it takes no unrestricted calls. Exit code: 0 when
# everything is right, 1 when anything is not.
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This script needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import argparse, hashlib, json, re, ssl, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "ombre"))
from site_server import headers_for, parse_headers

# by network, as the page knows them: nodes of other coins call their networks mainnet and testnet too
BLOCK_0 = dict(re.findall(r'^  (\w+): "([0-9a-f]{64})",$', (ROOT / "site/src/worker.ts").read_text(), re.M))
wrong = 0


def tell(ok: bool, what: str, why: str = "") -> None:
    global wrong
    wrong += not ok
    print(f"{'OK   ' if ok else 'WRONG'} {what}" + (f": {why}" if why and not ok else ""), flush=True)


def ask(url: str, context, body: bytes | None = None, headers: dict | None = None, method: str | None = None):
    """The status, headers and body of an answer; status 0 and the reason if there is none."""
    request = urllib.request.Request(
        url, body, {"User-Agent": "Mozilla/5.0 (Ombre site check)", **(headers or {})}, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=60, context=context) as answer:
            return answer.status, answer.headers, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()
    except (OSError, ValueError) as error:
        return 0, {}, str(getattr(error, "reason", error)).encode()


def check_files(folder: Path, site: str, context) -> None:
    rules = parse_headers((folder / "_headers").read_text())
    different, unlike = [], []
    names = dict(line.split("  ")[::-1] for line in (folder / "SHA256SUMS").read_text().splitlines())
    names.pop("_headers")  # the host reads it and does not serve it
    for name, digest in names.items():
        path = "/" if name == "index.html" else f"/{name}"
        status, headers, body = ask(site + path, context)
        if status != 200:
            different.append(f"{name}: {f'status {status}' if status else body.decode()}")
            continue
        if hashlib.sha256(body).hexdigest() != digest:
            different.append(f"{name}: not the file that was made")
        for header, value in headers_for(rules, path).items():
            if (got := headers.get(header)) != value:
                unlike.append(f"{name}: {header} is {got!r}")
    tell(not different, f"{len(names)} files of {site} are the ones that were made", "; ".join(different[:4]))
    if not different:
        tell(not unlike, "each comes with the headers of _headers", "; ".join(unlike[:4]))


def check_node(node: str, site: str, network: str, context) -> None:
    rpc = lambda method, **more: json.dumps({"jsonrpc": "2.0", "id": "0", "method": method} | more).encode()
    question = rpc("get_info")
    kind = {"Content-Type": "application/json"}
    status, headers, body = ask(f"{node}/json_rpc", context, question, {"Origin": site, **kind})
    try:
        about = json.loads(body)["result"]
    except ValueError, KeyError, TypeError:
        tell(False, f"{node} answers", f"status {status}" if status else body.decode())
        return
    _, _, body = ask(f"{node}/json_rpc", context, rpc("on_get_block_hash", params=[0]), kind)
    same_name, same_chain = about.get("nettype") == network, BLOCK_0[network].encode() in body
    tell(
        same_name and same_chain,
        f"{node} is a node of Ombre's {network}, at block {about['height']:,}",
        "its block 0 is that of another coin" if same_name else f"it is on {about.get('nettype')}",
    )
    if not (same_name and same_chain):
        return
    tell(about.get("synchronized") is True, "  it has the whole chain", "it is still catching up with the network")
    allowed = headers.get("Access-Control-Allow-Origin")
    tell(
        allowed == site,
        f"  it answers pages of {site}",
        f"it allows {allowed!r}: rpc-access-control-origins in ombred's settings",
    )
    before = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    _, headers, _ = ask(f"{node}/getblocks.bin", context, None, {"Origin": site, **before}, "OPTIONS")
    tell(
        headers.get("Access-Control-Allow-Origin") == site
        and "content-type" in (headers.get("Access-Control-Allow-Headers") or "").lower(),
        "  it answers the question that browsers ask first",
        str(dict(headers)),
    )
    _, headers, _ = ask(f"{node}/json_rpc", context, question, {"Origin": "https://elsewhere.example.org", **kind})
    tell(
        headers.get("Access-Control-Allow-Origin") is None,
        "  it answers no other pages",
        f"it allows {headers.get('Access-Control-Allow-Origin')!r}",
    )
    _, _, body = ask(f"{node}/json_rpc", context, rpc("get_connections"), kind)
    tell(
        about.get("restricted") is True and b'"connections"' not in body,
        "  it takes no unrestricted calls: this is ombred's restricted port",
        "the unrestricted RPC port is open to everybody: close it now",
    )


def main() -> int:
    p = argparse.ArgumentParser(
        description="Compares a hosted wallet page with the one that was made, and asks its nodes."
    )
    p.add_argument("folder", nargs="?", default="build/site", help="what bin/make_site.mjs made (default build/site)")
    p.add_argument("--cafile", help="a file with certificates to trust besides the system's")
    args = p.parse_args()
    folder = Path(args.folder)
    if not (folder / "SHA256SUMS").is_file():
        sys.exit(f"{folder} is not a site that bin/make_site.mjs made")
    html = (folder / "index.html").read_text()
    of = lambda name: re.search(rf'<meta name="ombre-{name}" content="([^"]*)">', html)[1]
    context = ssl.create_default_context()
    if args.cafile:
        context.load_verify_locations(args.cafile)
    check_files(folder, of("site"), context)
    for node in of("nodes").split():
        check_node(node, of("site"), of("network"), context)
    print("EVERYTHING IS RIGHT" if not wrong else f"{wrong} WRONG")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
