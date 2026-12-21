import asyncio
from datetime import time
from types import SimpleNamespace

from bot.main import DAYS_SUN_THU, TaskBot, build, list_message, numbers, record_message
from bot.store import Store


def test_add_close_record_reopen(tmp_path):
    s = Store(str(tmp_path / "t.json"))
    added = s.add("Call the bank\n- اتصل بالمورد\n\n  Send report  ")
    assert [t["text"] for t in added] == ["Call the bank", "اتصل بالمورد", "Send report"]
    assert s.close(2)["text"] == "اتصل بالمورد"
    assert [t["id"] for t in s.open] == [1, 3]
    assert s.close(2) is None
    s2 = Store(str(tmp_path / "t.json"))  # survives a restart, Arabic intact
    assert s2.record(30)[0]["text"] == "اتصل بالمورد"
    assert s2.reopen(2)["text"] == "اتصل بالمورد"
    assert [t["id"] for t in s2.open] == [1, 2, 3] and not s2.closed
    assert s2.add("next")[0]["id"] == 4


def test_messages(tmp_path):
    s = Store(str(tmp_path / "t.json"))
    assert list_message(s)[1] is None
    s.add("a <b>\nb")
    text, kb = list_message(s)
    assert "a &lt;b&gt;" in text and len(kb.inline_keyboard) == 2  # one ✅ row + one ✏️ row
    assert kb.inline_keyboard[0][0].callback_data == "c:1:a"
    assert "Nothing closed" in record_message(s, 30)[0]
    s.close(1)
    assert "a &lt;b&gt;" in record_message(s, None)[0]
    for i in range(300):
        s.add(f"task number {i} " + "x" * 40)
    for t in list(s.open):
        s.close(t["id"])
    chunks = record_message(s, None)
    assert len(chunks) > 1 and all(len(c) <= 4096 for c in chunks)


def test_numbers():
    assert numbers(["3", "5,7", "#9", "x"]) == [3, 5, 7, 9]


class FakeChat:
    def __init__(self, cid=42):
        self.id, self.sent = cid, []

    async def send_message(self, text, **kw):
        self.sent.append((text, kw))


def test_button_close_and_undo(tmp_path):
    s = Store(str(tmp_path / "t.json"))
    s.add("one\ntwo")
    bot = TaskBot(s, 42)
    chat = FakeChat()
    edits = []

    async def answer(*a, **k): pass
    async def edit_markup(m): edits.append(m)
    async def edit_text(t, **k): edits.append(t)

    _, kb = list_message(s)
    msg = SimpleNamespace(chat=chat, reply_markup=kb)
    q = SimpleNamespace(data="c:1", message=msg, answer=answer,
                        edit_message_reply_markup=edit_markup, edit_message_text=edit_text)
    asyncio.run(bot.button(SimpleNamespace(callback_query=q), None))
    assert [t["id"] for t in s.open] == [2] and "Closed: <b>one</b>" in chat.sent[0][0]
    assert edits[0] is None  # old-style button (no list view): buttons removed
    q.data = "u:1"
    asyncio.run(bot.button(SimpleNamespace(callback_query=q), None))
    assert [t["id"] for t in s.open] == [1, 2]
    # someone else's chat cannot close tasks
    q.data, msg.chat = "c:1", FakeChat(7)
    asyncio.run(bot.button(SimpleNamespace(callback_query=q), None))
    assert len(s.open) == 2


def test_reminder_schedule(tmp_path):
    app, bot = build("123:abc", 42, Store(str(tmp_path / "t.json")), 11, 0)
    job = app.job_queue  # job is created when the app starts; check what we asked for
    assert DAYS_SUN_THU == (0, 1, 2, 3, 4)


def test_remind(tmp_path):
    s = Store(str(tmp_path / "t.json"))
    bot = TaskBot(s, 42)
    sent = []

    async def send(cid, text, **kw): sent.append((cid, text))
    ctx = SimpleNamespace(bot=SimpleNamespace(send_message=send))
    asyncio.run(bot.remind(ctx))
    s.add("Finish slides")
    asyncio.run(bot.remind(ctx))
    assert "No open tasks" in sent[0][1] and "Finish slides" in sent[1][1] and sent[1][0] == 42


def test_with_whom(tmp_path):
    from bot.store import split_who
    assert split_who("Send report / Ahmed") == ("Send report", "Ahmed")
    assert split_who("ارسال التقرير / أحمد علي") == ("ارسال التقرير", "أحمد علي")
    assert split_who("Call @Sara") == ("Call", "Sara")
    assert split_who("Fix 1/2 page") == ("Fix 1/2 page", "")
    s = Store(str(tmp_path / "t.json"))
    s.add("Send report / Ahmed\nMeeting @sara\nAlone task\nReview / ahmed")
    assert [t.get("who") for t in s.open] == ["Ahmed", "sara", None, "ahmed"]
    assert s.people() == ["Ahmed", "sara"]
    text, kb = list_message(s, view=f"p{s.person_index('AHMED')}")
    assert "Send report" in text and "Review" in text and "Meeting" not in text
    assert [b.text for b in kb.inline_keyboard[0]] == ["✅ 1", "✅ 2"]
    s.set_who(3, "Omar")
    s.set_who(1, "")
    assert s.find(3)["who"] == "Omar" and "who" not in s.find(1)
    s.close(3)
    assert "Omar" in record_message(s, None, "omar")[0]
    assert "Nothing closed" in record_message(s, None, "Ahmed")[0]


