"""
🥚 Kozhi Mutta Bot — Egg Tracker for 6 Friends
Friends: Jeeva, Sanjay, Suman, Karthi, Nijanthan, Prathesh

Commands:
  /start                        - Welcome
  /help                         - Show all commands
  /balance                      - Show all balances
  /buy jeeva 30                 - Jeeva bought 30 eggs
  /lend jeeva sanjay 5          - Jeeva lends 5 eggs to Sanjay
  /give jeeva sanjay 5          - Same as lend (alias)
  /eat jeeva 3                  - Jeeva ate 3 eggs (removes from balance, no debt)
  /settle jeeva sanjay          - Settle all debts between two people
  /settleall                    - Settle all debts across everyone
  /history                      - Last 10 transactions
  /summary                      - WhatsApp-ready summary message
  /undo                         - Undo last transaction
  /reset                        - Reset all data (asks confirmation)
"""

import json
import os
import logging
import asyncio
from datetime import datetime
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, ContextTypes, MessageHandler, filters
)

# ── CONFIG ────────────────────────────────────────────────────────────────────

# Use an environment variable for security, or fall back to a placeholder
BOT_TOKEN = os.getenv("BOT_TOKEN", "8648091179:AAFMUBi8iT8Hlm4aknSYVuxZKbQV66CJzQA")
DATA_FILE  = "egg_data.json"
DATA_LOCK  = asyncio.Lock()

FRIENDS = {
    "jeeva":     "Jeeva",
    "sanjay":    "Sanjay",
    "suman":     "Suman",
    "karthi":    "Karthi",
    "nijanthan": "Nijanthan",
    "prathesh":  "Prathesh",
}
NAMES = list(FRIENDS.values())

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# ── DATA HELPERS ──────────────────────────────────────────────────────────────

def empty_data():
    return {
        "balances":     {n: 0 for n in NAMES},
        "debts":        {},
        "transactions": []
    }

def load():
    if not os.path.exists(DATA_FILE):
        return empty_data()
    try:
        with open(DATA_FILE) as f:
            data = json.load(f)
    except (json.JSONDecodeError, IOError):
        logging.error("Failed to load data file. Creating fresh data.")
        return empty_data()
        
    if "debts" not in data:
        data["debts"] = {}
    return data

