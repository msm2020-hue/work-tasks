"""Work tasks Telegram bot.

Type any message = new task (several lines = several tasks; English or Arabic).
Tap ✅ to close a task: it leaves the list and goes into the record (/record).
Reminder with the open tasks at REMIND_HOUR:REMIND_MINUTE Riyadh, Sunday to Thursday.
"""
import html
import logging
import os
from datetime import datetime, time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from .store import TZ, Store, now

log = logging.getLogger("tasks")

HELP = (
    "📝 <b>Work tasks</b>\n\n"
    "• Send any message = a new task (Arabic or English). Several lines = several tasks.\n"
    "• Tap ✅ under a task to close it. It leaves the list and goes into the record.\n"
    "• /list - open tasks\n"
    "• /done 3 - close task 3 (also: /done 3 5 7)\n"
    "• /delete 3 - remove a task typed by mistake (not recorded)\n"
    "• /record - what you closed in the last 30 days (/record 7, /record all)\n"
    "• Reminder every Sunday-Thursday at {hh:02d}:{mm:02d} (Riyadh)."
)

DAYS_SUN_THU = (0, 1, 2, 3, 4)  # python-telegram-bot: 0 = Sunday


def esc(s):
    return html.escape(s, quote=False)


def short(s, n=28):
    return s if len(s) <= n else s[: n - 1] + "…"


def age(task):
    d = (now().date() - datetime.fromisoformat(task["added"]).date()).days
    return "" if d <= 0 else f"  <i>({d}d)</i>"


def list_message(store, title="📋 Open tasks"):
    if not store.open:
        return "✅ No open tasks.", None
    lines = [f"<b>{title} ({len(store.open)})</b>", ""]
    lines += [f"<b>{t['id']}.</b> {esc(t['text'])}{age(t)}" for t in store.open]
    buttons = [[InlineKeyboardButton(f"✅ {t['id']}. {short(t['text'])}", callback_data=f"c:{t['id']}")]
               for t in store.open[:90]]
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def record_message(store, days):
    items = store.record(days)
    when = "all time" if not days else f"last {days} days"
    if not items:
        return [f"📒 Nothing closed ({when})."]
    out, day = [f"<b>📒 Closed tasks - {when} ({len(items)})</b>"], None
    for t in items:
        closed = datetime.fromisoformat(t["closed"])
        d = closed.strftime("%a %d %b %Y")
        if d != day:
            day = d
            out.append(f"\n<b>{d}</b>")
        added = datetime.fromisoformat(t["added"]).strftime("%d %b")
        out.append(f"✔️ {esc(t['text'])}  <i>(added {added}, closed {closed.strftime('%H:%M')})</i>")
    chunks, cur = [], ""
    for line in out:  # Telegram limit is 4096 characters per message
        if len(cur) + len(line) + 1 > 3900:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks.append(cur)
    return chunks


def numbers(args):
    out = []
    for a in args:
        for part in a.replace(",", " ").split():
            if part.lstrip("#").isdigit():
                out.append(int(part.lstrip("#")))
    return out


