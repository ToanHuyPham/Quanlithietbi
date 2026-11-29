"""Safe online SQLite backup script using sqlite3.Connection.backup() (WAL-safe)."""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import get_settings


def backup_sqlite(dest_dir: Path, keep_last: int = 14) -> Path:
    settings = get_settings()
    if not settings.DATABASE_URL.startswith("sqlite:///"):
        raise RuntimeError("backup_sqlite only supports sqlite:/// URLs")

    db_path = Path(settings.DATABASE_URL.removeprefix("sqlite:///")).resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Database file not found: {db_path}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = dest_dir / f"{db_path.stem}_{ts}.db"

    with sqlite3.connect(db_path) as src, sqlite3.connect(out_path) as dst:
        src.backup(dst)

    backups = sorted(dest_dir.glob(f"{db_path.stem}_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in backups[keep_last:]:
        old.unlink(missing_ok=True)

    return out_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Online WAL-safe SQLite backup")
    parser.add_argument("--dest", default="./backups", help="Backup output directory")
    parser.add_argument("--keep", type=int, default=14, help="Number of recent backups to retain")
    args = parser.parse_args()
    created = backup_sqlite(Path(args.dest), keep_last=args.keep)
    print(f"Backup created: {created}")