def save(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def resolve_name(raw: str):
    return FRIENDS.get(raw.strip().lower())

def add_debt(data, creditor, debtor, amount):
    d = data["debts"]
    if debtor in d and creditor in d[debtor]:
        existing = d[debtor][creditor]
        if existing >= amount:
            d[debtor][creditor] -= amount
            if d[debtor][creditor] == 0:
                del d[debtor][creditor]
            return
        else:
            amount -= existing
            del d[debtor][creditor]
    d.setdefault(creditor, {})
    d[creditor][debtor] = d[creditor].get(debtor, 0) + amount

def fmt_balance(data):
    lines = ["🥚 *Egg Balances*", ""]
    for name in NAMES:
        eggs = data["balances"].get(name, 0)
        emoji = "🟡" * min(eggs // 5, 8) if eggs > 0 else "⬜"
        lines.append(f"*{name}*: `{eggs}` egg{'s' if eggs != 1 else ''}  {emoji}")
    total = sum(data["balances"].get(n, 0) for n in NAMES)
    lines += ["", f"📦 _Total eggs in group: {total}_"]
    debt_lines = []
    for creditor, debtors in data.get("debts", {}).items():
        for debtor, amt in debtors.items():
            if amt > 0:
                debt_lines.append(f"  • {debtor} owes {creditor} `{amt}` egg{'s' if amt!=1 else ''}")
    if debt_lines:
        lines += ["", "📊 *Outstanding debts:*"] + debt_lines
    else:
        lines += ["", "✅ _No outstanding debts — all settled!_"]
    return "\n".join(lines)

def fmt_summary(data):
    lines = ["🥚 *Egg Balance Update*", ""]
    for name in NAMES:
        eggs = data["balances"].get(name, 0)
        lines.append(f"{name}: {eggs} egg{'s' if eggs != 1 else ''}")
    total = sum(data["balances"].get(n, 0) for n in NAMES)
    lines += ["", f"Total eggs: {total}", ""]
    debt_lines = []
    for creditor, debtors in data.get("debts", {}).items():
        for debtor, amt in debtors.items():
            if amt > 0:
                debt_lines.append(f"• {debtor} owes {creditor} {amt} egg{'s' if amt!=1 else ''}")
    if debt_lines:
        lines += ["💳 *Settle up:*"] + debt_lines + [""]
    txs = data["transactions"][-8:]
    if txs:
        lines.append("📋 *Recent transactions:*")
        for tx in reversed(txs):
            if tx["type"] == "buy":
                lines.append(f"• {tx['from']} bought {tx['amount']} eggs")
            elif tx["type"] == "lend":
                lines.append(f"• {tx['from']} lent {tx['amount']} egg{'s' if tx['amount']!=1 else ''} to {tx['to']}")
            elif tx["type"] == "eat":
                lines.append(f"• {tx['from']} ate {tx['amount']} egg{'s' if tx['amount']!=1 else ''} 🍳")
            elif tx["type"] == "settle":
                lines.append(f"• {tx['from']} settled {tx['amount']} egg{'s' if tx['amount']!=1 else ''} with {tx['to']}")
    return "\n".join(lines)

def fmt_history(transactions, n=10):
    if not transactions:
        return "📋 No transactions yet."
    lines = [f"📋 *Last {min(n, len(transactions))} transactions*", ""]
    for tx in reversed(transactions[-n:]):
        date = tx.get("date", "")[:10]
        if tx["type"] == "buy":
            lines.append(f"🛒 `{date}` — *{tx['from']}* bought `{tx['amount']}` eggs")
        elif tx["type"] == "lend":
            lines.append(f"↔️ `{date}` — *{tx['from']}* lent `{tx['amount']}` eggs to *{tx['to']}*")
        elif tx["type"] == "eat":
            lines.append(f"🍳 `{date}` — *{tx['from']}* ate `{tx['amount']}` egg{'s' if tx['amount']!=1 else ''}")
        elif tx["type"] == "settle":
            lines.append(f"✅ `{date}` — *{tx['from']}* settled `{tx['amount']}` eggs with *{tx['to']}*")
    return "\n".join(lines)

# ── COMMANDS ──────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    names_list = "\n".join(f"  • {n}" for n in NAMES)
    msg = (
        "👋 *Welcome to Kozhi Mutta Bot!* 🥚\n\n"
        f"Tracking eggs for:\n{names_list}\n\n"
        "*Quick commands:*\n"
        "`/buy jeeva 30` — Jeeva bought 30 eggs\n"
        "`/lend jeeva sanjay 5` — Jeeva lends 5 to Sanjay\n"
        "`/eat jeeva 3` — Jeeva ate 3 eggs\n"
        "`/settle jeeva sanjay` — Settle debts between two\n"
        "`/settleall` — Settle everyone at once\n"
        "`/balance` — See all balances & debts\n"
        "`/summary` — Copy-ready WhatsApp message\n"
        "`/history` — Transaction log\n"
        "`/undo` — Undo last action\n"
        "`/help` — Full command list\n\n"
        "_Names are case-insensitive. Try `/balance` now!_"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = (
        "📖 *All Commands*\n\n"
        "*Recording eggs:*\n"
        "`/buy [name] [amount]`\n"
        "  e.g. `/buy jeeva 30`\n\n"
        "*Lending eggs:*\n"
        "`/lend [from] [to] [amount]`\n"
        "  e.g. `/lend jeeva sanjay 5`\n"
        "`/give` works the same as `/lend`\n\n"
        "*Eating eggs (personal use):*\n"
        "`/eat [name] [amount]`\n"
        "  e.g. `/eat jeeva 3`\n"
        "  _(reduces balance, no debt recorded)_\n\n"
        "*Settling debts:*\n"
        "`/settle [person1] [person2]`\n"
        "  e.g. `/settle jeeva sanjay`\n"
        "`/settleall` — settle everyone\n\n"
        "*Checking:*\n"
        "`/balance` — balances + outstanding debts\n"
        "`/history` — last 10 transactions\n"
        "`/summary` — WhatsApp-ready message\n\n"
        "*Managing:*\n"
        "`/undo` — undo last transaction\n"
        "`/reset` — clear all data\n\n"
        "*Friends:* " + ", ".join(NAMES)
    )
    await update.message.reply_text(msg, parse_mode="Markdown")

async def cmd_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    async with DATA_LOCK:
        data = load()
    await update.message.reply_text(fmt_balance(data), parse_mode="Markdown")

async def cmd_buy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) != 2:
        await update.message.reply_text(
            "❌ Usage: `/buy [name] [amount]`\nExample: `/buy jeeva 30`",
            parse_mode="Markdown")
        return
    name = resolve_name(args[0])
    if not name:
        await update.message.reply_text(
            f"❌ Unknown name `{args[0]}`.\nFriends: {', '.join(NAMES)}",
            parse_mode="Markdown")
        return
    try:
        amount = int(args[1])
        if amount <= 0: raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Amount must be a positive number.")
        return
    async with DATA_LOCK:
        data = load()
        data["balances"][name] = data["balances"].get(name, 0) + amount
        data["transactions"].append({
            "type": "buy", "from": name, "amount": amount,
            "date": datetime.now().isoformat()
        })
        save(data)
    await update.message.reply_text(
        f"🛒 *{name}* bought *{amount}* egg{'s' if amount!=1 else ''}!\n\n"
        + fmt_balance(data), parse_mode="Markdown")

async def cmd_eat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) != 2:
        await update.message.reply_text(
            "❌ Usage: `/eat [name] [amount]`\nExample: `/eat jeeva 3`",
            parse_mode="Markdown")
        return
    name = resolve_name(args[0])
    if not name:
        await update.message.reply_text(
            f"❌ Unknown name `{args[0]}`.\nFriends: {', '.join(NAMES)}",
            parse_mode="Markdown")
        return
    try:
        amount = int(args[1])
        if amount <= 0: raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Amount must be a positive number.")
        return
    async with DATA_LOCK:
        data = load()
        available = data["balances"].get(name, 0)
        if available < amount:
            await update.message.reply_text(
                f"❌ *{name}* only has *{available}* eggs — can't eat *{amount}*!",
                parse_mode="Markdown")
            return
        data["balances"][name] -= amount
        data["transactions"].append({
            "type": "eat", "from": name, "amount": amount,
            "date": datetime.now().isoformat()
        })
        save(data)
    await update.message.reply_text(
        f"🍳 *{name}* ate *{amount}* egg{'s' if amount!=1 else ''}!\n"
        f"_(No debt — personal use)_\n\n"
        + fmt_balance(data), parse_mode="Markdown")

async def cmd_lend(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) != 3:
        await update.message.reply_text(
            "❌ Usage: `/lend [from] [to] [amount]`\nExample: `/lend jeeva sanjay 5`",
            parse_mode="Markdown")
        return
    frm = resolve_name(args[0])
    to  = resolve_name(args[1])
    if not frm or not to:
        bad = args[0] if not frm else args[1]
        await update.message.reply_text(
            f"❌ Unknown name `{bad}`.\nFriends: {', '.join(NAMES)}",
            parse_mode="Markdown")
        return
    if frm == to:
        await update.message.reply_text(
            f"❌ Cannot lend to yourself!\n_Use `/eat {frm.lower()} [amount]` if you consumed the eggs._",
            parse_mode="Markdown")
        return
    try:
        amount = int(args[2])
        if amount <= 0: raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Amount must be a positive number.")
        return
    async with DATA_LOCK:
        data = load()
        available = data["balances"].get(frm, 0)
        if available < amount:
            await update.message.reply_text(
                f"❌ *{frm}* only has *{available}* eggs — can't lend *{amount}*!",
                parse_mode="Markdown")
            return
        data["balances"][frm] -= amount
        data["balances"][to]   = data["balances"].get(to, 0) + amount
        add_debt(data, creditor=frm, debtor=to, amount=amount)
        data["transactions"].append({
            "type": "lend", "from": frm, "to": to, "amount": amount,
            "date": datetime.now().isoformat()
        })
        save(data)
    await update.message.reply_text(
        f"↔️ *{frm}* lent *{amount}* egg{'s' if amount!=1 else ''} to *{to}*\n"
        f"_(Debt recorded: {to} owes {frm} {amount} eggs)_\n\n"
        + fmt_balance(data), parse_mode="Markdown")

async def cmd_give(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_lend(update, ctx)

async def cmd_settle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if len(args) != 2:
        await update.message.reply_text(
            "❌ Usage: `/settle [person1] [person2]`\nExample: `/settle jeeva sanjay`",
            parse_mode="Markdown")
        return
    p1 = resolve_name(args[0])
    p2 = resolve_name(args[1])
    if not p1 or not p2:
        bad = args[0] if not p1 else args[1]
        await update.message.reply_text(
            f"❌ Unknown name `{bad}`.\nFriends: {', '.join(NAMES)}",
            parse_mode="Markdown")
        return
    async with DATA_LOCK:
        data  = load()
        debts = data.get("debts", {})
        settled = []
        amt_p2_owes = debts.get(p1, {}).get(p2, 0)
        amt_p1_owes = debts.get(p2, {}).get(p1, 0)
        if amt_p2_owes == 0 and amt_p1_owes == 0:
            await update.message.reply_text(
                f"✅ No debts between *{p1}* and *{p2}* — already settled!",
                parse_mode="Markdown")
            return
        if amt_p2_owes > 0:
            settled.append(f"{p2} repays {p1} {amt_p2_owes} eggs")
            del debts[p1][p2]
            data["transactions"].append({
                "type": "settle", "from": p2, "to": p1, "amount": amt_p2_owes,
                "date": datetime.now().isoformat()
            })
        if amt_p1_owes > 0:
            settled.append(f"{p1} repays {p2} {amt_p1_owes} eggs")
            del debts[p2][p1]
            data["transactions"].append({
                "type": "settle", "from": p1, "to": p2, "amount": amt_p1_owes,
                "date": datetime.now().isoformat()
            })
        save(data)
    detail = "\n".join(f"  ✅ {s}" for s in settled)
    await update.message.reply_text(
        f"🤝 *Settled between {p1} & {p2}!*\n{detail}\n\n"
        + fmt_balance(data), parse_mode="Markdown")

async def cmd_settleall(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    async with DATA_LOCK:
        data  = load()
        debts = data.get("debts", {})
        count = 0
        for creditor in list(debts.keys()):
            for debtor in list(debts[creditor].keys()):
                amt = debts[creditor].get(debtor, 0)
                if amt > 0:
                    data["transactions"].append({
                        "type": "settle", "from": debtor, "to": creditor, "amount": amt,
                        "date": datetime.now().isoformat()
                    })
                    count += 1
            debts[creditor] = {}
        data["debts"] = {}
        save(data)
    if count == 0:
        await update.message.reply_text("✅ Everyone is already settled — no debts!")
    else:
        await update.message.reply_text(
            f"🤝 *All debts settled!* ({count} debt{'s' if count!=1 else ''} cleared)\n\n"
            + fmt_balance(data), parse_mode="Markdown")

async def cmd_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    async with DATA_LOCK:
        data = load()
    await update.message.reply_text(fmt_history(data["transactions"]), parse_mode="Markdown")

async def cmd_summary(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    async with DATA_LOCK:
        data = load()
    await update.message.reply_text(fmt_summary(data), parse_mode="Markdown")
    await update.message.reply_text("👆 Copy the message above and paste it in your WhatsApp group!")

async def cmd_undo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    async with DATA_LOCK:
        data = load()
        if not data["transactions"]:
            await update.message.reply_text("❌ No transactions to undo.")
            return
        last = data["transactions"].pop()
        if last["type"] == "buy":
            data["balances"][last["from"]] -= last["amount"]
            desc = f"🛒 {last['from']} bought {last['amount']} eggs"
        elif last["type"] == "eat":
            data["balances"][last["from"]] += last["amount"]
            desc = f"🍳 {last['from']} ate {last['amount']} eggs"
        elif last["type"] == "lend":
            frm, to, amt = last["from"], last["to"], last["amount"]
            data["balances"][frm] += amt
            data["balances"][to]  -= amt
            # Reversing a lend (A lent to B) is done by adding debt in the opposite direction (B owes A)
            add_debt(data, creditor=to, debtor=frm, amount=amt)
            desc = f"↔️ {frm} lent {amt} eggs to {to}"
        elif last["type"] == "settle":
            add_debt(data, creditor=last["to"], debtor=last["from"], amount=last["amount"])
            desc = f"✅ Settle of {last['amount']} eggs between {last['from']} & {last['to']}"
        save(data)
    await update.message.reply_text(
        f"↩️ Undone: _{desc}_\n\n" + fmt_balance(data), parse_mode="Markdown")

pending_resets = set()

async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid in pending_resets:
        pending_resets.discard(uid)
        async with DATA_LOCK:
            save(empty_data())
        await update.message.reply_text("🔄 All data reset. Fresh start! 🥚")
    else:
        pending_resets.add(uid)
        await update.message.reply_text(
            "⚠️ This will delete *all* egg data and debts.\n"
            "Send `/reset` again to confirm.",
            parse_mode="Markdown")

async def unknown(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "❓ Unknown command. Try `/help` to see all commands.",
        parse_mode="Markdown")

# ── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start",     cmd_start))
    app.add_handler(CommandHandler("help",      cmd_help))
    app.add_handler(CommandHandler("balance",   cmd_balance))
    app.add_handler(CommandHandler("buy",       cmd_buy))
    app.add_handler(CommandHandler("eat",       cmd_eat))
    app.add_handler(CommandHandler("lend",      cmd_lend))
    app.add_handler(CommandHandler("give",      cmd_give))
    app.add_handler(CommandHandler("settle",    cmd_settle))
    app.add_handler(CommandHandler("settleall", cmd_settleall))
    app.add_handler(CommandHandler("history",   cmd_history))
    app.add_handler(CommandHandler("summary",   cmd_summary))
    app.add_handler(CommandHandler("undo",      cmd_undo))
    app.add_handler(CommandHandler("reset",     cmd_reset))
    app.add_handler(MessageHandler(filters.COMMAND, unknown))
    print("🥚 Kozhi Mutta Bot is running!")
    app.run_polling()

if __name__ == "__main__":
    main()
