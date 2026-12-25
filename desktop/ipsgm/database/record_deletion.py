from __future__ import annotations

import sqlite3
from typing import Any


def delete_record_tree(
    connection: sqlite3.Connection,
    table_name: str,
    primary_key: str,
    record_id: int,
) -> bool:
    """Delete one record and all rows that reference it, in FK-safe order.

    The application has historical/operational tables whose foreign keys are
    not uniformly declared with ON DELETE CASCADE. Walk SQLite's FK metadata
    so participant deletion also removes dependent assignments, preferences,
    eligibility snapshots and payment links without leaving orphan rows.
    """
    tables = [
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    quoted_tables = {name: '"' + name.replace('"', '""') + '"' for name in tables}
    foreign_keys: dict[str, list[sqlite3.Row]] = {}
    primary_keys: dict[str, list[str]] = {}

    for table in tables:
        quoted = quoted_tables[table]
        foreign_keys[table] = connection.execute(
            f"PRAGMA foreign_key_list({quoted})"
        ).fetchall()
        columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
        primary_keys[table] = [
            column["name"]
            for column in sorted(
                (column for column in columns if column["pk"]),
                key=lambda column: column["pk"],
            )
        ]

    if table_name not in quoted_tables:
        raise ValueError(f"Unknown deletion target table: {table_name}")
    target_columns = connection.execute(
        f"PRAGMA table_info({quoted_tables[table_name]})"
    ).fetchall()
    if primary_key not in {column["name"] for column in target_columns}:
        raise ValueError(f"Unknown deletion target: {table_name}.{primary_key}")

    deleted: set[tuple[str, tuple[Any, ...]]] = set()

    def identity(table: str, row: sqlite3.Row) -> tuple[str, tuple[Any, ...]]:
        keys = primary_keys[table]
        if keys:
            return "pk", tuple(row[key] for key in keys)
        return "rowid", (row["rowid"],)

    def fetch(table: str, key: tuple[str, tuple[Any, ...]]) -> sqlite3.Row | None:
        kind, values = key
        quoted = quoted_tables[table]
        if kind == "pk":
            columns = primary_keys[table]
            where = " AND ".join(
                '"' + column.replace('"', '""') + '"=?' for column in columns
            )
            return connection.execute(
                f"SELECT * FROM {quoted} WHERE {where}", values
            ).fetchone()
        return connection.execute(
            f"SELECT rowid, * FROM {quoted} WHERE rowid=?", values
        ).fetchone()

    def remove(table: str, key: tuple[str, tuple[Any, ...]]) -> None:
        marker = (table, key[1])
        if marker in deleted:
            return
        deleted.add(marker)
        row = fetch(table, key)
        if row is None:
            return

        for child_table in tables:
            # Group composite foreign keys by SQLite's FK id.
            groups: dict[int, list[sqlite3.Row]] = {}
            for fk in foreign_keys[child_table]:
                if fk["table"] == table:
                    groups.setdefault(int(fk["id"]), []).append(fk)
            for group in groups.values():
                predicates = []
                values = []
                valid = True
                for fk in group:
                    parent_column = fk["to"] or "id"
                    child_column = fk["from"]
                    if parent_column not in row.keys():
                        valid = False
                        break
                    parent_value = row[parent_column]
                    if parent_value is None:
                        valid = False
                        break
                    predicates.append(
                        '"' + child_column.replace('"', '""') + '"=?'
                    )
                    values.append(parent_value)
                if not valid:
                    continue
                where = " AND ".join(predicates)
                children = connection.execute(
                    f"SELECT rowid, * FROM {quoted_tables[child_table]} WHERE {where}",
                    values,
                ).fetchall()
                for child in children:
                    remove(child_table, identity(child_table, child))

        quoted = quoted_tables[table]
        kind, values = key
        if kind == "pk":
            columns = primary_keys[table]
            where = " AND ".join(
                '"' + column.replace('"', '""') + '"=?' for column in columns
            )
            connection.execute(f"DELETE FROM {quoted} WHERE {where}", values)
        else:
            connection.execute(f"DELETE FROM {quoted} WHERE rowid=?", values)

    rows = connection.execute(
        f"SELECT * FROM {quoted_tables[table_name]} WHERE "
        + '"' + primary_key.replace('"', '""') + '"=?',
        (int(record_id),),
    ).fetchall()
    if not rows:
        return False

    connection.execute("SAVEPOINT delete_record_tree")
    try:
        for row in rows:
            remove(table_name, identity(table_name, row))
        # Person payments use a marker in notes instead of a foreign key;
        # delete them so reused SQLite row IDs never inherit old payments.
        marker_prefix = {"students": "STUDENT", "staff_members": "STAFF"}.get(table_name)
        if marker_prefix and "payment_records" in quoted_tables:
            connection.execute(
                "DELETE FROM payment_records WHERE notes LIKE ?",
                (f"PERSON_PAYMENT|{marker_prefix}|{int(record_id)}|%",),
            )
        connection.execute("RELEASE SAVEPOINT delete_record_tree")
        return True
    except Exception:
        connection.execute("ROLLBACK TO SAVEPOINT delete_record_tree")
        connection.execute("RELEASE SAVEPOINT delete_record_tree")
        raise
