#!/usr/bin/env python3.15
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
# Serves a site that bin/make_site.mjs made, on this computer only, with the headers of its _headers file applied as
# Cloudflare applies them. Standard library only; needs Python 3.15 or newer. The checks import it; run on its own, it
# serves a site that was made for an address on this computer:
#   python3.15 tests/ombre/site_server.py build/site-local            (or: uv run --python 3.15 ...)
import sys

if sys.version_info < (3, 15):
    sys.exit(f"This script needs Python 3.15 or newer; this is Python {sys.version.split()[0]}.")
import fnmatch, http.server, json, re, subprocess, threading
from pathlib import Path
from urllib.parse import urlsplit


def parse_headers(text: str) -> list[tuple[str, list[tuple[str, str | None]]]]:
    """The rules of a _headers file: a path pattern and its headers; None detaches a header that an earlier rule set."""
    rules: list[tuple[str, list[tuple[str, str | None]]]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000:
            raise ValueError(f"_headers line {number}: more than 2,000 characters")
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line.startswith("/"):
            rules.append((line.strip(), []))
        elif line.strip().startswith("! "):
            rules[-1][1].append((line.strip()[2:].strip(), None))
        else:
            name, value = line.split(":", 1)
            rules[-1][1].append((name.strip(), value.strip()))
    if len(rules) > 100:
        raise ValueError("_headers: more than 100 rules")
    return rules


def headers_for(rules, path: str) -> dict[str, str]:
    """The headers of a path: of every rule that matches, in the order of their patterns, whatever the file's order: that
    is how Cloudflare applies them. A header that two rules set gets both values."""
    result: dict[str, str] = {}
    for pattern, headers in sorted(rules, key=lambda rule: rule[0].encode()):
        if fnmatch.fnmatchcase(path, pattern):
            for name, value in headers:
                if value is None:
                    result.pop(name, None)
            for name, value in headers:
                if value is not None:
                    result[name] = f"{result[name]}, {value}" if name in result else value
    return result


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml",
        ".woff2": "font/woff2",
        ".txt": "text/plain; charset=utf-8",
        ".png": "image/png",
        ".webmanifest": "application/manifest+json",
        "": "application/octet-stream",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.server_folder), **kwargs)

    def send_head(self):
        self.asked.append(self.path)
        if urlsplit(self.path).path == "/_headers":  # Cloudflare reads this file and does not serve it
            self.send_error(404)
            return None
        return super().send_head()

    def end_headers(self):
        for name, value in headers_for(self.rules, urlsplit(self.path).path).items():
            self.send_header(name, value)
        super().end_headers()

    def log_message(self, *args):
        pass


class SiteServer:
    """Serves `folder` on 127.0.0.1:`port` while its `with` block runs; `asked` lists the paths that were asked for."""

    def __init__(self, folder: Path, port: int, header_text: str | None = None):
        self.asked: list[str] = []
        self.folder = folder
        rules = parse_headers((folder / "_headers").read_text() if header_text is None else header_text)
        handler = type(
            "SiteHandler", (Handler,), {"server_folder": folder.resolve(), "rules": rules, "asked": self.asked}
        )
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.url = f"http://127.0.0.1:{port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def make_site(node_js: str, folder: Path, settings: dict) -> subprocess.CompletedProcess:
    """Runs bin/make_site.mjs with these settings; they are kept beside the site."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    file = folder.with_name(folder.name + "-settings.json")
    file.write_text(json.dumps(settings, indent=2) + "\n")
    return subprocess.run([node_js, "bin/make_site.mjs", str(file), str(folder)], capture_output=True, text=True)


def main() -> int:
    if len(sys.argv) != 2 or not (Path(sys.argv[1]) / "_headers").is_file():
        sys.exit("usage: site_server.py <a site that bin/make_site.mjs made>")
    folder = Path(sys.argv[1])
    made_for = re.search(r'name="ombre-site" content="([^"]+)"', (folder / "index.html").read_text())[1]
    address = urlsplit(made_for)
    if address.hostname != "127.0.0.1" or not address.port:
        sys.exit(f"This site was made for {made_for}; make one for http://127.0.0.1:<port> to try it here.")
    with SiteServer(folder, address.port) as server:
        print(f"{server.url} (Ctrl+C ends it)", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
