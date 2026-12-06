"""Durable, coalesced signals for a trusted reader of the host database."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PendingAccount:
    owner: str
    revision: int


def install(db):
    """Install and bootstrap once under the host's BEGIN IMMEDIATE transaction."""
    if db.execute("""SELECT 1 FROM sqlite_schema WHERE type='table'
                     AND name='pending_reevaluations'""").fetchone():
        return
    db.execute("""CREATE TABLE pending_reevaluations(
        revision INTEGER PRIMARY KEY AUTOINCREMENT,
        owner TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE)""")

    # The host also writes grants and items directly from Agent transactions.
    # Only a real account, never a standalone demo identity, can enter this table.
    active_use = """EXISTS (SELECT 1 FROM grants g WHERE g.owner=NEW.owner
        AND g.source=NEW.source AND g.field=NEW.field AND g.status='active'
        AND g.permission IN ('matching','disclosure'))"""
    relevant_grant = f"""(NEW.permission IN ('matching','disclosure') OR NEW.source='agent_report'
        OR (NEW.source='manual' AND {active_use}))"""
    shared_data = f"NEW.source='manual' AND {active_use}"
    triggers = [
        ("item_added", "INSERT ON items", "NEW", "1"),
        ("item_changed", "UPDATE OF data ON items", "NEW", "OLD.data IS NOT NEW.data"),
        ("item_removed", "DELETE ON items", "OLD", "1"),
        ("grant_added", "INSERT ON grants", "NEW", relevant_grant),
        ("grant_changed", "UPDATE OF status ON grants", "NEW", f"OLD.status<>NEW.status AND {relevant_grant}"),
        ("data_added", "INSERT ON data", "NEW", shared_data),
        ("data_changed", "UPDATE OF value ON data", "NEW", f"OLD.value IS NOT NEW.value AND {shared_data}"),
    ]
    for name, event, row, condition in triggers:
        db.execute(f"""CREATE TRIGGER reevaluate_{name} AFTER {event} WHEN {condition}
            BEGIN
                INSERT INTO pending_reevaluations(owner) SELECT id FROM users WHERE id={row}.owner
                ON CONFLICT(owner) DO UPDATE SET revision=excluded.revision;
            END""")

    # Include withdrawn material so a reader rebuilding from an older host can
    # drop stale entries. Accounts with only drafts or private imports stay quiet.
    db.execute("""INSERT INTO pending_reevaluations(owner)
        SELECT id FROM users WHERE id IN (
            SELECT owner FROM items UNION SELECT owner FROM history UNION
            SELECT owner FROM grants WHERE permission IN ('matching','disclosure') OR source='agent_report'
        ) ORDER BY id""")


def pending_accounts(store, limit=100):
    """Read one oldest-first batch. Reading neither claims nor acknowledges work."""
    if type(limit) is not int or limit <= 0:
        raise ValueError("limit must be a positive integer")
    with store.tx(write=False) as db:
        rows = db.execute("""SELECT owner,revision FROM pending_reevaluations
            ORDER BY revision LIMIT ?""", (limit,))
        return [PendingAccount(row["owner"], row["revision"]) for row in rows]


def acknowledge(store, entry: PendingAccount):
    """True only if this exact account revision was still pending and is now cleared."""
    with store.tx() as db:
        removed = db.execute("DELETE FROM pending_reevaluations WHERE owner=? AND revision=?",
                             (entry.owner, entry.revision))
        return removed.rowcount == 1
