"""Code 128 (set B) barcode as SVG, so bundle codes print as scannable stickers.

No internet or external library needed. A cheap USB/Bluetooth barcode scanner
reads these and "types" the code, exactly like typing the handwritten code.
"""

_PATTERNS = [
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212",
    "221213", "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221",
    "223211", "221132", "221231", "213212", "223112", "312131", "311222", "321122", "321221",
    "312212", "322112", "322211", "212123", "212321", "232121", "111323", "131123", "131321",
    "112313", "132113", "132311", "211313", "231113", "231311", "112133", "112331", "132131",
    "113123", "113321", "133121", "313121", "211331", "231131", "213113", "213311", "213131",
    "311123", "311321", "331121", "312113", "312311", "332111", "314111", "221411", "431111",
    "111224", "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111", "111242",
    "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311",
    "113141", "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
]
_START_B = 104
_STOP = 106


def code128_modules(text: str):
    values = [_START_B]
    for ch in text:
        o = ord(ch)
        if o < 32 or o > 126:
            raise ValueError(f"Unsupported character in code: {ch!r}")
        values.append(o - 32)
    checksum = values[0]
    for i, v in enumerate(values[1:], start=1):
        checksum += i * v
    values.append(checksum % 103)
    values.append(_STOP)
    widths = "".join(_PATTERNS[v] for v in values)
    return [int(w) for w in widths]


def code128_svg(text: str, module: float = 2.0, height: float = 50.0) -> str:
    widths = code128_modules(text)
    quiet = 10 * module
    x = quiet
    rects = []
    for i, w in enumerate(widths):
        width = w * module
        if i % 2 == 0:  # bars at even positions, spaces at odd
            rects.append(f'<rect x="{x:.1f}" y="0" width="{width:.1f}" height="{height:.1f}"/>')
        x += width
    total = x + quiet
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total:.1f} {height:.1f}" '
        f'width="{total:.1f}" height="{height:.1f}" preserveAspectRatio="none">'
        f'<g fill="#000">{"".join(rects)}</g></svg>'
    )
