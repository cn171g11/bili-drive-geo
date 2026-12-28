# Third-Party Notices

This skill incorporates third-party code and reference data. Their licenses apply separately from the repository's MIT license.

## Oldcircle/geo-sleuth
- Source: https://github.com/Oldcircle/geo-sleuth
- Adapted code (MIT License, Copyright (c) 2026 Oldcircle):
  - `scripts/cn_poi_lookup.py` (adapted from `skills/geo-sleuth/scripts/poi.py`)
  - `scripts/ocr_multiscale.py` (adapted from `skills/geo-sleuth/scripts/ocr.py`)
  - `scripts/cn_clue_lookup.py` (offline lookup wrapper for the regional data tables)

## Regional data

These JSON tables are bundled via `geo-sleuth/skills/geo-sleuth/regions/cn/data/` and retain their original source and license metadata.

| File | Original source | License |
| --- | --- | --- |
| `assets/cn_data/admin.json` | [modood/Administrative-divisions-of-China](https://github.com/modood/Administrative-divisions-of-China) | [WTFPL](https://github.com/modood/Administrative-divisions-of-China/blob/master/LICENSE) |
| `assets/cn_data/area_codes.json` | [Wikipedia contributors: 中国大陆固定电话号码](https://zh.wikipedia.org/wiki/中国大陆固定电话号码) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| `assets/cn_data/plates.json` | [Wikipedia contributors: 中华人民共和国民用机动车号牌](https://zh.wikipedia.org/wiki/中华人民共和国民用机动车号牌) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |

## Upstream MIT license text

MIT License

Copyright (c) 2026 Oldcircle

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
