#!/usr/bin/env python3
"""
Cryptographically secure random password generator.
Guarantees at least one digit and one symbol (excluding hyphen, which is
reserved as a separator around digits).
"""

import argparse
import re
import secrets
import shutil
import string
import subprocess
import sys


def random_password(length: int = 12) -> str:
    """
    Build a random password of `length` base characters, ensuring it contains
    at least one digit and one symbol. Whenever a digit appears, it is wrapped
    in hyphens so digits are separated by hyphens (leading/trailing hyphens are
    stripped and consecutive hyphens are collapsed).
    The hyphens are extra — the returned string may therefore be longer than
    `length`.
    """
    if length < 2:
        raise ValueError("Password length must be at least 2 to include both a digit and a symbol.")

    # Reserve '-' strictly as a digit separator
    symbols = string.punctuation.replace("-", "")
    chars = string.ascii_letters + string.digits + symbols

    # Keep trying until the generated password has at least one digit and one symbol
    while True:
        pwd = "".join(secrets.choice(chars) for _ in range(length))
        if any(c.isdigit() for c in pwd) and any(c in symbols for c in pwd):
            break

    # Insert hyphen before and after each digit
    out = []
    for c in pwd:
        if c.isdigit():
            if out and out[-1] != "-":
                out.append("-")
            out.append(c)
            out.append("-")
        else:
            out.append(c)

    password = "".join(out).strip("-")
    password = re.sub(r"-{2,}", "-", password)
    return password


def copy_to_clipboard(text: str) -> bool:
    """Copy text to the clipboard using pyperclip or macOS pbcopy."""
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except ImportError:
        pass

    if shutil.which("pbcopy"):
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
        return True

    return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate cryptographically secure passwords with hyphen-separated digits."
    )
    parser.add_argument(
        "-l", "--length",
        type=int,
        default=12,
        help="Base password length before digit hyphens are added (default: 12, min: 2)",
    )
    parser.add_argument(
        "-c", "--count",
        type=int,
        default=1,
        help="Number of passwords to generate (default: 1)",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy the generated password (or the last one if --count > 1) to the clipboard",
    )
    args = parser.parse_args()

    if args.count < 1:
        parser.error("--count must be at least 1")

    try:
        passwords = [random_password(args.length) for _ in range(args.count)]
    except ValueError as e:
        parser.error(str(e))

    for pwd in passwords:
        print(pwd)

    if args.copy:
        if copy_to_clipboard(passwords[-1]):
            print("(Copied to clipboard)", file=sys.stderr)
        else:
            print("(Clipboard copy skipped: install pyperclip or use macOS pbcopy)", file=sys.stderr)


if __name__ == "__main__":
    main()
