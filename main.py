"""Sandbox entrypoint for predicted-predictions-week-01.

The race is scored from predicted.gg's signed window snapshot; the
only thing this offline program must do is copy the bind receipt
PREDICTED.json from the bot directory to the output directory,
byte for byte.
"""
import os
import shutil
import sys


def main() -> int:
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    src = os.path.join(bot_dir, "PREDICTED.json")
    dst = os.path.join(out_dir, "PREDICTED.json")
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"copy failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
