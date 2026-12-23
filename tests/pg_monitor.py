"""What PostgreSQL actually received, read from the server's own statement log: independent of every counter in the application."""
import re
import time
from pathlib import Path

import psycopg

_ENTRY = re.compile(r"LOG:\s+(?:statement|execute [^:]*): ")
_STAMP = re.compile(r"^\d{4}-\d\d-\d\d ")
_SOURCE = re.compile(r"\bhc(?:_restricted)?\s*\.|\"hc(?:_restricted)?\"\s*\.", re.I)


class Monitor:
    def __init__(self, db):
        self.log = Path(db.pgdata) / "log"
        with psycopg.connect(db.admin_dsn, autocommit=True) as c:
            c.execute("ALTER DATABASE lending SET log_statement = 'all'")      # applies to every new connection
        self.mark()

    def mark(self):
        time.sleep(0.3)
        self.offset = self.log.stat().st_size

    def statements(self) -> list[str]:
        """Every statement logged since the last mark()."""
        time.sleep(0.3)
        with self.log.open("rb") as f:
            f.seek(self.offset)
            text = f.read().decode("utf-8", "replace")
        out, current = [], None
        for line in text.splitlines():
            m = _ENTRY.search(line)
            if m:
                if current is not None:
                    out.append(current)
                current = line[m.end():]
            elif current is not None and not _STAMP.match(line):
                current += "\n" + line.strip()
            else:
                if current is not None:
                    out.append(current)
                current = None
        if current is not None:
            out.append(current)
        return [s.strip() for s in out]

    def reads(self) -> list[str]:
        """Statements that execute a query over source data: they name an hc relation and are not a mere EXPLAIN (which only plans)."""
        return [s for s in self.statements() if _SOURCE.search(s) and not s.lstrip().upper().startswith("EXPLAIN")]

    def plans(self) -> list[str]:
        return [s for s in self.statements() if s.lstrip().upper().startswith("EXPLAIN") and _SOURCE.search(s)]
