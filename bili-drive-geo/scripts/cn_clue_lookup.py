#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn_clue_lookup.py — 离线查询中国大陆车牌简称、固定电话区号与行政区划（辅助确认行车走廊/政区）。

数据经 Oldcircle/geo-sleuth 引入：plates.json、area_codes.json 来自维基百科（CC BY-SA 4.0）；
admin.json 来自 modood/Administrative-divisions-of-China（WTFPL）。详见 THIRD_PARTY_NOTICES.md。

示例：
  python cn_clue_lookup.py plate 浙B
  python cn_clue_lookup.py area-code 0574-88888888
  python cn_clue_lookup.py admin 前湾
  python cn_clue_lookup.py --selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

DATA_DIR = Path(__file__).resolve().parent.parent / "assets" / "cn_data"


def _load(name: str) -> Dict[str, Any]:
    p = DATA_DIR / name
    if not p.exists():
        raise FileNotFoundError("缺少参考数据文件：%s" % p)
    return json.loads(p.read_text(encoding="utf-8"))


def lookup_plate(text: str) -> List[Dict[str, Any]]:
    data = _load("plates.json")
    entries = data.get("entries") or {}
    norm = re.sub(r"[\s·\-]+", "", text).upper()
    hits: List[Dict[str, Any]] = []
    if len(norm) >= 2 and norm[:2] in entries:
        hits.extend(entries[norm[:2]])
    elif norm[:1] in entries:
        hits.extend(entries[norm[:1]])
    return hits


def lookup_area_code(text: str) -> List[Dict[str, Any]]:
    data = _load("area_codes.json")
    entries = data.get("entries") or {}
    digits = re.sub(r"\D+", "", text)
    if not digits:
        return []
    if not digits.startswith("0"):
        digits = "0" + digits
    for klen in (3, 4):
        code = digits[:klen]
        if code in entries:
            return [{"code": code, **e} for e in entries[code]]
    return []


def lookup_admin(query: str, limit: int = 15) -> List[Dict[str, Any]]:
    data = _load("admin.json")
    q = query.strip()
    items = data.get("items") or []
    out: List[Dict[str, Any]] = []
    for it in items:
        if q in str(it.get("name") or "") or q in str(it.get("parent") or ""):
            out.append(it)
            if len(out) >= limit:
                return out
    return out


def selftest() -> int:
    pl = lookup_plate("浙B·12345")
    assert pl and any("宁波" in json.dumps(x, ensure_ascii=False) for x in pl), pl
    ac = lookup_area_code("0574-87654321")
    assert ac and any("宁波" in json.dumps(x, ensure_ascii=False) for x in ac), ac
    ad = lookup_admin("嘉兴")
    assert ad, "admin lookup empty"
    print("cn_clue_lookup selftest OK (plate=%s, area_code=%s, admin=%d hits)" % (
        pl[0].get("admin2") or pl[0].get("admin1"), ac[0].get("admin2") or ac[0].get("admin1"), len(ad)))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="离线查询中国车牌简称、座机区号与行政区划")
    ap.add_argument("kind", nargs="?", choices=["plate", "area-code", "admin"], help="查询类型")
    ap.add_argument("value", nargs="?", default="", help="查询值（如 浙B / 0574 / 嘉兴）")
    ap.add_argument("--selftest", action="store_true", help="运行自检")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.kind or not args.value:
        ap.error("需要 <plate|area-code|admin> <value> 或 --selftest")

    if args.kind == "plate":
        res = lookup_plate(args.value)
    elif args.kind == "area-code":
        res = lookup_area_code(args.value)
    else:
        res = lookup_admin(args.value)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
