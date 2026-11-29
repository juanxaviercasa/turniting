"""Capa 2A — Limpiador forense en Python puro de C2PA/JUMBF, EXIF, XMP y prompts IA en imagenes.

Opera de forma 100% lossless a nivel binario sobre:
- PNG: elimina chunks `caBX` (C2PA/JUMBF), `eXIf`, `tEXt`, `iTXt`, `zTXt` (prompts de Stable Diffusion,
  ComfyUI, Midjourney, DALL-E, XMP), `tIME` y `oFFs`.
- JPEG: elimina segmentos `APP11` (C2PA/JUMBF), `APP1` (EXIF/XMP/Adobe), `APP13` (IPTC/Photoshop),
  `COM` (comentarios) y `APP12`, preservando intactos los datos de imagen (SOS) e ICC_PROFILE.
- WebP: elimina chunks RIFF `EXIF`, `XMP `, `C2PA`, `JUMB` y actualiza flags VP8X + tamano RIFF.
- Otros formatos (TIFF/BMP/GIF): limpieza segura mediante re-codificacion limpia con Pillow.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_STRIP_CHUNKS = {b"caBX", b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"}


@dataclass
class MediaScrubResult:
    cleaned_bytes: bytes
    format_detected: str
    removed_items: list[str] = field(default_factory=list)
    had_c2pa: bool = False
    original_size: int = 0
    cleaned_size: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_detected": self.format_detected,
            "had_c2pa": self.had_c2pa,
            "removed_count": len(self.removed_items),
            "removed_items": self.removed_items,
            "original_size": self.original_size,
            "cleaned_size": self.cleaned_size,
            "bytes_saved": max(0, self.original_size - self.cleaned_size),
        }


def _scrub_png(data: bytes) -> MediaScrubResult:
    out = bytearray(PNG_SIGNATURE)
    pos = 8
    n = len(data)
    removed: list[str] = []
    had_c2pa = False

    while pos + 8 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 12 + length
        if chunk_end > n:
            # Archivo truncado: preservar resto para no corromper
            out.extend(data[pos:])
            break

        chunk_payload = data[pos + 8 : pos + 8 + length]

        if chunk_type in PNG_STRIP_CHUNKS:
            type_str = chunk_type.decode("ascii", errors="replace")
            if chunk_type == b"caBX" or b"c2pa" in chunk_payload.lower() or b"jumb" in chunk_payload.lower():
                had_c2pa = True
                removed.append(f"C2PA/JUMBF manifest (PNG chunk {type_str}, {length} bytes)")
            elif chunk_type in {b"tEXt", b"iTXt", b"zTXt"}:
                keyword = chunk_payload.split(b"\x00", 1)[0].decode("latin-1", errors="replace")[:40]
                label = "AI Prompt / XMP" if keyword.lower() in {"parameters", "prompt", "workflow", "xml:com.adobe.xmp", "description", "software", "comment"} else "Text Metadata"
                removed.append(f"{label} (PNG {type_str}: {keyword or 'anon'}, {length} bytes)")
            elif chunk_type == b"eXIf":
                removed.append(f"EXIF metadata (PNG eXIf, {length} bytes)")
            else:
                removed.append(f"Metadata chunk (PNG {type_str}, {length} bytes)")
        else:
            out.extend(data[pos:chunk_end])

        pos = chunk_end
        if chunk_type == b"IEND":
            break

    cleaned = bytes(out)
    return MediaScrubResult(
        cleaned_bytes=cleaned,
        format_detected="PNG",
        removed_items=removed,
        had_c2pa=had_c2pa,
        original_size=len(data),
        cleaned_size=len(cleaned),
    )


def _scrub_jpeg(data: bytes) -> MediaScrubResult:
    out = bytearray(b"\xff\xd8")
    pos = 2
    n = len(data)
    removed: list[str] = []
    had_c2pa = False

    while pos < n:
        if data[pos] != 0xFF:
            out.extend(data[pos:])
            break

        # Saltar padding 0xFF repetido
        marker_start = pos
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1

        # Marcadores sin payload (SOI, EOI, RST0..RST7, TEM)
        if marker == 0xD9:  # EOI
            out.extend(b"\xff\xd9")
            break
        if marker == 0x01 or (0xD0 <= marker <= 0xD7):
            out.extend(bytes([0xFF, marker]))
            continue

        # SOS (Start of Scan): copiar datos de imagen intactos hasta EOI
        if marker == 0xDA:
            out.extend(data[marker_start:])
            break

        if pos + 2 > n:
            out.extend(data[marker_start:])
            break

        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        seg_end = pos + seg_len
        if seg_len < 2 or seg_end > n:
            out.extend(data[marker_start:])
            break

        payload = data[pos + 2 : seg_end]

        strip_this = False
        if marker == 0xEB:  # APP11 -> JUMBF / C2PA
            strip_this = True
            if b"c2pa" in payload.lower() or b"jumb" in payload.lower() or payload.startswith(b"JP"):
                had_c2pa = True
                removed.append(f"C2PA/JUMBF Content Credentials (JPEG APP11, {seg_len} bytes)")
            else:
                removed.append(f"JPEG APP11 metadata ({seg_len} bytes)")
        elif marker == 0xE1:  # APP1 -> EXIF / XMP / C2PA
            strip_this = True
            if b"c2pa" in payload.lower() or b"dcterms" in payload.lower():
                had_c2pa = True
                removed.append(f"C2PA/XMP manifest (JPEG APP1, {seg_len} bytes)")
            elif payload.startswith(b"Exif\x00\x00"):
                removed.append(f"EXIF metadata (JPEG APP1, {seg_len} bytes)")
            elif b"http://ns.adobe.com/xap" in payload:
                removed.append(f"XMP metadata (JPEG APP1, {seg_len} bytes)")
            else:
                removed.append(f"APP1 metadata (JPEG, {seg_len} bytes)")
        elif marker == 0xED:  # APP13 -> IPTC / Photoshop
            strip_this = True
            removed.append(f"IPTC/Photoshop metadata (JPEG APP13, {seg_len} bytes)")
        elif marker == 0xEC:  # APP12 -> Ducky/Picture info
            strip_this = True
            removed.append(f"APP12 metadata (JPEG, {seg_len} bytes)")
        elif marker == 0xFE:  # COM -> Comentario
            strip_this = True
            removed.append(f"Embedded comment (JPEG COM, {seg_len} bytes)")
        elif marker == 0xE2 and not payload.startswith(b"ICC_PROFILE\x00"):
            strip_this = True
            removed.append(f"APP2 non-ICC metadata (JPEG, {seg_len} bytes)")

        if not strip_this:
            out.extend(bytes([0xFF, marker]))
            out.extend(data[pos:seg_end])

        pos = seg_end

    cleaned = bytes(out)
    return MediaScrubResult(
        cleaned_bytes=cleaned,
        format_detected="JPEG",
        removed_items=removed,
        had_c2pa=had_c2pa,
        original_size=len(data),
        cleaned_size=len(cleaned),
    )


def _scrub_webp(data: bytes) -> MediaScrubResult:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return _scrub_via_pillow(data, "WEBP")

    chunks_out = bytearray()
    pos = 12
    n = len(data)
    removed: list[str] = []
    had_c2pa = False
    strip_fourccs = {b"EXIF", b"XMP ", b"C2PA", b"JUMB", b"c2pa", b"jumb"}

    while pos + 8 <= n:
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        padded_size = chunk_size + (chunk_size % 2)
        chunk_end = pos + 8 + padded_size
        if chunk_end > n:
            chunks_out.extend(data[pos:])
            break

        chunk_data = data[pos + 8 : pos + 8 + chunk_size]

        if fourcc in strip_fourccs:
            tag = fourcc.decode("ascii", errors="replace").strip()
            if fourcc.upper() in {b"C2PA", b"JUMB"} or b"c2pa" in chunk_data.lower():
                had_c2pa = True
                removed.append(f"C2PA/JUMBF manifest (WebP {tag}, {chunk_size} bytes)")
            else:
                removed.append(f"{tag} metadata (WebP, {chunk_size} bytes)")
        elif fourcc == b"VP8X" and chunk_size >= 10:
            # Limpiar flags de EXIF (bit 3 = 0x08) y XMP (bit 2 = 0x04) en cabecera VP8X
            mut = bytearray(chunk_data)
            mut[0] &= ~(0x08 | 0x04)
            chunks_out.extend(fourcc)
            chunks_out.extend(struct.pack("<I", chunk_size))
            chunks_out.extend(mut)
            if chunk_size % 2:
                chunks_out.append(0)
        else:
            chunks_out.extend(data[pos:chunk_end])

        pos = chunk_end

    total_riff_size = 4 + len(chunks_out)
    cleaned = b"RIFF" + struct.pack("<I", total_riff_size) + b"WEBP" + bytes(chunks_out)

    return MediaScrubResult(
        cleaned_bytes=cleaned,
        format_detected="WEBP",
        removed_items=removed,
        had_c2pa=had_c2pa,
        original_size=len(data),
        cleaned_size=len(cleaned),
    )


def _scrub_via_pillow(data: bytes, fallback_fmt: str) -> MediaScrubResult:
    removed: list[str] = []
    had_c2pa = b"c2pa" in data.lower() or b"jumb" in data.lower()
    with Image.open(io.BytesIO(data)) as img:
        fmt = img.format or fallback_fmt
        for key in list(img.info.keys()):
            if key not in {"icc_profile", "transparency"}:
                removed.append(f"Image metadata ({fmt}: {key})")
        clean_img = Image.new(img.mode, img.size)
        clean_img.putdata(list(img.getdata()))
        buf = io.BytesIO()
        save_fmt = fmt if fmt in {"PNG", "JPEG", "WEBP", "BMP", "GIF"} else "PNG"
        clean_img.save(buf, format=save_fmt)
        cleaned = buf.getvalue()

    return MediaScrubResult(
        cleaned_bytes=cleaned,
        format_detected=fmt,
        removed_items=removed,
        had_c2pa=had_c2pa,
        original_size=len(data),
        cleaned_size=len(cleaned),
    )


def scrub_image_bytes(data: bytes, filename: str = "") -> MediaScrubResult:
    """Detecta el formato binario real de la imagen y elimina C2PA/JUMBF, EXIF, XMP y prompts IA."""
    if data.startswith(PNG_SIGNATURE):
        return _scrub_png(data)
    if data.startswith(b"\xff\xd8"):
        return _scrub_jpeg(data)
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _scrub_webp(data)

    ext = filename.rsplit(".", 1)[-1].upper() if "." in filename else "PNG"
    return _scrub_via_pillow(data, ext)
