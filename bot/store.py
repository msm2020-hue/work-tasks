"""Task list kept in one JSON file: open tasks + a record of closed ones."""
import json
import re
import os
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Riyadh")


def now():
    return datetime.now(TZ)


def split_who(line):
    """'Send report / Ahmed' or 'Send report @Ahmed' -> ('Send report', 'Ahmed')."""
    if " / " in line:
        text, _, who = line.rpartition(" / ")
        return text.strip(), who.strip()
    m = re.search(r"\s@(\S.*)$", line)
    if m:
        return line[: m.start()].strip(), m.group(1).strip()
    return line, ""


class Store:
    def __init__(self, path):
        self.path = path
        self.data = {"next_id": 1, "open": [], "closed": []}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    @property
    def open(self):
        return self.data["open"]

    @property
    def closed(self):
        return self.data["closed"]

    def add(self, text):
        """Add one task per non-empty line. Returns the new tasks."""
        added = []
        for line in text.splitlines():
            line = line.strip().lstrip("-•*").strip()
            if not line:
                continue
            what, who = split_who(line)
            if not what:
                continue
            task = {"id": self.data["next_id"], "text": what, "added": now().isoformat(timespec="minutes")}
            if who:
                task["who"] = who
            self.data["next_id"] += 1
            self.open.append(task)
            added.append(task)
        if added:
            self._save()
        return added

    def set_who(self, tid, who):
        """Set (or clear, with an empty name) who an open task is with."""
        task = self.find(tid)
        if task:
            if who:
                task["who"] = who
            else:
                task.pop("who", None)
            self._save()
        return task

    def people(self):
        """Names on open tasks, in the order they first appear."""
        out = []
        for t in self.open:
            if t.get("who") and t["who"].casefold() not in [p.casefold() for p in out]:
                out.append(t["who"])
        return out

    def find(self, tid):
        return next((t for t in self.open if t["id"] == tid), None)

    def close(self, tid):
        """Remove an open task and keep it in the record. Returns it, or None."""
        task = self.find(tid)
        if not task:
            return None
        self.open.remove(task)
        task = dict(task, closed=now().isoformat(timespec="minutes"))
        self.closed.append(task)
        self._save()
        return task

    def reopen(self, tid):
        """Undo a close: back to the open list (in its old place by number)."""
        task = next((t for t in reversed(self.closed) if t["id"] == tid), None)
        if not task:
            return None
        self.closed.remove(task)
        task = {k: v for k, v in task.items() if k != "closed"}
        self.open.append(task)
        self.open.sort(key=lambda t: t["id"])
        self._save()
        return task

    def record(self, days=None):
        """Closed tasks, newest first; only the last `days` days when given."""
        items = list(reversed(self.closed))
        if days:
            cutoff = now().timestamp() - days * 86400
            items = [t for t in items if datetime.fromisoformat(t["closed"]).timestamp() >= cutoff]
        return items