class TaskBot:
    def __init__(self, store, chat_id, hour=11, minute=0):
        self.store, self.chat_id, self.hour, self.minute = store, chat_id, hour, minute

    async def start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        await update.effective_chat.send_message(HELP.format(hh=self.hour, mm=self.minute), parse_mode="HTML")

    async def add(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        added = self.store.add(update.effective_message.text or "")
        if not added:
            return
        names = "\n".join(f"<b>{t['id']}.</b> {esc(t['text'])}" for t in added)
        text = f"➕ Added:\n{names}\n\nOpen tasks: {len(self.store.open)}"
        buttons = [[InlineKeyboardButton(f"✅ {t['id']}. {short(t['text'])}", callback_data=f"c:{t['id']}")]
                   for t in added]
        await update.effective_message.reply_text(text, parse_mode="HTML",
                                                  reply_markup=InlineKeyboardMarkup(buttons))

    async def show(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        text, kb = list_message(self.store)
        await update.effective_chat.send_message(text, parse_mode="HTML", reply_markup=kb)

    async def done(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ids = numbers(ctx.args)
        if not ids:
            await update.effective_chat.send_message("Which task? Example: /done 3")
            return
        lines = []
        for i in ids:
            t = self.store.close(i)
            lines.append(f"✔️ Closed {i}. {esc(t['text'])}" if t else f"❓ No open task {i}")
        await update.effective_chat.send_message("\n".join(lines) + f"\n\nOpen tasks: {len(self.store.open)}",
                                                 parse_mode="HTML")

    async def delete(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ids = numbers(ctx.args)
        if not ids:
            await update.effective_chat.send_message("Which task? Example: /delete 3")
            return
        lines = []
        for i in ids:
            t = self.store.find(i)
            if t:
                self.store.open.remove(t)
                lines.append(f"🗑 Deleted {i}. {esc(t['text'])} (not recorded)")
            else:
                lines.append(f"❓ No open task {i}")
        self.store._save()
        await update.effective_chat.send_message("\n".join(lines), parse_mode="HTML")

    async def record(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        days = 30
        if ctx.args and ctx.args[0].lower() == "all":
            days = None
        elif numbers(ctx.args):
            days = numbers(ctx.args)[0]
        for chunk in record_message(self.store, days):
            await update.effective_chat.send_message(chunk, parse_mode="HTML")

    async def button(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        kind, _, tid = (q.data or "").partition(":")
        if not tid.isdigit() or not q.message or q.message.chat.id != self.chat_id:
            await q.answer()
            return
        tid = int(tid)
        if kind == "c":
            t = self.store.close(tid)
            if not t:
                await q.answer("Already closed")
                return
            await q.answer("Closed ✔️")
            await q.message.chat.send_message(
                f"✔️ Closed {tid}. {esc(t['text'])}\nOpen tasks: {len(self.store.open)}", parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Undo", callback_data=f"u:{tid}")]]))
            await self._refresh(q)
        elif kind == "u":
            t = self.store.reopen(tid)
            await q.answer("Back on the list" if t else "Not found")
            if t:
                await q.edit_message_text(f"↩️ Back on the list: {tid}. {esc(t['text'])}", parse_mode="HTML")

    async def _refresh(self, q):
        """Remove closed tasks' buttons from the message that was tapped."""
        kb = q.message.reply_markup
        if not kb:
            return
        rows = [r for r in kb.inline_keyboard
                if not (r[0].callback_data or "").startswith("c:")
                or self.store.find(int(r[0].callback_data[2:]))]
        try:
            await q.edit_message_reply_markup(InlineKeyboardMarkup(rows) if rows else None)
        except Exception:  # message too old or unchanged: harmless
            pass

    async def remind(self, ctx: ContextTypes.DEFAULT_TYPE):
        if not self.store.open:
            await ctx.bot.send_message(self.chat_id, "☀️ Good morning! No open tasks today.")
            return
        text, kb = list_message(self.store, title="☀️ Good morning! Open tasks")
        await ctx.bot.send_message(self.chat_id, text, parse_mode="HTML", reply_markup=kb)


async def on_error(update, ctx: ContextTypes.DEFAULT_TYPE):
    log.error("error", exc_info=ctx.error)
    if isinstance(update, Update) and update.effective_chat:
        try:
            await update.effective_chat.send_message(f"⚠️ Something failed: {ctx.error}")
        except Exception:
            pass


def build(token, chat_id, store, hour, minute):
    bot = TaskBot(store, chat_id, hour, minute)
    app = Application.builder().token(token).build()
    me = filters.Chat(chat_id=chat_id)
    app.add_handler(CommandHandler(["start", "help"], bot.start, filters=me))
    app.add_handler(CommandHandler(["list", "tasks"], bot.show, filters=me))
    app.add_handler(CommandHandler("done", bot.done, filters=me))
    app.add_handler(CommandHandler("delete", bot.delete, filters=me))
    app.add_handler(CommandHandler("record", bot.record, filters=me))
    app.add_handler(CallbackQueryHandler(bot.button))
    app.add_handler(MessageHandler(me & filters.TEXT & ~filters.COMMAND, bot.add))
    app.add_error_handler(on_error)
    app.job_queue.run_daily(bot.remind, time(hour, minute, tzinfo=TZ), days=DAYS_SUN_THU, name="remind")
    return app, bot


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app, _ = build(os.environ["TELEGRAM_TOKEN"], int(os.environ["TELEGRAM_CHAT_ID"]),
                   Store(os.environ.get("TASKS_FILE", "data/tasks.json")),
                   int(os.environ.get("REMIND_HOUR", "11")), int(os.environ.get("REMIND_MINUTE", "0")))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
