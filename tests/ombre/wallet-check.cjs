"use strict";
// Drives Ombre's WebAssembly wallet (dist/, built by bin/build_all.sh) for tests/ombre/commit-4.5-check.py, which
// runs a private Ombre testnet and Ombre's own wallet (ombre-wallet-rpc) and writes the plan this script follows:
//     node tests/ombre/wallet-check.cjs <plan.json> <seen.json>
// It does each step and writes what it saw to seen.json after every step; the check judges all of it. It needs the
// web wallet's node_modules (npm ci). Amounts are written as strings of atomic units.
const fs = require("fs");
const path = require("path");

const plan = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const seenPath = process.argv[3];
const ombre = require(path.join(plan.web_wallet, "dist", "index.js"));
const { MoneroNetworkType, MoneroUtils } = ombre;

const NETWORK = { mainnet: MoneroNetworkType.MAINNET, testnet: MoneroNetworkType.TESTNET,
                  stagenet: MoneroNetworkType.STAGENET };
const seen = { steps: [] };

function save() {
  const text = JSON.stringify(seen, (key, value) => typeof value === "bigint" ? value.toString() : value, 1);
  fs.writeFileSync(seenPath + ".tmp", text);
  fs.renameSync(seenPath + ".tmp", seenPath);
}

async function step(name, fn) {
  const started = Date.now();
  console.log(`${new Date().toTimeString().slice(0, 8)} ${name}`);
  await fn();
  seen.steps.push({ name, seconds: (Date.now() - started) / 1000 });
  save();
}

function message(e) {
  return e && e.message ? String(e.message) : String(e);
}

async function keysWallet(network, spend) {
  return ombre.createWalletKeys({ networkType: NETWORK[network], privateSpendKey: spend });
}

