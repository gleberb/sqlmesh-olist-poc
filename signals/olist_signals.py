import logging
from pathlib import Path
from sqlmesh import signal
from sqlmesh.core.model import Model
from sqlmesh.utils.date import TimeLike

@signal()
def olist_source_files_ready(
    batch: list[tuple[TimeLike, TimeLike]],
    *,
    model: Model | None = None,
    **kwargs,
) -> bool | list[tuple[TimeLike, TimeLike]]:
    logger = logging.getLogger(__name__)
    data_dir = Path("data/olist")
    required_files = [
        "olist_orders_dataset.csv",
        "olist_customers_dataset.csv",
        "olist_order_items_dataset.csv",
        "olist_products_dataset.csv",
        "olist_sellers_dataset.csv",
    ]
    for filename in required_files:
        file_path = data_dir / filename
        if not file_path.exists() or file_path.stat().st_size == 0:
            logger.warning("Signal check failed: missing or empty %s", file_path)
            return False
    logger.info("Signal check passed: all Olist source CSV files are ready.")
    return True
