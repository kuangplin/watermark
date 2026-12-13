"""Meridian Department Stores, a local lab for moving one report at a time."""

from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
HOME = LAB / ".meridian"
MODEL = HERE / "model"
BASE = LAB / "Retail" / "department" / "seed.sql"
WAREHOUSE = Path(".watermark/local/products/warehouse.duckdb")
