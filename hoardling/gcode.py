"""Read sliced files: G-code (.gcode) and Prusa's binary G-code (.bgcode).

Gives the slicer's settings and estimates, the preview picture the slicer put in the file, and the printed
lines as a triangle mesh for the 3D viewer.

Binary G-code is read with Prusa's libbgcode, through its Python module pybgcode. That library is optional and
is not part of Hoardling3D: it has its own license (AGPL-3.0). See THIRD_PARTY.md.
"""

import base64
import importlib
import importlib.util
import json
import math
import os
import re
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import numpy as np

GCODE_EXTS = {".gcode", ".bgcode"}

HEAD_BYTES = 4_000_000  # the slicer's pictures are at the start of the file...
TAIL_BYTES = 1_000_000  # ...and most put their settings at the end
MIN_PICTURE = 64  # pixels; smaller pictures are icons for the printer's screen
MAX_PICTURE = 2048  # pixels; anything larger is not a slicer preview
MAX_TUBES = 400_000  # printed lines drawn as solid tubes; longer prints are simplified


class GcodeError(Exception):
    pass


# ---- binary G-code ----


def bgcode_available():
    return importlib.util.find_spec("pybgcode") is not None


_import_lock = threading.Lock()  # previews and indexing load it from several threads


def _add_memopen():
    """Make pybgcode importable on Windows. It imports a function, memopen, that its Windows build leaves out
    (seen in 0.3.0), so load its compiled part first and put a stand-in there. Hoardling3D doesn't use memopen."""
    name = "pybgcode._bgcode"
    package = importlib.util.find_spec("pybgcode")
    if package is None or name in sys.modules:
        return
    for folder in package.submodule_search_locations:
        for file in Path(folder).glob("_bgcode*.pyd"):
            spec = importlib.util.spec_from_file_location(name, file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if not hasattr(module, "memopen"):
                module.memopen = None
            sys.modules[name] = module
            return


def _pybgcode():
    try:
        with _import_lock:
            if sys.platform == "win32":
                _add_memopen()
            import pybgcode
    except ImportError as e:
        raise GcodeError(
            "Binary G-code needs Prusa's libbgcode, which the downloads don't include.\n"
            "See “Binary G-code” in the README."
        ) from e
    return pybgcode


@contextmanager
def _open_bgcode(path):
    bg = _pybgcode()
    f = bg.open(str(path), "rb")
    if not f or not bg.is_open(f):
        raise GcodeError("Could not open file")
    try:
        yield bg, f
    finally:
        bg.close(f)


def _text_lines(path):
    """The lines of G-code in the file.

    Binary G-code is decoded block by block rather than with libbgcode's from_binary_to_ascii, which can crash
    on a damaged or malicious file (https://github.com/prusa3d/libbgcode/issues/69)."""
    if not str(path).lower().endswith(".bgcode"):
        with open(path, encoding="utf-8", errors="replace") as f:
            yield from f
        return
    with _open_bgcode(path) as (bg, f):

        def check(result):
            if result != bg.EResult.Success:
                raise GcodeError(f"Could not read file: {bg.translate_result(result)}")

        _result, header = bg.get_header(f)
        raw = importlib.import_module("pybgcode._bgcode")  # for two things the package doesn't export
        position, size = 10, os.path.getsize(path)  # after the file header
        while position < size:
            block_header = bg.BlockHeader()
            check(bg.read_next_block_header(f, header, block_header))
            position += block_header.get_size() + raw.block_content_size(header, block_header)
            if block_header.type == int(bg.EBlockType.GCode):
                block = raw.GCodeBlock()
                check(block.read_data(f, header, block_header))
                yield from block.raw_data.splitlines()
            else:
                check(bg.skip_block_content(f, header, block_header))


# ---- settings and estimates ----

_SETTING = re.compile(r"^;\s*([A-Za-z][^=:\n]{0,60}?)\s*[=:]\s*(.*?)\s*$", re.M)


def _head_and_tail(path):
    with open(path, "rb") as f:
        head = f.read(HEAD_BYTES)
        size = f.seek(0, os.SEEK_END)
        f.seek(max(len(head), size - TAIL_BYTES))
        tail = f.read()
    return head.decode("utf-8", errors="replace"), tail.decode("utf-8", errors="replace")


def _settings(path):
    if str(path).lower().endswith(".bgcode"):
        found = {}
        with _open_bgcode(path) as (bg, f):
            for kind in ("slicer", "print", "printer", "file"):
                found.update(bg.read_metadata(f, kind) or {})
        return found
    found = {}
    for part in _head_and_tail(path):
        for key, value in _SETTING.findall(part):
            found.setdefault(key, value)
    return found


def _each(value):
    """One value per extruder ("PLA;PLA" or "0.4,0.4") as its distinct values."""
    parts = [p.strip().strip('"') for p in re.split(r"[;,]", value)]
    return ", ".join(dict.fromkeys(p for p in parts if p))


def _duration(seconds):
    minutes = round(float(seconds) / 60)
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"


def gcode_meta(path):
    """One line about the print, for the details panel and search: printer, filament, time and so on."""
    s = _settings(path)

    def first(*keys):
        return next((s[k] for k in keys if s.get(k, "").strip('" ')), "")

    time = first("estimated printing time (normal mode)", "total estimated time", "model printing time")
    if not time and re.fullmatch(r"[\d.]+", s.get("TIME", "")):  # Cura: seconds
        time = _duration(s["TIME"])
    grams = first("total filament used [g]", "filament used [g]", "total filament weight [g]")
    layer = first("layer_height", "Layer height")
    nozzle = _each(first("nozzle_diameter"))
    facts = [
        ("Printer", first("printer_model", "TARGET_MACHINE.NAME").strip('"')),
        ("Print time", time.split(";")[0]),
        ("Filament", _each(first("filament_type"))),
        ("Filament used", f"{_each(grams)} g" if grams else first("Filament used")),
        ("Layer height", f"{layer} mm" if layer else ""),
        ("Nozzle", f"{nozzle} mm" if nozzle else ""),
        ("Profile", _each(first("print_settings_id"))),
        ("Objects", ", ".join(_object_names(s.get("objects_info", "")))),
        ("Slicer", first("Producer", "Generator")),
    ]
    return " · ".join(f"{label}: {value}" for label, value in facts if value)


def _object_names(info):
    try:
        return list(dict.fromkeys(str(o["name"]) for o in json.loads(info)["objects"]))
    except (ValueError, KeyError, TypeError):
        return []


# ---- the slicer's preview picture ----

_PICTURE = re.compile(
    r"^; thumbnail(?:_(QOI|JPG|PNG))? begin (\d+)\s*x\s*(\d+)[^\n]*\n(.*?)^; thumbnail(?:_\w+)? end", re.S | re.M
)


def _pictures(path):
    """(width, height, get_bytes) for each picture in the file."""
    if str(path).lower().endswith(".bgcode"):
        with _open_bgcode(path) as (bg, f):
            for t in bg.read_thumbnails(f):
                yield t["meta"].width, t["meta"].height, lambda t=t: bytes(t["bytes"])
        return
    for _kind, width, height, body in _PICTURE.findall(_head_and_tail(path)[0]):
        yield int(width), int(height), lambda body=body: base64.b64decode(re.sub(r"[;\s]", "", body))


def picture(path):
    """The largest picture the slicer put in the file, as a QImage, or None if there isn't a useful one."""
    from PySide6.QtGui import QImage

    usable = [p for p in _pictures(path) if MIN_PICTURE <= max(p[0], p[1]) <= MAX_PICTURE]
    for _w, _h, get_bytes in sorted(usable, key=lambda p: p[0] * p[1], reverse=True):
        try:
            data = get_bytes()
            image = _decode_qoi(data) if data[:4] == b"qoif" else QImage.fromData(data)
        except (ValueError, IndexError):
            continue  # damaged: try the next one
        if not image.isNull():
            return image
    return None


def _decode_qoi(data):
    """Decode a QOI picture (https://qoiformat.org), which Qt can't read."""
    from PySide6.QtGui import QImage

    width, height = int.from_bytes(data[4:8], "big"), int.from_bytes(data[8:12], "big")
    if not (0 < width <= MAX_PICTURE and 0 < height <= MAX_PICTURE):
        raise ValueError("bad QOI size")
    total = width * height
    seen = [(0, 0, 0, 0)] * 64
    r, g, b, a = 0, 0, 0, 255
    out = bytearray()
    i, count = 14, 0
    while count < total:
        op = data[i]
        i += 1
        run = 1
        if op == 0xFE:
            r, g, b = data[i], data[i + 1], data[i + 2]
            i += 3
        elif op == 0xFF:
            r, g, b, a = data[i], data[i + 1], data[i + 2], data[i + 3]
            i += 4
        elif op < 0x40:
            r, g, b, a = seen[op]
        elif op < 0x80:
            r = (r + ((op >> 4) & 3) - 2) & 255
            g = (g + ((op >> 2) & 3) - 2) & 255
            b = (b + (op & 3) - 2) & 255
        elif op < 0xC0:
            dg = (op & 63) - 32
            r = (r + dg + (data[i] >> 4) - 8) & 255
            g = (g + dg) & 255
            b = (b + dg + (data[i] & 15) - 8) & 255
            i += 1
        else:
            run = (op & 63) + 1
        seen[(r * 3 + g * 5 + b * 7 + a * 11) % 64] = (r, g, b, a)
        run = min(run, total - count)
        out += bytes((r, g, b, a)) * run
        count += run
    return QImage(bytes(out), width, height, width * 4, QImage.Format.Format_RGBA8888).copy()


# ---- printed lines ----

_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
# Printed, but not part of the model: the purge line, skirt, brim and wipe tower.
_NOT_MODEL = re.compile(r"custom|skirt|brim|wipe|prime|purge", re.I)
_OUTSIDE = re.compile(r"external|outer|overhang|top|bottom|bridge|skin|support", re.I)
_TYPE_PREFIXES = (";TYPE:", "; FEATURE:")
_WIDTH_PREFIXES = (";WIDTH:", "; LINE_WIDTH:")
_HEIGHT_PREFIXES = (";HEIGHT:", "; LAYER_HEIGHT:")


def _read_lines(f):
    """Printed lines as an array of (x0, y0, z0, x1, y1, z1, width, height, type), and the type names."""
    rows, types = [], {"": 0}
    x = y = z = e = 0.0
    relative = relative_e = False
    width, height, kind = 0.45, 0.2, 0
    for line in f:
        if line[:1] == ";":
            if line.startswith(_TYPE_PREFIXES):
                kind = types.setdefault(line.split(":", 1)[1].strip(), len(types))
            elif line.startswith(_WIDTH_PREFIXES + _HEIGHT_PREFIXES):
                try:
                    value = float(line.split(":", 1)[1])
                except ValueError:
                    continue
                if 0 < value < 10:
                    if line.startswith(_WIDTH_PREFIXES):
                        width = value
                    else:
                        height = value
            continue
        if line[:1] not in ("G", "M"):
            continue
        words = _WORD.findall(line.split(";", 1)[0])
        if not words:
            continue
        code = words[0][0] + words[0][1].lstrip("0") if words[0][1].strip("0") else words[0][0] + "0"
        if code in ("G0", "G1", "G2", "G3"):
            to = {k: float(v) for k, v in words[1:]}
            nx, ny, nz = to.get("X"), to.get("Y"), to.get("Z")
            nx = x if nx is None else x + nx if relative else nx
            ny = y if ny is None else y + ny if relative else ny
            nz = z if nz is None else z + nz if relative else nz
            pushed = 0.0
            if "E" in to:
                pushed = to["E"] if relative_e else to["E"] - e
                e += pushed
            if pushed > 0:
                if code in ("G2", "G3") and ("I" in to or "J" in to):
                    arc = _arc(x, y, nx, ny, to.get("I", 0.0), to.get("J", 0.0), code == "G2")
                    px, py, pz = x, y, z
                    for n, (ax, ay) in enumerate(arc, 1):
                        az = z + (nz - z) * n / len(arc)
                        rows.append((px, py, pz, ax, ay, az, width, height, kind))
                        px, py, pz = ax, ay, az
                elif nx != x or ny != y:
                    rows.append((x, y, z, nx, ny, nz, width, height, kind))
            x, y, z = nx, ny, nz
        elif code == "G90":
            relative = relative_e = False
        elif code == "G91":
            relative = relative_e = True
        elif code == "M82":
            relative_e = False
        elif code == "M83":
            relative_e = True
        elif code == "G92":
            for k, v in words[1:]:
                if k == "X":
                    x = float(v)
                elif k == "Y":
                    y = float(v)
                elif k == "Z":
                    z = float(v)
                elif k == "E":
                    e = float(v)
    return np.array(rows, dtype=np.float64).reshape(-1, 9), list(types)


def _arc(x, y, nx, ny, i, j, clockwise):
    """Points along a G2/G3 arc, ending at (nx, ny)."""
    cx, cy, radius = x + i, y + j, math.hypot(i, j)
    start = math.atan2(y - cy, x - cx)
    sweep = math.atan2(ny - cy, nx - cx) - start
    if clockwise and sweep >= -1e-9:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 1e-9:
        sweep += 2 * math.pi
    steps = max(1, min(180, math.ceil(abs(sweep) / math.radians(10))))
    points = [
        (cx + radius * math.cos(start + sweep * n / steps), cy + radius * math.sin(start + sweep * n / steps))
        for n in range(1, steps)
    ]
    return points + [(nx, ny)]


def load_gcode(path):
    """The printed lines as (vertices, faces), without the purge line, skirt, brim and wipe tower."""
    lines, types = _read_lines(_text_lines(path))
    if not len(lines):
        raise GcodeError("File contains no printed lines")
    kinds = lines[:, 8].astype(int)
    model = np.array([not _NOT_MODEL.search(t) for t in types])[kinds]
    if model.any():
        lines, kinds = lines[model], kinds[model]
    if len(lines) > MAX_TUBES:  # leave out what is hidden inside
        outside = np.array([bool(_OUTSIDE.search(t)) for t in types])[kinds]
        if outside.any():
            lines = lines[outside]
    return _tubes(lines) if len(lines) <= MAX_TUBES else _ribbons(lines)


def _ends(lines):
    a, b = lines[:, 0:3].copy(), lines[:, 3:6].copy()
    a[:, 2] -= lines[:, 7] / 2  # the nozzle is at the top of the line it prints
    b[:, 2] -= lines[:, 7] / 2
    along = b[:, :2] - a[:, :2]
    along /= np.maximum(np.linalg.norm(along, axis=1), 1e-9)[:, None]
    side = np.column_stack([-along[:, 1], along[:, 0], np.zeros(len(lines))]) * (lines[:, 6] / 2)[:, None]
    up = np.column_stack([np.zeros((len(lines), 2)), lines[:, 7] / 2])
    return a, b, side, up


def _faces(pattern, per_line, count):
    return (np.array(pattern)[None] + np.arange(count)[:, None, None] * per_line).reshape(-1, 3)


def _tubes(lines):
    """Each line as a tube with a diamond cross-section, as wide and high as it is printed."""
    a, b, side, up = _ends(lines)
    verts = np.stack([a + side, a + up, a - side, a - up, b + side, b + up, b - side, b - up], axis=1)
    pattern = []
    for k in range(4):
        n = (k + 1) % 4
        pattern += [(k, k + 4, n), (n, k + 4, n + 4)]
    return verts.reshape(-1, 3), _faces(pattern, 8, len(lines)).astype(np.int64)


def _ribbons(lines):
    """Each line as an upright strip: a quarter of the triangles, for very long prints."""
    a, b, _side, up = _ends(lines)
    verts = np.stack([a - up, a + up, b - up, b + up], axis=1)
    return verts.reshape(-1, 3), _faces([(0, 2, 1), (1, 2, 3)], 4, len(lines)).astype(np.int64)
