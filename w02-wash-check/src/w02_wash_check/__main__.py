"""Console entry point for the wash check."""

import asyncio

from .workflow import wash_check_flow


def main() -> None:
    asyncio.run(wash_check_flow())


if __name__ == "__main__":
    main()
