# Work tasks (Telegram)

Small Telegram bot for work tasks, in English or Arabic.

- Send any message = new task (several lines = several tasks).
- Tap ✅ to close a task: it leaves the list and is kept in the record (↩️ Undo right after).
- `/list`, `/done 3`, `/delete 3` (typed by mistake, not recorded), `/record` (30 days), `/record 7`, `/record all`.
- Reminder with the open tasks at 11:00 Riyadh, Sunday to Thursday (`REMIND_HOUR`, `REMIND_MINUTE`).

`.env`: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`. Tasks are stored in `data/tasks.json` (owned by uid 1000).
Run: `docker compose up -d --build`. Tests: `pytest`.
