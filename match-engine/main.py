import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tcp.tcp_listener import run


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
