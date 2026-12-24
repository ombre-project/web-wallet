# Hosting the wallet page

The page is a folder of files: a web host only hands them out, and every visitor's wallet runs in the visitor's own
browser. It needs one thing more, an Ombre node that browsers can reach over HTTPS. This guide puts the page on
Cloudflare and the node on a server of your own, for the testnet first.

| Part | Address in this guide | Where it runs |
| --- | --- | --- |
| the page | `https://wallet.example.org` | Cloudflare, as static files; nothing of it runs there |
| the node | `https://node.example.org` | your server: nginx in front of `ombred` |

You need a domain whose DNS is at Cloudflare, a server with Debian or Ubuntu and a public address, Ombre's programs on
that server, and this repository, built (`bin/build_all.sh`).

`bin/make_site.mjs` makes the site and the settings of both hosts from one file, so that they fit each other: the page
may talk to its nodes only, and the nodes answer pages of the site's address only.

## 1. Make the site

Copy `site/config.example.json`, for example to `../wallet-testnet.json`, and put your addresses in: `network`
(`testnet`), `site`, `nodes` (one or more; the page takes the next one when one does not answer) and `explorer` (the
address of a block explorer, or `""`). Addresses have no path and no slash at the end. Then, in this folder:

```bash
npm run build_site
node bin/make_site.mjs ../wallet-testnet.json
(cd build/site && sha256sum -c SHA256SUMS)
```

`build/site` is the page; `build/site-hosting` has `wrangler.jsonc` for Cloudflare, and `ombred-<node>.conf` and
`nginx-<node>.conf` for the server. If a node's address has a port, the port is part of these names, as in
`nginx-node.example.org-8443.conf`. The page shows the commit that it was built from, so build it from a commit,
without changes in the folder.

## 2. The node: ombred

Copy `ombred-node.example.org.conf` to the server and start the node with it:

```bash
ombred --config-file ombred-node.example.org.conf --non-interactive
```

If the node has a configuration file already, such as `/etc/ombred.conf` of `utils/systemd/ombred.service`, add the
lines to that file instead. They open ombred's restricted RPC on 127.0.0.1, port 29749 on testnet, and allow the
page's address. The unrestricted RPC port stays on 127.0.0.1 as well: nothing outside the server may reach it.

```bash
curl -s http://127.0.0.1:29749/get_info | grep -E '"(height|nettype|restricted|synchronized)"'
```

Expected: the chain's height, `"testnet"`, `"restricted": true`, and `"synchronized": true` once the node has the
chain.

## 3. The node: nginx and a certificate

In Cloudflare's DNS, add an `A` record (and an `AAAA` record, if the server has IPv6) for `node`, with the server's
address, set to **DNS only**. The node's traffic then goes straight to the server, and nginx sees who asks, which it
needs to give every client its share. On the server, open ports 80 and 443, and:

```bash
sudo apt install nginx certbot python3-certbot-nginx
sudo cp nginx-node.example.org.conf /etc/nginx/sites-available/
sudo ln -s /etc/nginx/sites-available/nginx-node.example.org.conf /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d node.example.org
```

certbot gets the certificate, adds the HTTPS part to the file, and renews it by itself. If the node's address has a
port, the file says what to add to certbot's line. nginx gives every client 20 requests a second, with 200 saved up, and
20 connections; a wallet that scans the chain needs fewer than 5 a second. Behind nginx, all clients come to ombred from
one address, 127.0.0.1. So the settings of step 2 switch ombred's own ban off, which would shut out everybody for one
client's mistake, and raise its limit of connections from one address.

## 4. The page: Cloudflare

Wrangler, Cloudflare's program, uploads the site. It needs Node.js 22.19 or newer, which is newer than Debian 13's:
take the LTS version from <https://nodejs.org/en/download>. In `build/site-hosting`:

```bash
npx wrangler@4 login
npx wrangler@4 deploy
```

`login` opens the browser and asks for your Cloudflare account. `deploy` uploads the files, makes the DNS record and
the certificate for `wallet.example.org`, and keeps the page away from Cloudflare's `workers.dev` addresses, which the
nodes would not answer. Cloudflare reads `build/site/_headers` and sends its headers with every file.

Wrangler may recommend `cf`, Cloudflare's newer program. It is not needed here: it would want a project of its own
around these files, and Cloudflare maintains Wrangler until the middle of 2028.

Leave Cloudflare's additions for web pages off for this address (Rocket Loader, Web Analytics, Email Address
Obfuscation, Bot Fight Mode). The headers forbid scripts from elsewhere and say `no-transform`, so such an addition
would only break something.

## 5. Check it

```bash
python3.15 bin/check_site.py build/site
```

It takes the addresses from `build/site`, downloads the site and compares every file and its headers with what you
made, and asks the nodes what a browser will ask them. Expected: a line with `OK` for each point, and at the end
`EVERYTHING IS RIGHT`; a line with `WRONG` says what is not, and what to look at.

Then open the page, create a wallet, send it some testnet coins, send them back, lock it and open it again.

## Nodes that visitors add

Under Settings, Nodes, visitors can add nodes of their own. The wallet tries those first, and your nodes when none of
them answers. It refuses a node whose block 0 is not that of the page's network. For a visitor's node to be of use, two
things must be right:

- its address starts with `https://`, or with `http://127.0.0.1` or `http://localhost` for a node on the visitor's own
  computer. Browsers let a page that came over HTTPS ask no others.
- its ombred allows your page's address. A visitor with a testnet node on their own computer starts it so, and adds
  `http://127.0.0.1:29749` to the page:

```bash
ombred --testnet --rpc-restricted-bind-port 29749 --rpc-access-control-origins https://wallet.example.org
```

The browser may ask such a visitor whether the page may reach other programs on this device; the node is meant.

This needs nothing from you. `bin/make_site.mjs` puts the wallet program into the site twice, with different headers:
`worker.<hash>.js` may ask your nodes only, and it is the one that runs for everybody who has not added a node;
`free-worker.<hash>.js` may ask any node.

## On a phone

Chrome and Opera offer to install the page, and Firefox on Android to add it to the home screen, where it opens like an
app. It stays the same page: it has no service worker, which could keep an old version alive, so every start takes the
version that you have deployed. Without a connection it does not open.

## Later

- A new version: build the new commit, make the site again, look at it here, and `npx wrangler@4 deploy`. Files whose
  content changed have new names, so browsers take the new version at the next visit. To go back, deploy the site of
  the commit before.
- The main network: a second settings file with `"network": "mainnet"` and other addresses, and a folder of its own, so
  that the testnet's site stays: `node bin/make_site.mjs ../wallet-mainnet.json build/site-mainnet`. Then take
  `build/site-mainnet` and `build/site-mainnet-hosting` through steps 2 to 5; ombred's port is 19749. One server can run
  both nodes, each with its own ombred and its own files. Wallets of the testnet page stay in the visitors' browsers
  under its own address.

## Who can touch the coins

Visitors trust whoever can change the page: a changed page could send their 25 words or keys elsewhere. So protect the
Cloudflare account and the domain's account with two-factor authentication, give nobody a token that can deploy, build
only from published commits, and publish the `SHA256SUMS` of each version with its commit, so that others can build
the same commit and compare. The page itself tells visitors to keep only small amounts in it.

The node cannot take coins. It sees its clients' internet addresses, the blocks that they ask for, the payments that
they send, and the transactions whose proofs they make or check, but not their addresses or balances; `access_log off`
in the nginx settings keeps nginx from writing them down.
