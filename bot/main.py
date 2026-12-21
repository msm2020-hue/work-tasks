"""Work tasks Telegram bot.

Type any message = new task (several lines = several tasks; English or Arabic).
Tap ✅ to close a task: it leaves the list and goes into the record (/record).
Reminder with the open tasks at REMIND_HOUR:REMIND_MINUTE Riyadh, Sunday to Thursday.
"""
import html
import logging
import os
from datetime import datetime, time

from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup,
                      Update)
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from .store import TZ, Store, now

log = logging.getLogger("tasks")

HELP = (
    "📝 <b>Work tasks</b>\n\n"
    "Use the buttons at the bottom of the chat:\n"
    "📋 <b>Tasks</b> - open tasks. Tap ✅ to close one, ✏️ to change its person or delete it.\n"
    "👤 <b>People</b> - open tasks of one person.\n"
    "📒 <b>Record</b> - what you closed.\n\n"
    "To add a task, just type it (Arabic or English) and send. Then tap who it is with.\n"
    "Several lines = several tasks.\n"
    "⏰ Reminder every Sunday-Thursday at {hh:02d}:{mm:02d} (Riyadh).\n\n"
    "<i>Typed commands still work:</i>\n"
    "• With whom: add / and the name at the end, e.g. <code>Send the report / Ahmed</code> "
    "or <code>ارسال التقرير / أحمد</code>\n"
    "• /list - open tasks (/list Ahmed - only tasks with Ahmed)\n"
    "• /who 3 Ahmed - set who task 3 is with (/who 3 = remove the name)\n"
    "• /done 3 - close task 3 (also: /done 3 5 7)\n"
    "• /delete 3 - remove a task typed by mistake (not recorded)\n"
    "• /record 7, /record all, /record Ahmed - what you closed"
)

DAYS_SUN_THU = (0, 1, 2, 3, 4)  # python-telegram-bot: 0 = Sunday


def esc(s):
    return html.escape(s, quote=False)


def short(s, n=28):
    return s if len(s) <= n else s[: n - 1] + "…"


def who(task):
    return f"  👤 <b>{esc(task['who'])}</b>" if task.get("who") else ""


B_TASKS, B_PEOPLE, B_RECORD, B_HELP = "📋 Tasks", "👤 People", "📒 Record", "❓ Help"
MENU = ReplyKeyboardMarkup([[KeyboardButton(B_TASKS), KeyboardButton(B_PEOPLE)],
                            [KeyboardButton(B_RECORD), KeyboardButton(B_HELP)]],
                           resize_keyboard=True, is_persistent=True,
                           input_field_placeholder="Type a new task...")


def ikb(rows):
    return InlineKeyboardMarkup([r for r in rows if r])


def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def label(task):
    name = f" ({task['who']})" if task.get("who") else ""
    return f"✅ {task['id']}. {short(task['text'] + name)}"


def same(a, b):
    return a.strip().casefold() == b.strip().casefold()


def age(task):
    d = (now().date() - datetime.fromisoformat(task["added"]).date()).days
    return "" if d <= 0 else f"  <i>({d}d)</i>"


def list_message(store, title="📋 Open tasks", person=None):
    tasks = [t for t in store.open if not person or same(t.get("who", ""), person)]
    if not tasks:
        return (f"✅ No open tasks with {esc(person)}." if person else "✅ No open tasks."), None
    if person:
        title += f" with {esc(person)}"
    lines = [f"<b>{title} ({len(tasks)})</b>", ""]
    lines += [f"<b>{t['id']}.</b> {esc(t['text'])}{who(t)}{age(t)}" for t in tasks]
    return "\n".join(lines), ikb(task_rows(tasks))


def task_rows(tasks):
    """One row per task: [✅ close] [✏️ change]."""
    return [[btn(label(t), f"c:{t['id']}"), btn("✏️", f"m:{t['id']}")] for t in tasks[:90]]


