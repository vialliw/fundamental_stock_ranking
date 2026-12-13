"""P5-T7 R43/R44: build amendment link candidates into amendment_links."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_fundamental.ingestion.amendments import build_amendment_links
from stock_fundamental.storage.duckdb import DuckDBManager

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"


def main() -> None:
    db = DuckDBManager(DB)
    rep = build_amendment_links(db)
    print(f"amendments={rep['amendments']} links={rep['links']} "
          f"ambiguous={rep['ambiguous']}")
    db.close()


if __name__ == "__main__":
    main()
