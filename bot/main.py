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


def one_row(task):
    """Buttons for a message about one task."""
    return [[btn("✅ Close", f"c:{task['id']}"), btn("✏️ Edit", f"m:{task['id']}")]]


def line(task):
    """'Send the report 👤 Ahmed' for messages about one task."""
    return f"<b>{esc(task['text'])}</b>{who(task)}"


def ordered(store):
    """Open tasks in list order: grouped by person (oldest group first), tasks without a name last.
    The position in this list (1, 2, 3...) is the number shown to the owner."""
    groups = {}
    for t in store.open:
        groups.setdefault((t.get("who") or "").casefold(), []).append(t)
    keys = [k for k in groups if k] + ([""] if "" in groups else [])
    return [t for k in keys for t in groups[k]]


def by_number(store, n):
    tasks = ordered(store)
    return tasks[n - 1] if 1 <= n <= len(tasks) else None


def same(a, b):
    return a.strip().casefold() == b.strip().casefold()


def age(task):
    d = (now().date() - datetime.fromisoformat(task["added"]).date()).days
    return "" if d <= 0 else f"  <i>· {d}d</i>"


RULE = "━━━━━━━━━━━━━━"
MORNING = "☀️ Good morning! Open tasks"


def list_message(store, title="📋 Open tasks", view="a"):
    """Grouped list + small numbered buttons. view: 'a' all, 'p<n>' one person, 'n' no name."""
    numbered = list(enumerate(ordered(store), 1))
    person = store.person(int(view[1:])) if view.startswith("p") else None
    if person is not None:
        numbered = [(n, t) for n, t in numbered if same(t.get("who", ""), person)]
        title += f" · {esc(person)}"
    elif view == "n":
        numbered = [(n, t) for n, t in numbered if not t.get("who")]
        title += " · no name"
    if not numbered:
        return f"{title}\n\n✅ Nothing open.", None
    lines, group = [f"<b>{title} · {len(numbered)}</b>", RULE], None
    for n, t in numbered:
        g = t.get("who") or ""
        if g.casefold() != group:
            if group is not None:
                lines.append("")
            group = g.casefold()
            lines.append(f"👤 <b>{esc(g)}</b>" if g else "— <b>No name</b>")
        lines.append(f"  {n}. {esc(t['text'])}{age(t)}")
    lines.append(RULE)
    lines.append("<i>✅ = close   ✏️ = person / delete</i>")
    rows = []
    for k in range(0, min(len(numbered), 90), 5):
        part = numbered[k:k + 5]
        rows.append([btn(f"✅ {n}", f"c:{t['id']}:{view}") for n, t in part])
        rows.append([btn(f"✏️ {n}", f"m:{t['id']}") for n, t in part])
    return "\n".join(lines), ikb(rows)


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
                    f"✔️ Saved: {line(t)}", parse_mode="HTML", reply_markup=ikb(one_row(t)))
        self.waiting_name = None
        await self.add(update, ctx)

    async def add(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        added = self.store.add(update.effective_message.text or "")
        if not added:
            return
        if len(added) == 1 and not added[0].get("who"):
            t = added[0]
            await update.effective_message.reply_text(
                f"➕ Added: {line(t)}\n\nWith whom? 👇", parse_mode="HTML",
                reply_markup=self.who_picker(t["id"]))
            return
        if len(added) == 1:
            t = added[0]
            return await update.effective_message.reply_text(f"➕ Added: {line(t)}", parse_mode="HTML",
                                                             reply_markup=ikb(one_row(t)))
        await update.effective_message.reply_text(f"➕ Added {len(added)} tasks.")
        await self.send_list(update.effective_chat)

    async def send_list(self, chat, view="a"):
        text, kb = list_message(self.store, view=view)
        await chat.send_message(text, parse_mode="HTML", reply_markup=kb)

    async def people_menu(self, chat):
        rows = self.people_rows("f")
        if not rows:
            return await chat.send_message("No names yet. Add a task and tap who it is with.")
        await chat.send_message("👤 Whose tasks?", reply_markup=ikb(rows + [[btn("— No name", "f:-")]]))

    async def record_menu(self, chat):
        rows = [[btn("7 days", "r:7"), btn("30 days", "r:30"), btn("All", "r:all")]]
        rows += self.people_rows("rp")
        await chat.send_message("📒 Which record?", reply_markup=ikb(rows))

    async def send_record(self, chat, days, person=None):
        for chunk in record_message(self.store, days, person):
            await chat.send_message(chunk, parse_mode="HTML")

    async def show(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        person = " ".join(ctx.args or []).strip()
        await self.send_list(update.effective_chat, f"p{self.store.person_index(person)}" if person else "a")

    async def set_who(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        args = ctx.args or []
        if not args or not args[0].lstrip("#").isdigit():
            await update.effective_chat.send_message("Example: /who 3 Ahmed")
            return
        n, name = int(args[0].lstrip("#")), " ".join(args[1:]).strip()
        t = by_number(self.store, n)
        if t:
            self.store.set_who(t["id"], name)
        msg = f"❓ No task {n} in the list" if not t else f"✔️ Saved: {line(t)}"
        await update.effective_chat.send_message(msg, parse_mode="HTML")

    async def done(self, update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ids = numbers(ctx.args)
        if not ids:
            await update.effective_chat.send_message("Which task? Example: /done 3")
            return
        lines = []
        found = [(i, by_number(self.store, i)) for i in ids]  # numbers as shown before closing
        for i, t in found:
            if t and self.store.close(t["id"]):
                lines.append(f"✔️ Closed: {line(t)}")
            else:
                lines.append(f"❓ No task {i} in the list")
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
        found = [(i, by_number(self.store, i)) for i in ids]
        for i, t in found:
            if t and self._delete(t["id"]):
                lines.append(f"🗑 Deleted: {line(t)} (not recorded)")
            else:
                lines.append(f"❓ No task {i} in the list")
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
            return await self.send_list(chat, "n" if arg == "-" else f"p{int(arg)}")
        if not arg.isdigit():
            return await q.answer()
        tid = int(arg)
        if kind == "c":
            t = self.store.close(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer("Closed ✔️")
            await chat.send_message(f"✔️ Closed: {line(t)}", parse_mode="HTML",
                                    reply_markup=ikb([[btn("↩️ Undo", f"u:{tid}")]]))
            await self._refresh(q, parts[2] if len(parts) > 2 else None)
        elif kind == "u":
            t = self.store.reopen(tid)
            await q.answer("Back on the list" if t else "Not found")
            if t:
                await q.edit_message_text(f"↩️ Back on the list: {line(t)}", parse_mode="HTML",
                                          reply_markup=ikb(one_row(t)))
        elif kind == "m":
            t = self.store.find(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer()
            await chat.send_message(
                f"✏️ {line(t)}\n\nWith whom? Or delete it 👇", parse_mode="HTML",
                reply_markup=ikb(self.people_rows(f"p:{tid}") +
                                 [[btn("✏️ New name", f"n:{tid}"), btn("🚫 No one", f"x:{tid}")],
                                  [btn("🗑 Delete (typed by mistake)", f"d:{tid}")]]))
        elif kind in ("p", "x"):
            name = self.store.person(int(parts[2])) if kind == "p" and len(parts) > 2 else ""
            t = self.store.set_who(tid, name)
            if not t:
                return await q.answer("Already closed")
            await q.answer("Saved")
            await q.edit_message_text(f"✔️ Saved: {line(t)}", parse_mode="HTML", reply_markup=ikb(one_row(t)))
        elif kind == "n":
            t = self.store.find(tid)
            if not t:
                return await q.answer("Already closed")
            self.waiting_name = tid
            await q.answer()
            await chat.send_message(f"✏️ Type the name for: {line(t)}", parse_mode="HTML")
        elif kind == "d":
            t = self.store.find(tid)
            if not t:
                return await q.answer("Already closed")
            await q.answer()
            await q.edit_message_text(f"🗑 Delete {line(t)}?\nIt will NOT go into the record.", parse_mode="HTML",
                                      reply_markup=ikb([[btn("🗑 Yes, delete", f"dd:{tid}"), btn("Keep it", f"k:{tid}")]]))
        elif kind == "dd":
            t = self._delete(tid)
            await q.answer("Deleted" if t else "Not found")
            if t:
                await q.edit_message_text(f"🗑 Deleted: {line(t)} (not recorded)", parse_mode="HTML")
        elif kind == "k":
            await q.answer("Kept")
            t = self.store.find(tid)
            if t:
                await q.edit_message_text(line(t), parse_mode="HTML", reply_markup=ikb(one_row(t)))
        else:
            await q.answer()

    async def _refresh(self, q, view):
        """After a close: redraw the tapped list (numbers move up), or drop the buttons of a one-task message."""
        try:
            if view is None:
                await q.edit_message_reply_markup(None)
                return
            title = MORNING if (q.message.text or "").startswith("☀️") else "📋 Open tasks"
            text, kb = list_message(self.store, title=title, view=view)
            await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        except Exception:  # message too old or unchanged: harmless
            pass

    async def remind(self, ctx: ContextTypes.DEFAULT_TYPE):
        if not self.store.open:
            await ctx.bot.send_message(self.chat_id, "☀️ Good morning! No open tasks today.")
            return
        text, kb = list_message(self.store, title=MORNING)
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
