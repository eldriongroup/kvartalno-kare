"""Local operator commands; passwords are read without echo."""

import argparse
import getpass
import os

from .service import AuthService


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser("bootstrap-admin")
    bootstrap.add_argument("username")
    seat = commands.add_parser("seat-account")
    seat.add_argument("username")
    seat.add_argument("player_id")
    seat.add_argument("seat", type=int)
    seat.add_argument("--table", default="demo")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("DATABASE_URL is required")
    service = AuthService(args.database_url)
    try:
        if args.command == "bootstrap-admin":
            service.bootstrap_admin(args.username, getpass.getpass("Password: "))
        else:
            service.seat_account(args.username, args.table, args.player_id, args.seat)
    finally:
        service.close()


if __name__ == "__main__":
    main()
