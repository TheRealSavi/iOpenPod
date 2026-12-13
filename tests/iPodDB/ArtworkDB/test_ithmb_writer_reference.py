"""Byte-for-byte oracle: the vectorized iTHMB packer must match the original loops.

``reference_encode_ithmb`` is the pre-NumPy implementation (ADR-0301), kept verbatim
as the specification of the output bytes.
"""

import random
from io import BytesIO
from typing import Literal

import pytest
from PIL import Image

from iPodDB.ArtworkDB.ithmb import (
    DecodedImage,
    IthmbLayout,
    IthmbPaddingMode,
    IthmbPixelFormat,
)
from iPodDB.ArtworkDB.ithmb_reordering import reorder_recursive_rgb555
from iPodDB.ArtworkDB.ithmb_writer import encode_ithmb


def reference_encode_ithmb(pixels: DecodedImage, layout: IthmbLayout) -> bytes:
    """Fit without cropping, center on black, then encode the complete raster."""
    if (
        pixels.width > 8192
        or pixels.height > 8192
        or pixels.width * pixels.height > 32 * 1024 * 1024
    ):
        raise ValueError("Artwork source exceeds the supported pixel bounds")
    symmetric = layout.padding_mode is IthmbPaddingMode.SYMMETRIC
    if not symmetric and (layout.horizontal_padding or layout.vertical_padding):
        raise ValueError("Nonzero iTHMB padding requires symmetric padding mode")
    stored_width = layout.width + (layout.horizontal_padding if symmetric else 0)
    stored_height = layout.height + (layout.vertical_padding if symmetric else 0)
    visible_width = (
        layout.width - layout.horizontal_padding if symmetric else layout.width
    )
    visible_height = (
        layout.height - layout.vertical_padding if symmetric else layout.height
    )
    if visible_width <= 0 or visible_height <= 0:
        raise ValueError("Symmetrically padded iTHMB layout has no visible raster")
    if (
        stored_width > 8192
        or stored_height > 8192
        or stored_width * stored_height > 32 * 1024 * 1024
    ):
        raise ValueError("The padded artwork raster exceeds the supported pixel bounds")
    if layout.row_bytes * max(stored_width, stored_height) > 128 * 1024 * 1024:
        raise ValueError("The padded artwork raster exceeds the supported byte limit")
    image = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.pixels)
    scale = min(visible_width / pixels.width, visible_height / pixels.height)
    size = (max(1, round(pixels.width * scale)), max(1, round(pixels.height * scale)))
    # Pillow's optional NumPy size annotation is unresolved without NumPy.
    image = image.resize(size, Image.Resampling.LANCZOS)  # pyright: ignore[reportUnknownMemberType]
    canvas = Image.new("RGB", (stored_width, stored_height))
    left = layout.horizontal_padding if symmetric else 0
    top = layout.vertical_padding if symmetric else 0
    canvas.paste(
        image,
        (
            left + (visible_width - size[0]) // 2,
            top + (visible_height - size[1]) // 2,
        ),
    )
    kind = layout.pixel_format
    if kind is IthmbPixelFormat.JPEG:
        stream = BytesIO()
        canvas.save(
            stream, format="JPEG", quality=92, optimize=False, progressive=False
        )
        return stream.getvalue()
    if kind is IthmbPixelFormat.RGB565_BE_90:
        canvas = canvas.transpose(Image.Transpose.ROTATE_270)
    width, height = canvas.size
    if kind in (
        IthmbPixelFormat.UYVY,
        IthmbPixelFormat.UYVY_FIELDS,
        IthmbPixelFormat.I420_LE,
    ):
        if width % 2 or (
            kind in (IthmbPixelFormat.UYVY_FIELDS, IthmbPixelFormat.I420_LE)
            and height % 2
        ):
            raise ValueError("Subsampled YUV requires even raster dimensions")
        ycbcr = canvas.convert("YCbCr").tobytes()
        y = bytes(round(16 + v * 219 / 255) for v in ycbcr[0::3])
        cb = bytes(round(128 + (v - 128) * 224 / 255) for v in ycbcr[1::3])
        cr = bytes(round(128 + (v - 128) * 224 / 255) for v in ycbcr[2::3])
        if kind is IthmbPixelFormat.I420_LE:
            # The Host's existing planar contract amortizes chroma over the
            # image height and reserves a two-byte-per-pixel record. The native
            # factory's 12-bit descriptor alone does not establish plane offsets
            # or a different allocation policy; keep this authoring contract.
            if layout.row_bytes not in (0, width, width * 3 // 2):
                raise ValueError("I420 requires tightly packed planar rows")
            planes = [
                bytes(
                    round(
                        sum(
                            plane[(r + dy) * width + c + dx]
                            for dy in (0, 1)
                            for dx in (0, 1)
                        )
                        / 4
                    )
                    for r in range(0, height, 2)
                    for c in range(0, width, 2)
                )
                for plane in (cb, cr)
            ]
            payload = y + planes[0] + planes[1]
            return payload + bytes(width * height * 2 - len(payload))
        stride = layout.row_bytes or width * 2
        if stride < width * 2:
            raise ValueError("UYVY row stride is too short")
        output = bytearray(stride * height)
        separated_fields = kind is IthmbPixelFormat.UYVY_FIELDS
        even_field_rows = (height + 1) // 2
        for r in range(height):
            stored_row = r
            if separated_fields:
                stored_row = r // 2
                if r % 2:
                    stored_row += even_field_rows
            for c in range(0, width, 2):
                i, offset = r * width + c, stored_row * stride + c * 2
                output[offset : offset + 4] = bytes(
                    (
                        round((cb[i] + cb[i + 1]) / 2),
                        y[i],
                        round((cr[i] + cr[i + 1]) / 2),
                        y[i + 1],
                    )
                )
        return bytes(output)
    if kind not in (
        IthmbPixelFormat.RGB565_LE,
        IthmbPixelFormat.RGB565_BE,
        IthmbPixelFormat.RGB565_BE_90,
        IthmbPixelFormat.RGB555_LE,
        IthmbPixelFormat.RGB555_BE,
        IthmbPixelFormat.REC_RGB555_LE,
    ):
        raise ValueError(f"Unsupported iTHMB encoding: {kind}")
    stride = layout.row_bytes or width * 2
    if stride < width * 2 or stride % 2:
        raise ValueError("Packed RGB row stride must contain complete 16-bit pixels")
    rgb = canvas.tobytes()
    output = bytearray(stride * height)
    bits565 = kind in (
        IthmbPixelFormat.RGB565_LE,
        IthmbPixelFormat.RGB565_BE,
        IthmbPixelFormat.RGB565_BE_90,
    )
    endian: Literal["big", "little"] = (
        "big"
        if kind
        in (
            IthmbPixelFormat.RGB565_BE,
            IthmbPixelFormat.RGB565_BE_90,
            IthmbPixelFormat.RGB555_BE,
        )
        else "little"
    )
    for row in range(height):
        for column in range(width):
            i = (row * width + column) * 3
            red, green, blue = rgb[i : i + 3]
            value = (
                ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
                if bits565
                else ((red >> 3) << 10) | ((green >> 3) << 5) | (blue >> 3)
            )
            offset = row * stride + column * 2
            output[offset : offset + 2] = value.to_bytes(2, endian)
    if kind is IthmbPixelFormat.REC_RGB555_LE:
        return reorder_recursive_rgb555(
            bytes(output), width, height, stride, encode=True
        )
    return bytes(output)


def _image(seed: int, width: int, height: int) -> DecodedImage:
    rng = random.Random(seed)
    return DecodedImage(width, height, rng.randbytes(width * height * 3))


PACKED_FORMATS = (
    IthmbPixelFormat.RGB565_LE,
    IthmbPixelFormat.RGB565_BE,
    IthmbPixelFormat.RGB565_BE_90,
    IthmbPixelFormat.RGB555_LE,
    IthmbPixelFormat.RGB555_BE,
    IthmbPixelFormat.REC_RGB555_LE,
)
# (layout width, height, stride padding bytes, source width, source height)
GEOMETRIES = ((16, 16, 0, 40, 30), (13, 9, 6, 7, 21), (31, 17, 2, 31, 17))


@pytest.mark.parametrize("kind", PACKED_FORMATS)
@pytest.mark.parametrize("geometry", GEOMETRIES)
def test_packed_rgb_matches_reference(
    kind: IthmbPixelFormat, geometry: tuple[int, int, int, int, int]
) -> None:
    width, height, extra, source_width, source_height = geometry
    if kind is IthmbPixelFormat.REC_RGB555_LE:
        width = height = 16  # the recursive reorder needs a square power of two
        extra = 0  # and tightly packed rows
    layout = IthmbLayout(width, height, width * 2 + extra, kind)
    image = _image(width * 7 + height, source_width, source_height)
    assert encode_ithmb(image, layout) == reference_encode_ithmb(image, layout)


@pytest.mark.parametrize(
    "kind",
    (IthmbPixelFormat.UYVY, IthmbPixelFormat.UYVY_FIELDS, IthmbPixelFormat.I420_LE),
)
@pytest.mark.parametrize("geometry", ((16, 16, 0, 40, 30), (14, 10, 8, 9, 23)))
def test_yuv_matches_reference(
    kind: IthmbPixelFormat, geometry: tuple[int, int, int, int, int]
) -> None:
    width, height, extra, source_width, source_height = geometry
    stride = 0 if kind is IthmbPixelFormat.I420_LE else width * 2 + extra
    layout = IthmbLayout(width, height, stride, kind)
    image = _image(width + 3 * height, source_width, source_height)
    assert encode_ithmb(image, layout) == reference_encode_ithmb(image, layout)


def test_symmetric_padding_matches_reference() -> None:
    layout = IthmbLayout(
        24,
        14,
        56,
        IthmbPixelFormat.RGB565_LE,
        horizontal_padding=4,
        vertical_padding=2,
        padding_mode=IthmbPaddingMode.SYMMETRIC,
    )
    image = _image(5, 33, 19)
    assert encode_ithmb(image, layout) == reference_encode_ithmb(image, layout)


def test_uyvy_odd_height_matches_reference() -> None:
    layout = IthmbLayout(14, 9, 30, IthmbPixelFormat.UYVY)
    image = _image(11, 9, 23)
    assert encode_ithmb(image, layout) == reference_encode_ithmb(image, layout)
