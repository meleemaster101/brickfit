"""Admin CLI for BrickFit user/invite/session management.

Usage:
    python -m core.auth_cli create-invite --role user --hours 24 --label "Alex"
    python -m core.auth_cli list-users
    python -m core.auth_cli disable-user <username>
    python -m core.auth_cli enable-user <username>
    python -m core.auth_cli revoke-sessions <username>
    python -m core.auth_cli reset-totp <username>
    python -m core.auth_cli audit --limit 25
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from .auth import AuthError, auth_manager
from .config import PUBLIC_ORIGIN


def _fmt_ts(ts: float | None) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _find_user(username: str) -> dict:
    uname_l = username.strip().lower()
    for u in auth_manager.list_users():
        if u["username"].lower() == uname_l:
            return u
    raise SystemExit(f"User not found: {username}")


def main() -> None:
    parser = argparse.ArgumentParser(description="BrickFit auth administration CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_inv = sub.add_parser("create-invite", help="Create a single-use invite token")
    p_inv.add_argument("--role", choices=["user", "admin"], default="user")
    p_inv.add_argument("--hours", type=int, default=24)
    p_inv.add_argument("--label", default="")

    sub.add_parser("list-users", help="List all users")

    p_dis = sub.add_parser("disable-user", help="Disable a user and revoke their sessions")
    p_dis.add_argument("username")

    p_en = sub.add_parser("enable-user", help="Enable a disabled user")
    p_en.add_argument("username")

    p_rev = sub.add_parser("revoke-sessions", help="Revoke all sessions for a user")
    p_rev.add_argument("username")

    p_rst = sub.add_parser("reset-totp", help="Reset a locked-out user's account and issue a 24h re-enroll invite")
    p_rst.add_argument("username")

    p_aud = sub.add_parser("audit", help="Show recent security audit events")
    p_aud.add_argument("--limit", type=int, default=25)

    args = parser.parse_args()
    auth_manager.initialize()

    try:
        if args.cmd == "create-invite":
            res = auth_manager.create_invite(
                role=args.role, label=args.label, expires_hours=args.hours, created_by="cli", ip="cli"
            )
            tok = res["invite_token"]
            base = PUBLIC_ORIGIN or "https://<your-domain>"
            print(f"Invite ID: {res['invite']['id']}")
            print(f"Role:      {res['invite']['role']}")
            print(f"Expires:   {_fmt_ts(res['invite']['expires_at'])}")
            print(f"Token:     {tok}")
            print(f"Link:      {base}/?invite={tok}")

        elif args.cmd == "list-users":
            users = auth_manager.list_users()
            if not users:
                print("No users registered yet. Open BrickFit in your browser to run First-Run Admin Setup.")
                return
            print(f"{'USERNAME':<20} {'ROLE':<7} {'STATUS':<10} {'SESS':<5} {'REC':<4} {'LAST LOGIN'}")
            for u in users:
                st = "locked" if u["locked"] else ("active" if u["is_active"] else "disabled")
                print(
                    f"{u['username']:<20} {u['role']:<7} {st:<10} "
                    f"{u['active_sessions']:<5} {u['recovery_codes_left']:<4} {_fmt_ts(u['last_login_at'])}"
                )

        elif args.cmd == "disable-user":
            u = _find_user(args.username)
            if not u["is_active"]:
                print(f"{u['username']} is already disabled.")
                return
            auth_manager.toggle_user_active(u["id"], actor="cli", ip="cli")
            print(f"Disabled {u['username']} and revoked all active sessions.")

        elif args.cmd == "enable-user":
            u = _find_user(args.username)
            if u["is_active"]:
                print(f"{u['username']} is already active.")
                return
            auth_manager.toggle_user_active(u["id"], actor="cli", ip="cli")
            print(f"Enabled {u['username']}.")

        elif args.cmd == "revoke-sessions":
            u = _find_user(args.username)
            cnt = auth_manager.revoke_user_sessions(u["id"], actor="cli", ip="cli")
            print(f"Revoked {cnt} session(s) for {u['username']}.")

        elif args.cmd == "reset-totp":
            res = auth_manager.reset_user_totp(args.username, actor="cli")
            tok = res["invite_token"]
            base = PUBLIC_ORIGIN or "https://<your-domain>"
            print(f"Reset {args.username}. Re-enrollment invite (valid 24h):")
            print(f"Token: {tok}")
            print(f"Link:  {base}/?invite={tok}")

        elif args.cmd == "audit":
            for e in auth_manager.list_audit(args.limit):
                print(f"{_fmt_ts(e['ts'])} | {e['event']:<24} | actor={e['actor_username']} | target={e['target']} | ip={e['ip_address']} | {e['detail']}")
    except AuthError as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
