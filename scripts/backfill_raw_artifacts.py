"""P5-T7 R49: backfill raw_artifacts from the local RawStore .meta files.

Each stored artifact becomes a raw_artifacts row keyed by storage_key
(content-addressed: endpoint/key); uniqueness enforced — a refresh would
create a new version row, never overwrite.
"""
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.storage.duckdb import DuckDBManager

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"


def main() -> None:
    app = load_app_config()
    raw_dir = Path(app.storage.raw_directory)
    db = DuckDBManager(DB)
    n_new = n_dup = 0
    for meta_path in sorted(raw_dir.rglob("*.meta")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        key = meta.get("key") or meta_path.stem.removesuffix(".json")
        endpoint = meta.get("endpoint") or meta_path.parent.name
        storage_key = f"{endpoint}/{key}"
        ok = db.register_artifact(
            str(uuid.uuid4()), meta.get("cik"), endpoint, storage_key,
            meta.get("content_hash") or "",
            retrieved_at=meta.get("retrieved_at"),
            sec_context=meta.get("url"),
            parser_version=None,
        )
        if ok:
            n_new += 1
        else:
            n_dup += 1
    print(f"registered={n_new} already_present={n_dup}")
    db.close()


if __name__ == "__main__":
    main()
