import json
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "google-business-categories.json"


@lru_cache(maxsize=1)
def load_category_tree():
    """
    Build [{id, label, subcategories:[{id, label, gcid}]}] from Google Business categories.
    category  = item['group']
    subcategory = item['name']
    """
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    by_group = {}
    for item in raw:
        group = (item.get("group") or "").strip()
        name = (item.get("name") or "").strip()
        gcid = (item.get("gcid") or "").strip()
        if not group or not name:
            continue
        bucket = by_group.setdefault(group, [])
        bucket.append({
            "id": gcid or name,
            "label": name,
            "gcid": gcid,
        })

    tree = []
    for group in sorted(by_group.keys()):
        subs = sorted(by_group[group], key=lambda x: x["label"].lower())
        # de-dupe by label while keeping first gcid
        seen = set()
        unique = []
        for sub in subs:
            key = sub["label"].lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(sub)
        tree.append({
            "id": group,
            "label": group,
            "subcategories": unique,
        })
    return tree


def find_subcategory(category_id: str, subcategory_id: str):
    category_id = (category_id or "").strip()
    subcategory_id = (subcategory_id or "").strip()
    for category in load_category_tree():
        if category["id"] != category_id and category["label"] != category_id:
            continue
        for sub in category["subcategories"]:
            if sub["id"] == subcategory_id or sub["label"] == subcategory_id or sub.get("gcid") == subcategory_id:
                return category, sub
    return None, None


def default_search_query(category_label: str, subcategory_label: str) -> str:
    """Use the Google subcategory name for Maps discovery."""
    return (subcategory_label or category_label or "").strip()