def record_message(store, days, person=None):
    items = [t for t in store.record(days) if not person or same(t.get("who", ""), person)]
    when = "all time" if not days else f"last {days} days"
    if person:
        when += f", with {esc(person)}"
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
        out.append(f"✔️ {esc(t['text'])}{who(t)}  <i>(added {added}, closed {closed.strftime('%H:%M')})</i>")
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
        self.waiting_name = None  # task number waiting for a typed name

    def people_rows(self, prefix, extra=()):
        """Buttons with the recent people, two per row; prefix + ':' + person number."""
        people = self.store.recent_people()
        rows = [[btn(f"👤 {short(n, 20)}", f"{prefix}:{i}") for i, n in people[k:k + 2]]
                for k in range(0, len(people), 2)]
        return rows + [list(extra)] if extra else rows

    def who_picker(self, tid):
        return ikb(self.people_rows(f"p:{tid}") +
                   [[btn("✏️ New name", f"n:{tid}"), btn("🚫 No one", f"x:{tid}")]])

    async def start(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        await update.effective_chat.send_message(HELP.format(hh=self.hour, mm=self.minute), parse_mode="HTML",
                                                 reply_markup=MENU)

    async def text(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        """Any typed message: a menu button, a name we asked for, or new task(s)."""
        msg = (update.effective_message.text or "").strip()
        if msg == B_TASKS:
            self.waiting_name = None
            return await self.send_list(update.effective_chat)
        if msg == B_PEOPLE:
            self.waiting_name = None
            return await self.people_menu(update.effective_chat)
        if msg == B_RECORD:
            self.waiting_name = None
            return await self.record_menu(update.effective_chat)
        if msg == B_HELP:
            self.waiting_name = None
            return await self.start(update, ctx)
        if self.waiting_name is not None and "\n" not in msg:
            tid, self.waiting_name = self.waiting_name, None
            t = self.store.set_who(tid, msg)
            if t:
                return await update.effective_chat.send_message(
                    f"👤 {tid}. {esc(t['text'])} - with <b>{esc(msg)}</b>", parse_mode="HTML",
                    reply_markup=ikb([[btn(label(t), f"c:{tid}"), btn("✏️", f"m:{tid}")]]))
        self.waiting_name = None
        await self.add(update, ctx)

    async def add(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        added = self.store.add(update.effective_message.text or "")
        if not added:
            return
        if len(added) == 1 and not added[0].get("who"):
            t = added[0]
            await update.effective_message.reply_text(
                f"➕ Added <b>{t['id']}.</b> {esc(t['text'])}\n\nWith whom? 👇", parse_mode="HTML",
                reply_markup=self.who_picker(t["id"]))
            return
        names = "\n".join(f"<b>{t['id']}.</b> {esc(t['text'])}{who(t)}" for t in added)
        text = f"➕ Added:\n{names}\n\nOpen tasks: {len(self.store.open)}\n<i>✏️ = set who it is with</i>"
        await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=ikb(task_rows(added)))

    async def send_list(self, chat, person=None):
        text, kb = list_message(self.store, person=person)
        await chat.send_message(text, parse_mode="HTML", reply_markup=kb)

    async def people_menu(self, chat):
        rows = self.people_rows("f")
        if not rows:
            return await chat.send_message("No names yet. Add a task and tap who it is with.")
        await chat.send_message("👤 Whose tasks?", reply_markup=ikb(rows + [[btn("🚫 No name", "f:-")]]))

    async def record_menu(self, chat):
        rows = [[btn("7 days", "r:7"), btn("30 days", "r:30"), btn("All", "r:all")]]
        rows += self.people_rows("rp")
        await chat.send_message("📒 Which record?", reply_markup=ikb(rows))

    async def send_record(self, chat, days, person=None):
        for chunk in record_message(self.store, days, person):
            await chat.send_message(chunk, parse_mode="HTML")

    async def show(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        person = " ".join(ctx.args or []).strip() or None
        await self.send_list(update.effective_chat, person)

    async def set_who(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        args = ctx.args or []
        if not args or not args[0].lstrip("#").isdigit():
            await update.effective_chat.send_message("Example: /who 3 Ahmed")
            return
        tid, name = int(args[0].lstrip("#")), " ".join(args[1:]).strip()
        t = self.store.set_who(tid, name)
        if not t:
            msg = f"❓ No open task {tid}"
        elif name:
            msg = f"👤 {tid}. {esc(t['text'])} - with <b>{esc(name)}</b>"
        else:
            msg = f"👤 {tid}. {esc(t['text'])} - name removed"
        await update.effective_chat.send_message(msg, parse_mode="HTML")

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

    def _delete(self, tid):
        t = self.store.find(tid)
        if t:
            self.store.open.remove(t)
            self.store._save()
        return t

    async def delete(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ids = numbers(ctx.args)
        if not ids:
            await update.effective_chat.send_message("Which task? Example: /delete 3")
            return
        lines = []
        for i in ids:
            t = self._delete(i)
            lines.append(f"🗑 Deleted {i}. {esc(t['text'])} (not recorded)" if t else f"❓ No open task {i}")
        await update.effective_chat.send_message("\n".join(lines), parse_mode="HTML")

    async def record(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not ctx.args:
            return await self.record_menu(update.effective_chat)
        days, args = 30, list(ctx.args)
        if args[0].lower() == "all":
            days, args = None, args[1:]
        elif args[0].isdigit():
            days, args = int(args[0]), args[1:]
        else:
            days = None  # /record Ahmed = everything closed with Ahmed
        await self.send_record(update.effective_chat, days, " ".join(args).strip() or None)

    async def button(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        parts = (q.data or "").split(":")
        if not q.message or q.message.chat.id != self.chat_id or len(parts) < 2:
            await q.answer()
            return
        kind, chat = parts[0], q.message.chat
        arg = parts[1]
        if kind == "r":
            await q.answer()
            return await self.send_record(chat, None if arg == "all" else int(arg))
        if kind == "rp":
            await q.answer()
            return await self.send_record(chat, None, self.store.person(int(arg)))
        if kind == "f":
            await q.answer()
            if arg == "-":
                tasks = [t for t in self.store.open if not t.get("who")]
                if not tasks:
                    return await chat.send_message("✅ No open tasks without a name.")
                lines = ["<b>📋 Open tasks without a name</b>", ""]
                lines += [f"<b>{t['id']}.</b> {esc(t['text'])}{age(t)}" for t in tasks]
                return await chat.send_message("\n".join(lines), parse_mode="HTML", reply_markup=ikb(task_rows(tasks)))
            return await self.send_list(chat, self.store.person(int(arg)))
        if not arg.isdigit():
            return await q.answer()
        tid = int(arg)
        if kind == "c":
            t = self.store.close(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer("Closed ✔️")
            await chat.send_message(
                f"✔️ Closed {tid}. {esc(t['text'])}{who(t)}\nOpen tasks: {len(self.store.open)}", parse_mode="HTML",
                reply_markup=ikb([[btn("↩️ Undo", f"u:{tid}")]]))
            await self._refresh(q)
        elif kind == "u":
            t = self.store.reopen(tid)
            await q.answer("Back on the list" if t else "Not found")
            if t:
                await q.edit_message_text(f"↩️ Back on the list: {tid}. {esc(t['text'])}{who(t)}", parse_mode="HTML",
                                          reply_markup=ikb([[btn(label(t), f"c:{tid}"), btn("✏️", f"m:{tid}")]]))
        elif kind == "m":
            t = self.store.find(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer()
            await chat.send_message(
                f"✏️ <b>{tid}.</b> {esc(t['text'])}{who(t)}\n\nWith whom? Or delete it 👇", parse_mode="HTML",
                reply_markup=ikb(self.people_rows(f"p:{tid}") +
                                 [[btn("✏️ New name", f"n:{tid}"), btn("🚫 No one", f"x:{tid}")],
                                  [btn("🗑 Delete (typed by mistake)", f"d:{tid}")]]))
        elif kind in ("p", "x"):
            name = self.store.person(int(parts[2])) if kind == "p" and len(parts) > 2 else ""
            t = self.store.set_who(tid, name)
            if not t:
                return await q.answer("Already closed")
            await q.answer("Saved")
            msg = f"👤 {tid}. {esc(t['text'])} - with <b>{esc(name)}</b>" if name else f"{tid}. {esc(t['text'])} - no name"
            await q.edit_message_text(msg, parse_mode="HTML",
                                      reply_markup=ikb([[btn(label(t), f"c:{tid}"), btn("✏️", f"m:{tid}")]]))
        elif kind == "n":
            if not self.store.find(tid):
                return await q.answer("Already closed")
            self.waiting_name = tid
            await q.answer()
            await chat.send_message(f"✏️ Type the name for task {tid} and send it.")
        elif kind == "d":
            t = self.store.find(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer()
            await q.edit_message_text(f"🗑 Delete {tid}. {esc(t['text'])}? It will NOT go into the record.",
                                      parse_mode="HTML",
                                      reply_markup=ikb([[btn("🗑 Yes, delete", f"dd:{tid}"), btn("Keep it", f"k:{tid}")]]))
        elif kind == "dd":
            t = self._delete(tid)
            await q.answer("Deleted" if t else "Not found")
            if t:
                await q.edit_message_text(f"🗑 Deleted {tid}. {esc(t['text'])} (not recorded)", parse_mode="HTML")
        elif kind == "k":
            await q.answer("Kept")
            t = self.store.find(tid)
            if t:
                await q.edit_message_text(f"<b>{tid}.</b> {esc(t['text'])}{who(t)}", parse_mode="HTML",
                                          reply_markup=ikb([[btn(label(t), f"c:{tid}"), btn("✏️", f"m:{tid}")]]))
        else:
            await q.answer()

    async def _refresh(self, q):
        """Remove closed tasks' rows from the message that was tapped."""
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
    app.add_handler(CommandHandler("who", bot.set_who, filters=me))
    app.add_handler(CommandHandler("delete", bot.delete, filters=me))
    app.add_handler(CommandHandler("record", bot.record, filters=me))
    app.add_handler(CallbackQueryHandler(bot.button))
    app.add_handler(MessageHandler(me & filters.TEXT & ~filters.COMMAND, bot.text))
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
