"""Securely set ANTHROPIC_API_KEY in .env without touching Notepad.

Run from the project root:
    .venv\\Scripts\\python.exe set_api_key.py
"""
import getpass
import re
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"
KEY_LINE_RE = re.compile(r"^ANTHROPIC_API_KEY=.*$", re.MULTILINE)


def main() -> None:
    if not ENV_FILE.exists():
        print(f"ERROR: {ENV_FILE} does not exist. Run from the project root.")
        return

    print(f"Updating {ENV_FILE}")
    print("Paste your Anthropic API key (it will be hidden as you paste), then press Enter:")
    key = getpass.getpass(prompt="  API key: ").strip()

    if not key:
        print("ERROR: empty input. Nothing changed.")
        return
    if not key.startswith("sk-ant-"):
        print(f"WARNING: key does not start with 'sk-ant-'. Got prefix: {key[:10]!r}")
        if input("Continue anyway? [y/N] ").strip().lower() != "y":
            print("Aborted. Nothing changed.")
            return

    text = ENV_FILE.read_text(encoding="utf-8")
    new_line = f"ANTHROPIC_API_KEY={key}"
    if KEY_LINE_RE.search(text):
        text = KEY_LINE_RE.sub(new_line, text, count=1)
    else:
        text = text.rstrip() + "\n" + new_line + "\n"
    ENV_FILE.write_text(text, encoding="utf-8")

    masked = key[:10] + "..." + key[-4:] if len(key) > 14 else "***"
    print(f"OK — wrote key {masked} (length {len(key)}) to .env")


if __name__ == "__main__":
    main()
