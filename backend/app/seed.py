import os
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .admin import add_line_access
from .auth import SignIn, passwords
from .config import Settings
from .db import connect, lines, users


def main():
    settings = Settings.from_env()
    accounts = {
        "OPERATOR_ONE": ("operator", ("line-1", "line-2")),
        "OPERATOR_TWO": ("operator", ("line-1",)),
    }
    admin_username = os.getenv("ADMIN_USERNAME", "")
    admin_password = os.getenv("ADMIN_PASSWORD", "")
    if admin_username or admin_password:
        if not admin_username or len(admin_password) < 8:
            raise ValueError("Set ADMIN_USERNAME and an ADMIN_PASSWORD of at least 8 characters")
        accounts["ADMIN"] = ("admin", ())

    credentials = {
        prefix: SignIn(username=os.environ[f"{prefix}_USERNAME"], password=os.environ[f"{prefix}_PASSWORD"])
        for prefix in accounts
    }
    if len({account.username for account in credentials.values()}) != len(accounts):
        raise ValueError("The seeded account names must be distinct")

    engine = connect(settings.database_url)
    try:
        with engine.begin() as conn:
            for line_id, config in settings.lines.items():
                conn.execute(insert(lines).values(id=line_id, name=config.name).on_conflict_do_nothing())
            for prefix, (role, access) in accounts.items():
                account = credentials[prefix]
                if conn.scalar(select(users.c.id).where(users.c.username == account.username)) is not None:
                    continue
                user_id = conn.scalar(insert(users).values(
                    id=uuid4(), username=account.username, password_hash=passwords.hash(account.password), role=role,
                ).on_conflict_do_nothing().returning(users.c.id))
                if user_id is not None:
                    add_line_access(conn, user_id, access)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
