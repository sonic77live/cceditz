"""Background removal for pictures (still frames, photos): a soft cut-out with transparency.

Two methods:

* **AI**: a small segmentation network (U2-Net family, run with onnxruntime on the CPU) finds the subject. The model file is
  downloaded once into `%APPDATA%\\CCEditz\\models` (4 MB / 43 MB / 176 MB).
* **Color key**: everything that has the color of the background (a green screen, a plain wall) becomes transparent.

Both give a *matte*: one number from 0 (gone) to 1 (kept) per pixel. The matte is then refined (cut-off, softness, grow or
shrink the edge, feather) with plain numpy, which is fast enough to be done again while a slider moves. The result is a
PNG with an alpha channel that replaces the picture on the clip; the original stays in the media.
"""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from .model import Asset, Project, new_id
from .stills import stills_dir

RELEASE = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"
MODELS = {  # label: (file, download size in MB, what it is good at)
    "Fast": ("u2netp.onnx", 5, "tiny model, good for clean shapes"),
    "Balanced": ("silueta.onnx", 43, "good all-round cut-outs"),
    "Best": ("u2net.onnx", 176, "finest edges, hair and fabric, slower"),
}
SIZE = 320                      # the networks look at the picture at 320 x 320
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)

DEFAULTS = {"method": "ai", "model": "Balanced", "cutoff": 0.5, "softness": 0.15, "shift": 0, "feather": 1.0,
            "key": "", "tolerance": 0.28}


def models_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    folder = Path(base) / "CCEditz" / "models"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def model_path(label: str) -> Path:
    return models_dir() / MODELS[label][0]


def model_ready(label: str) -> bool:
    return model_path(label).exists()


def download_model(label: str, report=None) -> Path:
    """Fetches a model file (only the first time). `report` gets (0..1, text)."""
    path = model_path(label)
    if path.exists():
        return path
    file, megabytes, _ = MODELS[label]
    temporary = path.with_suffix(".part")
    request = urllib.request.Request(RELEASE + file, headers={"User-Agent": "CCEditz"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(temporary, "wb") as out:
            total = int(response.headers.get("Content-Length") or megabytes * 1_000_000)
            done = 0
            while True:
                block = response.read(1 << 18)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if report:
                    report((min(1.0, done / total), f"Downloading the {label.lower()} model ({megabytes} MB)…"))
    except Exception as error:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f"The {label.lower()} model could not be downloaded ({error}). Check your internet connection, "
                           f"or put {file} into {models_dir()}.") from error
    if temporary.stat().st_size < 1_000_000:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f"The downloaded {label.lower()} model is damaged. Try again.")
    temporary.replace(path)
    return path


_sessions: dict[str, object] = {}


def _session(label: str):
    if label not in _sessions:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.log_severity_level = 3
        _sessions[label] = ort.InferenceSession(str(model_path(label)), options, providers=["CPUExecutionProvider"])
    return _sessions[label]


# --- images <-> arrays ---------------------------------------------------------------------------------------------------