async function main() {
  await step("library version and amounts", async () => {
    seen.version = ombre.getVersion();
    seen.units = {
      au_per_xmr: MoneroUtils.AU_PER_XMR,
      to_omb: plan.units.to_omb.map((au) => MoneroUtils.atomicUnitsToXmr(BigInt(au))),
      to_au: plan.units.to_au.map((omb) => MoneroUtils.xmrToAtomicUnits(omb)),
    };
  });

  await step("keys wallets: keys, addresses and seeds of every network", async () => {
    seen.keys = [];
    for (const k of plan.keys) {
      const w = await keysWallet(k.network, k.spend);
      // keys wallets leave integrated addresses to MoneroUtils (monero-ts: "TODO")
      const integrated = await MoneroUtils.getIntegratedAddress(NETWORK[k.network], await w.getPrimaryAddress(),
                                                                k.payment_id);
      const seed = await w.getSeed();
      const restored = await ombre.createWalletKeys({ networkType: NETWORK[k.network], seed });
      const sub = [];
      for (const [account, index] of plan.subaddresses) sub.push([account, index, await w.getAddress(account, index)]);
      seen.keys.push({
        network: k.network, spend: k.spend,
        view: await w.getPrivateViewKey(), public_spend: await w.getPublicSpendKey(),
        public_view: await w.getPublicViewKey(), primary: await w.getPrimaryAddress(), subaddresses: sub,
        integrated: integrated.getIntegratedAddress(), integrated_payment_id: integrated.getPaymentId(),
        seed, seed_language: await w.getSeedLanguage(),
        restored_spend: await restored.getPrivateSpendKey(), restored_primary: await restored.getPrimaryAddress(),
      });
      await restored.close();
      await w.close();
    }
    const r = await ombre.createWalletKeys({ networkType: MoneroNetworkType.TESTNET });   // random, thrown away
    seen.random = { spend: await r.getPrivateSpendKey(), primary: await r.getPrimaryAddress(),
                    words: (await r.getSeed()).split(" ").length };
    await r.close();
  });

  await step("address validation", async () => {
    seen.validate = [];
    for (const [address, network] of plan.validate) {
      let error = null;
      try {
        await MoneroUtils.validateAddress(address, NETWORK[network]);
      } catch (e) {
        error = message(e);
      }
      seen.validate.push({ address, network, error });
    }
  });

  const daemon = await ombre.connectToDaemonRpc(plan.daemon);          // the restricted RPC port, as a public node
  const miner = await ombre.connectToDaemonRpc(plan.daemon_mining);    // the node operator's own port
  async function mineTo(height) {
    while ((await miner.getHeight()) < height) {
      const t = await miner.getBlockTemplate(plan.burn_address, 0);
      await miner.submitBlock(t.getBlockTemplateBlob());                // --fixed-difficulty 1: any nonce does
    }
  }

  await step("daemon RPC client", async () => {
    const info = await daemon.getInfo();
    const block1 = await daemon.getBlockByHeight(1);
    const fee = await daemon.getFeeEstimate();
    const fork = await daemon.getHardForkInfo();
    seen.daemon = {
      height: info.getHeight(), network_type: info.getNetworkType(), restricted: info.getIsRestricted(),
      block1_hash: block1.getHash(), block1_miner_tx: block1.getMinerTxHash(),
      block1_outputs: block1.getMinerTx().getOutputs().length, fee: fee.getFee(), hard_fork: fork.getVersion(),
    };
  });

  await step("daemon RPC client: block 1's amounts, and amounts above 2^53 atomic units", async () => {
    const [binary] = await daemon.getBlocksByHeight([1]);                      // get_blocks_by_height.bin
    const claims = await daemon.getTx(plan.claims_tx_hash);                   // get_transactions, as_json
    const block = ombre.MoneroDaemonRpc.convertRpcBlock({ block_header: { height: 1 }, json: plan.big.block_json });
    const tx = new ombre.MoneroTx();
    ombre.MoneroDaemonRpc.convertRpcTx({ as_json: plan.big.tx_json }, tx);
    seen.amounts = {
      binary_block1: binary.getMinerTx().getOutputs().map((o) => o.getAmount()),
      claims_tx: claims.getOutputs().map((o) => o.getAmount()),
      big_block_json: block.getMinerTx().getOutputs().map((o) => o.getAmount()),
      big_tx_json: tx.getOutputs().map((o) => o.getAmount()),
    };
  });

  let a;
  await step("full wallet A, restored from keys: sync from block 0", async () => {
    a = await ombre.createWalletFull({
      networkType: MoneroNetworkType.TESTNET, password: plan.password, privateSpendKey: plan.a.spend,
      restoreHeight: 0, server: { uri: plan.daemon }, proxyToWorker: true,
    });
    await a.sync();
    const incoming = await a.getTransfers({ isIncoming: true });
    const integrated = await a.getIntegratedAddress(undefined, plan.payment_id);
    seen.a_first = {
      primary: await a.getPrimaryAddress(), integrated: integrated.getIntegratedAddress(),
      height: await a.getHeight(), daemon_height: await daemon.getHeight(),
      balance: await a.getBalance(), unlocked: await a.getUnlockedBalance(),
      incoming: incoming.map((t) => ({ amount: t.getAmount(), height: t.getTx().getHeight(), tx: t.getTx().getHash(),
                                       miner_tx: t.getTx().getIsMinerTx(), account: t.getAccountIndex(),
                                       subaddress: t.getSubaddressIndex() })),
    };
  });

  await step(`mine to height ${plan.unlock_height}: the claims unlock`, async () => {
    await mineTo(plan.unlock_height);
    await a.sync();
    seen.a_unlocked = { height: await a.getHeight(), balance: await a.getBalance(),
                        unlocked: await a.getUnlockedBalance() };
  });

  await step("A sends to a subaddress of wallet B (ombre-wallet-rpc)", async () => {
    const tx = await a.createTx({ accountIndex: 0, address: plan.b.subaddress, amount: BigInt(plan.amount_ab),
                                  relay: true });
    seen.ab = { hash: tx.getHash(), fee: tx.getFee(), key: tx.getKey(), relayed: tx.getIsRelayed(),
                height_sent: await daemon.getHeight() };
    await mineTo(seen.ab.height_sent + 1);
  });

  let b;
  await step("wallet B (ombre-wallet-rpc, through the library's RPC client) sends to A's integrated address", async () => {
    b = await ombre.connectToWalletRpc(plan.b.rpc);
    await b.sync();
    const tx = await b.createTx({ accountIndex: 0, address: plan.a.integrated, amount: BigInt(plan.amount_ba),
                                  relay: true });
    seen.ba = { hash: tx.getHash(), fee: tx.getFee(), height_sent: await daemon.getHeight() };
    await mineTo(seen.ba.height_sent + 1 + plan.spendable_age);
  });

  await step("A syncs: the payment from B, unlocked, with its payment ID", async () => {
    await a.sync();
    const incoming = await a.getTxs({ isIncoming: true, isConfirmed: true });
    const outgoing = await a.getTxs({ hash: seen.ab.hash });
    seen.a_final = {
      height: await a.getHeight(), balance: await a.getBalance(), unlocked: await a.getUnlockedBalance(),
      incoming: incoming.map((t) => ({ hash: t.getHash(), height: t.getHeight(), amount: t.getIncomingAmount(),
                                       payment_id: t.getPaymentId(), miner_tx: t.getIsMinerTx() })),
      outgoing: outgoing.map((t) => ({ hash: t.getHash(), height: t.getHeight(), fee: t.getFee(),
                                       amount: t.getOutgoingAmount(), confirmed: t.getIsConfirmed() })),
    };
    await b.sync();
    seen.b_final = { balance: await b.getBalance(), unlocked: await b.getUnlockedBalance() };
  });

  await step("save A, reopen it from its data, and refuse a wrong password", async () => {
    const [keysData, cacheData] = await a.getData();
    seen.data_bytes = [keysData.byteLength, cacheData.byteLength];
    await a.close();
    const reopened = await ombre.openWalletFull({ networkType: MoneroNetworkType.TESTNET, password: plan.password,
                                                  keysData, cacheData, server: { uri: plan.daemon },
                                                  proxyToWorker: true });
    seen.reopened = { primary: await reopened.getPrimaryAddress(), height: await reopened.getHeight(),
                      balance: await reopened.getBalance() };
    await reopened.sync();
    seen.reopened.synced_balance = await reopened.getBalance();
    await reopened.close();
    try {
      const wrong = await ombre.openWalletFull({ networkType: MoneroNetworkType.TESTNET, password: "not " + plan.password,
                                                 keysData, cacheData, proxyToWorker: true });
      seen.wrong_password = "opened";
      await wrong.close();
    } catch (e) {
      seen.wrong_password = "refused: " + message(e);
    }
  });
  seen.done = true;
  save();
}

main().then(async () => {
  await ombre.shutdown();
  process.exit(0);
}, async (e) => {
  seen.error = (e && e.stack) ? String(e.stack) : message(e);
  save();
  console.log(`ERROR ${seen.error}`);
  try {
    await ombre.shutdown();
  } finally {
    process.exit(1);
  }
});