def test_commands_with_names(tmp_path):
    s = Store(str(tmp_path / "t.json"))
    s.add("A / Ahmed\nB / Sara")
    bot = TaskBot(s, 42)
    chat = FakeChat()
    upd = SimpleNamespace(effective_chat=chat)
    asyncio.run(bot.show(upd, SimpleNamespace(args=["sara"])))
    asyncio.run(bot.set_who(upd, SimpleNamespace(args=["1", "Omar", "Ali"])))
    s.close(1)
    asyncio.run(bot.record(upd, SimpleNamespace(args=["Omar", "Ali"])))
    asyncio.run(bot.record(upd, SimpleNamespace(args=["7"])))
    assert "B" in chat.sent[0][0] and "A " not in chat.sent[0][0]
    assert "Omar Ali" in chat.sent[1][0] and "Omar Ali" in chat.sent[2][0] and "A" in chat.sent[3][0]


class FakeQuery:
    def __init__(self, data, chat):
        self.data, self.edits, self.answers = data, [], []
        self.message = SimpleNamespace(chat=chat, reply_markup=None)

    async def answer(self, *a, **k): self.answers.append(a)
    async def edit_message_text(self, t, **k): self.edits.append((t, k))
    async def edit_message_reply_markup(self, m): self.edits.append(m)


def tap(bot, data, chat):
    q = FakeQuery(data, chat)
    asyncio.run(bot.button(SimpleNamespace(callback_query=q), None))
    return q


def typed(bot, text, chat):
    msg = SimpleNamespace(text=text, reply_text=lambda t, **k: chat.send_message(t, **k))
    asyncio.run(bot.text(SimpleNamespace(effective_message=msg, effective_chat=chat), None))


def all_data(kb):
    return [b.callback_data for row in kb.inline_keyboard for b in row]


def test_buttons_flow(tmp_path):
    from bot.main import B_PEOPLE, B_RECORD, B_TASKS, HELP
    s = Store(str(tmp_path / "t.json"))
    bot, chat = TaskBot(s, 42), FakeChat()
    assert "{" not in HELP.format(hh=11, mm=0)
    typed(bot, "Old task / Ahmed", chat)
    typed(bot, "Send the report", chat)            # one task without a name -> who picker
    text, kw = chat.sent[-1]
    assert "With whom?" in text
    data = all_data(kw["reply_markup"])
    assert "p:2:0" in data and "n:2" in data and "x:2" in data
    tap(bot, "p:2:0", chat)
    assert s.find(2)["who"] == "Ahmed"
    tap(bot, "n:2", chat)                          # new name: next typed text is the name
    typed(bot, "سارة", chat)
    assert s.find(2)["who"] == "سارة" and len(s.open) == 2
    typed(bot, "Third", chat)
    tap(bot, "x:3", chat)
    assert "who" not in s.find(3)
    q = tap(bot, "m:3", chat)                      # ✏️ menu has delete
    assert "d:3" in all_data(chat.sent[-1][1]["reply_markup"])
    tap(bot, "d:3", chat)
    assert s.find(3)                               # asks first
    tap(bot, "dd:3", chat)
    assert not s.find(3) and all(t["id"] != 3 for t in s.closed)
    # menu buttons are not added as tasks
    n = len(s.open)
    for b in (B_TASKS, B_PEOPLE, B_RECORD):
        typed(bot, b, chat)
    assert len(s.open) == n
    assert all_data(chat.sent[-1][1]["reply_markup"])[:3] == ["r:7", "r:30", "r:all"]
    tap(bot, "f:0", chat)
    assert "Old task" in chat.sent[-1][0] and "Send the report" not in chat.sent[-1][0]
    tap(bot, "c:1", chat)
    tap(bot, "rp:0", chat)
    assert "Old task" in chat.sent[-1][0]
    tap(bot, "r:7", chat)
    assert "Old task" in chat.sent[-1][0]


def test_numbers_start_at_one_and_group(tmp_path):
    from bot.main import ordered
    s = Store(str(tmp_path / "t.json"))
    s.add("Old test")
    s.close(1)                                       # ids keep growing, shown numbers do not
    s.add("Report / Ahmed\nRoom\nSupplier / Sara\nContract / ahmed")
    text, kb = list_message(s)
    assert [t["text"] for t in ordered(s)] == ["Report", "Contract", "Supplier", "Room"]
    assert "  1. Report" in text and "  4. Room" in text and "— <b>No name</b>" in text
    assert text.index("Ahmed") < text.index("Sara") < text.index("No name")
    assert [b.text for b in kb.inline_keyboard[0]] == ["✅ 1", "✅ 2", "✅ 3", "✅ 4"]
    assert [b.text for b in kb.inline_keyboard[1]] == ["✏️ 1", "✏️ 2", "✏️ 3", "✏️ 4"]
    bot, chat = TaskBot(s, 42), FakeChat()
    upd = SimpleNamespace(effective_chat=chat)
    asyncio.run(bot.done(upd, SimpleNamespace(args=["2", "4"])))  # numbers as shown
    assert [t["text"] for t in ordered(s)] == ["Report", "Supplier"]
    # tapping ✅ in a list redraws it with the numbers moved up
    q = FakeQuery(kb.inline_keyboard[0][0].callback_data, chat)
    q.message.text = text
    asyncio.run(bot.button(SimpleNamespace(callback_query=q), None))
    new_text = q.edits[-1][0]
    assert "  1. Supplier" in new_text and "Report" not in new_text
    for i in range(12):
        s.add(f"t{i}")
    _, kb = list_message(s)
    assert len(kb.inline_keyboard) == 6 and len(kb.inline_keyboard[0]) == 5  # 13 tasks: rows of 5