def to_rgba(image: QImage) -> np.ndarray:
    """(height, width, 4) uint8 array, straight (not premultiplied) alpha."""
    img = image.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    data = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.bytesPerLine() * h)
    return data.reshape(h, img.bytesPerLine() // 4, 4)[:, :w].copy()


def from_rgba(array: np.ndarray) -> QImage:
    array = np.ascontiguousarray(array, dtype=np.uint8)
    h, w = array.shape[:2]
    return QImage(array.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


def _resize_plane(plane: np.ndarray, width: int, height: int) -> np.ndarray:
    """A 0..1 float plane to another size (smooth)."""
    small = np.ascontiguousarray((np.clip(plane, 0, 1) * 255 + 0.5).astype(np.uint8))
    h, w = small.shape
    image = QImage(small.data, w, h, w, QImage.Format.Format_Grayscale8)
    scaled = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    data = np.frombuffer(scaled.constBits(), dtype=np.uint8, count=scaled.bytesPerLine() * height)
    return data.reshape(height, scaled.bytesPerLine())[:, :width].astype(np.float32) / 255.0


# --- finding the subject ---------------------------------------------------------------------------------------------------

def ai_matte(image: QImage, label: str, report=None) -> np.ndarray:
    """The raw matte (0..1, the size of the picture) from the segmentation network."""
    download_model(label, report)
    if report:
        report((None, "Finding the subject…"))
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    small = rgb.scaled(SIZE, SIZE, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    data = np.frombuffer(small.constBits(), dtype=np.uint8, count=small.bytesPerLine() * SIZE)
    pixels = data.reshape(SIZE, small.bytesPerLine())[:, : SIZE * 3].reshape(SIZE, SIZE, 3).astype(np.float32)
    pixels = pixels / max(float(pixels.max()), 1e-6)
    pixels = (pixels - np.array(MEAN, dtype=np.float32)) / np.array(STD, dtype=np.float32)
    session = _session(label)
    tensor = pixels.transpose(2, 0, 1)[None].astype(np.float32)
    result = session.run(None, {session.get_inputs()[0].name: tensor})[0]
    matte = np.asarray(result)[0, 0]
    low, high = float(matte.min()), float(matte.max())
    matte = (matte - low) / max(high - low, 1e-8)
    return _resize_plane(matte, image.width(), image.height())


def key_matte(image: QImage, key: str = "", tolerance: float = 0.28, softness: float = 0.15) -> np.ndarray:
    """1 where a pixel differs from the key color, 0 where it matches it. An empty `key` takes the color of the picture's
    border (a plain background)."""
    rgb = to_rgba(image)[..., :3].astype(np.float32) / 255.0
    if key:
        c = QColor(key)
        target = np.array([c.redF(), c.greenF(), c.blueF()], dtype=np.float32)
    else:
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        target = np.median(border, axis=0)
    distance = np.sqrt(((rgb - target) ** 2).sum(axis=2) / 3.0)  # 0 (same) .. 1 (opposite)
    return _smoothstep((distance - tolerance) / max(softness, 1e-3))


# --- refining the matte ---------------------------------------------------------------------------------------------------

def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _slide(a: np.ndarray, r: int, axis: int, grow: bool) -> np.ndarray:
    padded = np.pad(a, [(r, r) if i == axis else (0, 0) for i in range(2)], mode="edge")
    n = a.shape[axis]
    out = None
    for k in range(2 * r + 1):
        part = padded[k:k + n] if axis == 0 else padded[:, k:k + n]
        out = part if out is None else (np.maximum(out, part) if grow else np.minimum(out, part))
    return out


def grow_or_shrink(matte: np.ndarray, pixels: int) -> np.ndarray:
    """Moves the edge of the cut-out outwards (positive) or inwards (negative)."""
    r = abs(int(pixels))
    if r == 0:
        return matte
    grow = pixels > 0
    return _slide(_slide(matte, r, 0, grow), r, 1, grow)


def feather(matte: np.ndarray, radius: float) -> np.ndarray:
    """Softens the edge with a box blur (done twice, which is close to a Gaussian)."""
    r = int(round(radius))
    if r < 1:
        return matte
    out = matte
    for _ in range(2):
        for axis in (0, 1):
            padded = np.pad(out, [(r + 1, r) if i == axis else (0, 0) for i in range(2)], mode="edge")
            c = np.cumsum(padded, axis=axis, dtype=np.float64)
            n = out.shape[axis]
            hi = c[2 * r + 1:2 * r + 1 + n] if axis == 0 else c[:, 2 * r + 1:2 * r + 1 + n]
            lo = c[:n] if axis == 0 else c[:, :n]
            out = ((hi - lo) / (2 * r + 1)).astype(np.float32)
    return out


def refine(matte: np.ndarray, cutoff: float = 0.5, softness: float = 0.15, shift: int = 0, blur: float = 1.0) -> np.ndarray:
    """Turns the raw matte into the final alpha: a soft threshold around `cutoff`, then the edge moved by `shift` pixels
    and feathered by `blur` pixels."""
    a = _smoothstep((matte - (cutoff - softness)) / max(2 * softness, 1e-3))
    a = grow_or_shrink(a, shift)
    return np.clip(feather(a, blur), 0.0, 1.0)


def apply_alpha(image: QImage, alpha: np.ndarray) -> QImage:
    """The picture with `alpha` (0..1) as its transparency. An alpha the picture already has is kept (multiplied)."""
    rgba = to_rgba(image)
    rgba[..., 3] = np.clip(rgba[..., 3].astype(np.float32) * alpha, 0, 255).astype(np.uint8)
    return from_rgba(rgba)


# --- the whole job -------------------------------------------------------------------------------------------------------

_matte_cache: dict[tuple, np.ndarray] = {}


def raw_matte(source: Asset, settings: dict, report=None) -> np.ndarray:
    """The raw matte of a picture for these settings (kept, so moving the sliders does not run the network again)."""
    method = settings["method"]
    key = (source.id, method, settings["model"] if method == "ai" else (settings["key"], round(settings["tolerance"], 3)))
    if key not in _matte_cache:
        if len(_matte_cache) >= 6:
            _matte_cache.pop(next(iter(_matte_cache)))
        image = QImage(source.path)
        if image.isNull():
            raise RuntimeError(f"{source.name} could not be opened.")
        if method == "ai":
            _matte_cache[key] = ai_matte(image, settings["model"], report)
        else:
            _matte_cache[key] = key_matte(image, settings["key"], settings["tolerance"], settings["softness"])
    return _matte_cache[key]


def remove_background(project: Project, picture: Asset, settings: dict | None = None, report=None) -> Asset:
    """Cuts the subject out of a picture and returns the new asset (not yet in the project). Works from the original when
    `picture` is already a cut-out."""
    settings = {**DEFAULTS, **(settings or {})}
    source = next((a for a in project.assets if a.id == picture.origin), picture) if picture.origin else picture
    matte = raw_matte(source, settings, report)
    if report:
        report((None, "Cutting out…"))
    if settings["method"] == "ai":
        alpha = refine(matte, settings["cutoff"], settings["softness"], int(settings["shift"]), settings["feather"])
    else:  # a color key is already thresholded; only the edge shape is refined
        alpha = np.clip(feather(grow_or_shrink(matte, int(settings["shift"])), settings["feather"]), 0.0, 1.0)
    image = apply_alpha(QImage(source.path), alpha)
    path = stills_dir() / f"{new_id()}.png"
    image.save(str(path), "PNG")
    name = f"{Path(source.name).stem} · cut-out"
    return Asset(new_id(), "image", name, str(path), None, source.width, source.height, False, origin=source.id,
                 matte=dict(settings))
