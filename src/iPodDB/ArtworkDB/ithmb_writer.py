"""Bounded encoders for the declared iTHMB raster layouts, with no file I/O."""

from io import BytesIO

import numpy as np
from PIL import Image

from iPodDB.ArtworkDB.ithmb import (
    DecodedImage,
    IthmbLayout,
    IthmbPaddingMode,
    IthmbPixelFormat,
)
from iPodDB.ArtworkDB.ithmb_reordering import reorder_recursive_rgb555


def encode_ithmb(pixels: DecodedImage, layout: IthmbLayout) -> bytes:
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
        ycbcr = np.frombuffer(canvas.convert("YCbCr").tobytes(), np.uint8).reshape(
            height, width, 3
        )
        y = np.rint(16 + ycbcr[:, :, 0].astype(np.int32) * 219 / 255).astype(np.uint8)
        cb = np.rint(128 + (ycbcr[:, :, 1].astype(np.int32) - 128) * 224 / 255)
        cr = np.rint(128 + (ycbcr[:, :, 2].astype(np.int32) - 128) * 224 / 255)
        cb, cr = cb.astype(np.int32), cr.astype(np.int32)
        if kind is IthmbPixelFormat.I420_LE:
            # The Host's existing planar contract amortizes chroma over the
            # image height and reserves a two-byte-per-pixel record. The native
            # factory's 12-bit descriptor alone does not establish plane offsets
            # or a different allocation policy; keep this authoring contract.
            if layout.row_bytes not in (0, width, width * 3 // 2):
                raise ValueError("I420 requires tightly packed planar rows")
            planes = [
                np.rint(
                    (
                        plane[0::2, 0::2]
                        + plane[0::2, 1::2]
                        + plane[1::2, 0::2]
                        + plane[1::2, 1::2]
                    )
                    / 4
                ).astype(np.uint8)
                for plane in (cb, cr)
            ]
            payload = y.tobytes() + planes[0].tobytes() + planes[1].tobytes()
            return payload + bytes(width * height * 2 - len(payload))
        stride = layout.row_bytes or width * 2
        if stride < width * 2:
            raise ValueError("UYVY row stride is too short")
        packed = np.empty((height, width // 2, 4), np.uint8)
        packed[:, :, 0] = np.rint((cb[:, 0::2] + cb[:, 1::2]) / 2)
        packed[:, :, 1] = y[:, 0::2]
        packed[:, :, 2] = np.rint((cr[:, 0::2] + cr[:, 1::2]) / 2)
        packed[:, :, 3] = y[:, 1::2]
        rows = np.arange(height)
        if kind is IthmbPixelFormat.UYVY_FIELDS:
            rows = rows // 2 + (rows % 2) * ((height + 1) // 2)
        uyvy = np.zeros((height, stride), np.uint8)
        uyvy[rows, : width * 2] = packed.reshape(height, width * 2)
        return uyvy.tobytes()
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
    rgb = np.frombuffer(canvas.tobytes(), np.uint8).reshape(height, width, 3)
    red, green, blue = (rgb[:, :, i].astype(np.uint16) for i in range(3))
    if kind in (
        IthmbPixelFormat.RGB565_LE,
        IthmbPixelFormat.RGB565_BE,
        IthmbPixelFormat.RGB565_BE_90,
    ):
        value = ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
    else:
        value = ((red >> 3) << 10) | ((green >> 3) << 5) | (blue >> 3)
    big = kind in (
        IthmbPixelFormat.RGB565_BE,
        IthmbPixelFormat.RGB565_BE_90,
        IthmbPixelFormat.RGB555_BE,
    )
    packed_rgb = np.zeros((height, stride), np.uint8)
    packed_rgb[:, : width * 2] = value.astype(">u2" if big else "<u2").view(np.uint8)
    output = packed_rgb.tobytes()
    if kind is IthmbPixelFormat.REC_RGB555_LE:
        return reorder_recursive_rgb555(output, width, height, stride, encode=True)
    return output
