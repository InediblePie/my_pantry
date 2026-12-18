"""4×6 inch PNG labels at 203 dpi; no external services."""
from io import BytesIO
from barcode import Code128
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont


def font(size):
    """Load a scalable label font, falling back to Pillow's embedded font for local previews."""
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size=size)
    except OSError:
        # Pillow's embedded scalable font keeps local previews portable.
        return ImageFont.load_default(size=size)


def label_png(item):
    """Return one 812×1218 PNG label with a Code 128 barcode and 203-dpi metadata.

    Draw in pixel coordinates on white regardless of UI theme. Preserve barcode
    module widths so print scaling, rather than image resampling, determines output.
    """
    dpi = 203
    image = Image.new("RGB", (4 * dpi, 6 * dpi), "white")
    draw = ImageDraw.Draw(image)
    draw.text((60, 65), "MY PANTRY", font=font(24), fill="black")
    # Wrap by measured width, including unusually long unbroken names.
    title_font = font(42)
    lines, current = [], ""
    for character in item.item_type.name:
        if draw.textlength(current + character, font=title_font) > image.width - 120:
            lines.append(current.rstrip())
            current = ""
        current += character
    if current:
        lines.append(current.strip())
    draw.multiline_text((60, 150), "\n".join(lines), font=title_font, fill="black", spacing=12)
    expiration = item.expiration_date.isoformat() if item.expiration_date else "Unknown"
    draw.text((60, 590), f"Expiration: {expiration}", font=font(28), fill="black")
    code = Code128(item.serial, writer=ImageWriter()).render({
        "dpi": dpi, "module_width": 0.254, "module_height": 22, "quiet_zone": 6.5, "write_text": False
    }).convert("RGB")
    # Preserve original barcode module widths rather than resampling.
    if code.width > image.width - 60:
        raise ValueError("Barcode exceeds label width.")
    image.paste(code, ((image.width - code.width) // 2, 720))
    draw.text((image.width // 2, 960), item.serial, font=font(28), fill="black", anchor="mt")
    draw.text((60, 1100), "Scan to check out", font=font(24), fill="black")
    output = BytesIO()
    image.save(output, format="PNG", dpi=(dpi, dpi))
    return output.getvalue()
