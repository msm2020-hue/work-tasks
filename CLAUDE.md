# Work tasks bot: project notes

Small Telegram bot for the owner's WORK tasks (English or Arabic). Separate from crypto-agent and anime-shorts.
The owner is not a developer: one small step at a time, exact copy-paste commands; never ask for keys in chat.

- Code: `bot/store.py` (data/tasks.json: open + closed record), `bot/main.py` (Telegram handlers + reminder).
- Any text = new task (one per line). ✅ button or /done N closes (removed from list, kept in record, ↩️ Undo).
  /delete N = typed by mistake (not recorded). /list, /record [days|all] (default 30 days).
- (2026-12-21) With whom: 'task / name' or 'task @name' at the end of a line -> task['who'] (👤 in list,
  buttons, record, reminder). /who N name (no name = remove), /list name, /record name (all time), names match
  ignoring case. ' / ' needs spaces so '1/2' stays text.
- (2026-12-21) BUTTONS (owner): menu keyboard (📋 Tasks, 👤 People, 📒 Record, ❓ Help; sent with /start, the
  owner sends /start once after an update). One task without a name -> 'With whom?' picker (recent people,
  ✏️ New name = next typed text is the name, 🚫 No one). List rows [✅ close][✏️ person/delete (asks first)].
  People are numbered in data['people'] (stable, for callback data). Record menu: 7 / 30 / All / per person.
- (2026-12-21) NEAT LIST (owner): numbers shown are POSITIONS 1..n in `ordered()` (grouped by person, oldest group
  first, no-name last), not task ids (ids keep growing; first list started at 2). /done /who /delete N use these
  numbers. List text grouped under 👤 names; buttons = rows of 5 small [✅ n] + [✏️ n]; ✅ in a list (callback
  c:id:view, view a / p<n> / n) redraws that list so the numbers move up. One-task messages: [✅ Close][✏️ Edit].
- Reminder REMIND_HOUR:REMIND_MINUTE (11:00) Asia/Riyadh, Sunday-Thursday (PTB days 0-4, 0 = Sunday).
- Only TELEGRAM_CHAT_ID can use it. Tests: `pytest` (no network).
- Repo PUBLIC (code only, no tasks or keys): msm2020-hue/work-tasks, branch main.
- Installed 2026-12-21 (works): AMS3 Droplet (crypto bot's server), folder /root/work-tasks, Docker, mem 150m, data/ owned by uid 1000.
  Update: `cd /root/work-tasks && git pull && docker compose up -d --build`.
