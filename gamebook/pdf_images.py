"""Prepare raster variants only after pagination; artwork on disk is always the source."""
from dataclasses import dataclass
import hashlib
import io
import zlib

import pymupdf as pdf


# (maximum ppi, Pillow JPEG quality); None means lossless.
PROFILES = {
    "draft": {"interior": (100, 70), "cover": (120, 70), "sheet": (150, None)},
    "digital": {"interior": (180, 85), "cover": (200, 88), "sheet": (300, None)},
    "print": {"interior": (300, 95), "cover": (300, 95), "sheet": (300, None)},
    "original": None,
}


@dataclass
class Variant:
    data: bytes
    size: tuple
    mode: str
    encoding: str


class ImageExport:
    def __init__(self, profile, lossless=False):
        self.profile = profile
        self.lossless = lossless
        self.cache = {}
        self.placements = []
        self.sources = {}
        self.fallbacks = 0

    def source_info(self, path):
        from PIL import Image
        if path not in self.sources:
            with Image.open(path) as src:
                self.sources[path] = hashlib.sha256(path.read_bytes()).digest(), src.size
        return self.sources[path]

    def record_original(self, path, role):
        self.source_info(path.resolve())
        self.placements.append((role, path.resolve(), None))

    def insert(self, page, rect, path, role, *, mono=False, background=None):
        path = path.resolve()
        variant = None
        try:
            digest, (width, height) = self.source_info(path)
            if self.profile != "original":
                ppi, quality = PROFILES[self.profile][role]
                fit = min(rect.width / width, rect.height / height)
                w, h = width * fit, height * fit
                scale = min(1, max(1, round(w*ppi/72))/width, max(1, round(h*ppi/72))/height)
                size = max(1, round(width*scale)), max(1, round(height*scale))
                lossless = role == "sheet" or (role == "interior" and self.lossless)
                key = digest, size, mono, quality, lossless, background, role
                if key not in self.cache:
                    self.cache[key] = encode(path, size, role, mono, quality, lossless, background)
                variant = self.cache[key]
                # Use the source aspect even when pixel rounding changes the variant aspect slightly.
                x, y = (rect.x0+rect.x1-w)/2, (rect.y0+rect.y1-h)/2
                page.insert_image(pdf.Rect(x,y,x+w,y+h), stream=variant.data, keep_proportion=False)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Warning: {role} optimisation failed for {path}: {exc}; using original")
            self.fallbacks += 1
            variant = None
        if variant is None:
            page.insert_image(rect, filename=str(path))
        self.placements.append((role, path, variant))

    def report(self, path, verbose):
        with pdf.open(path) as doc:
            objects = {im[0]: im for page in doc for im in page.get_images()}
            masks = {im[1] for im in objects.values() if im[1]}
            print(f"PDF quality {self.profile}: {len(self.placements)} placements, "
                  f"{len(set(d for d,_ in self.sources.values()))} unique sources, {len(objects)} embedded variants, "
                  f"{len(masks)} masks, {self.fallbacks} fallbacks; {path.stat().st_size:,} bytes.")
            if verbose:
                for role, file, v in self.placements:
                    source = self.sources.get(file)
                    detail = f"{v.size} {v.mode} {v.encoding}, {len(v.data):,} encoded bytes" if v else "original embedding"
                    print(f"{role} {file}: {file.stat().st_size:,} disk bytes, {source[1] if source else '?'} -> {detail}")
                for xref in sorted(objects.keys() | masks):
                    im = objects.get(xref)
                    label = f"{im[2]}x{im[3]} {im[5]} {im[8]}" if im else "alpha mask"
                    print(f"PDF object {xref}: {label}, {len(doc.xref_stream_raw(xref)):,} actual stream bytes")


def encode(path, size, role, mono, quality, lossless, background):
    from PIL import Image
    with Image.open(path) as src:
        img = src.copy()
        alpha = "A" in img.getbands() or "transparency" in img.info
        if alpha:
            img = img.convert("RGBA")
            if img.getchannel("A").getextrema() == (255, 255):
                img = img.convert("RGB")
            elif background is not None:
                base = Image.new("RGB", img.size, background)
                base.paste(img, mask=img.getchannel("A"))
                img = base
        transparent = img.mode == "RGBA"
        mode = img.mode
        if transparent:
            lossless = True
        elif role == "cover":
            mode = "RGB"
        elif mode == "1":
            lossless = True
        elif mono or role == "sheet":
            mode = "L"
        elif mode != "L":
            mode = "RGB"
        if (src.format == "JPEG" and src.size == size and mode == src.mode
                and not lossless and not alpha):
            return Variant(path.read_bytes(), size, mode, "JPEG passthrough")
        img = img.convert(mode)
        if img.size != size:
            img = img.resize(size, Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        if not lossless:
            img.save(buffer, format="JPEG", quality=quality, optimize=True)
            jpeg = buffer.getvalue()
            # MuPDF normally embeds PNG pixels as Flate, not the original PNG container.
            if role != "interior" or len(zlib.compress(img.tobytes())) >= len(jpeg):
                return Variant(jpeg, size, mode, "JPEG")
            buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        return Variant(buffer.getvalue(), size, mode, "lossless")
