import os
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .auth import SignIn, passwords
from .config import Settings
from .db import connect, lines, user_line_access, users


def main():
    settings = Settings.from_env()
    engine = connect(settings.database_url)
    accounts = {
        "OPERATOR_ONE": ("line-1", "line-2"),
        "OPERATOR_TWO": ("line-1",),
    }
    credentials = {
        prefix: SignIn(username=os.environ[f"{prefix}_USERNAME"], password=os.environ[f"{prefix}_PASSWORD"])
        for prefix in accounts
    }
    if len({account.username for account in credentials.values()}) != len(accounts):
        raise ValueError("The seeded operator names must be distinct")

    try:
        with engine.begin() as conn:
            for line_id, config in settings.lines.items():
                conn.execute(insert(lines).values(id=line_id, name=config.name).on_conflict_do_nothing())
            for prefix, access in accounts.items():
                account = credentials[prefix]
                user_id = conn.scalar(select(users.c.id).where(users.c.username == account.username))
                if user_id is None:
                    conn.execute(insert(users).values(
                        id=uuid4(), username=account.username, password_hash=passwords.hash(account.password),
                    ).on_conflict_do_nothing())
                    user_id = conn.scalar(select(users.c.id).where(users.c.username == account.username))
                for line_id in access:
                    conn.execute(insert(user_line_access).values(
                        user_id=user_id, line_id=line_id,
                    ).on_conflict_do_nothing())
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
