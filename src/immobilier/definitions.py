import os
from pathlib import Path

from dagster import Definitions, asset, materialize

from immobilier.pipeline import ingest_dvf


@asset
def transactions_dvf() -> int:
    data_dir = Path(os.environ.get("DATA_DIR", "data"))
    return ingest_dvf(
        data_dir / "raw" / "dvf",
        data_dir / "processed" / "transactions.parquet",
    )


defs = Definitions(assets=[transactions_dvf])


if __name__ == "__main__":
    result = materialize([transactions_dvf])
    if not result.success:
        raise RuntimeError("L'ingestion DVF a échoué.")
