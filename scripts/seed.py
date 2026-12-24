import argparse
import csv
import hashlib
import io
import json
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.database import Session
from app.models import Dish, Restaurant
from app.schemas import CENTERS, DishData, RestaurantData

ROOT = Path("data/twiggy_genie_v1")
URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"


def download():
    with urllib.request.urlopen(URL, timeout=30) as response:
        raw = response.read(2000000)
    if (
        hashlib.sha256(raw).hexdigest()
        != "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"
    ):
        raise ValueError("Unexpected dataset checksum")
    ROOT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for name in (
            "README.md",
            "intents.json",
            "restaurants.json",
            "restaurants.csv",
            "dishes.json",
            "dishes.csv",
        ):
            (ROOT / name).write_bytes(archive.read(ROOT.name + "/" + name))


def read(name, schema, expected):
    records = json.loads((ROOT / (name + ".json")).read_text(encoding="utf8"))
    with (ROOT / (name + ".csv")).open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != expected or len(records) != expected:
        raise ValueError(f"Invalid {name} row count")
    result = {}
    for i, (obj, row) in enumerate(zip(records, rows, strict=True), 1):
        try:
            for k, v in obj.items():
                if row[k] != (";".join(v) if isinstance(v, list) else str(v)):
                    raise ValueError(f"CSV mismatch {k}")
            description = obj.pop("description") if name == "restaurants" else None
            if name == "restaurants" and not isinstance(description, str):
                raise ValueError("Expected a restaurant description")
            validated = schema.model_validate(obj, strict=True)
            if validated.id in result:
                raise ValueError("duplicate ID")
            result[validated.id] = validated.model_dump()
            if description is not None:
                result[validated.id]["raw_description"] = description
        except Exception as err:
            raise ValueError(f"{name} record {i}: {err}") from err
    return result


def seed():
    restaurants = read("restaurants", RestaurantData, 120)
    dishes = read("dishes", DishData, 3000)
    if {r["city"] for r in restaurants.values()} != set(CENTERS):
        raise ValueError("Unexpected cities")
    if Counter(d["restaurant_id"] for d in dishes.values()) != {k: 25 for k in restaurants}:
        raise ValueError("Orphan or incomplete menus")
    with Session.begin() as db:
        for table, records in [(Restaurant, restaurants), (Dish, dishes)]:
            stmt = insert(table)
            db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["id"],
                    set_={k: stmt.excluded[k] for k in next(iter(records.values())) if k != "id"},
                ),
                list(records.values()),
            )
    print(f"Verified and upserted {len(restaurants)} restaurants and {len(dishes)} dishes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", action="store_true")
    if parser.parse_args().download:
        download()
    seed()
