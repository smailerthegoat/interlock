"""Hash-chained decision log: editing or removing any past entry breaks every later hash."""
import hashlib
import json


class AuditLog:
    def __init__(self):
        self.entries = []

    def add(self, **event):
        prev = self.entries[-1]["hash"] if self.entries else "0" * 64
        body = json.dumps(event, sort_keys=True, separators=(",", ":"))
        self.entries.append({"event": event, "hash": hashlib.sha256((prev + body).encode()).hexdigest()})

    def head(self):
        """Store this somewhere else: the chain alone cannot reveal that its tail was cut off."""
        return self.entries[-1]["hash"] if self.entries else "0" * 64

    def verify(self, head=None):
        prev = "0" * 64
        for e in self.entries:
            body = json.dumps(e["event"], sort_keys=True, separators=(",", ":"))
            if hashlib.sha256((prev + body).encode()).hexdigest() != e["hash"]:
                return False
            prev = e["hash"]
        return head is None or head == prev
