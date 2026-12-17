"""Generate a printable QR from the real GitHub Pages deployment URL."""

import argparse
from pathlib import Path
from urllib.parse import urlparse

import qrcode
import qrcode.image.svg


def generate(url, output):
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "ardhra7ms.github.io"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Use the HTTPS GitHub Pages URL for ardhra7ms, without a query or fragment.")
    canonical_url = url.rstrip("/") + "/"
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    code.add_data(canonical_url)
    code.make(fit=True)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    code.make_image(image_factory=qrcode.image.svg.SvgPathImage).save(output)
    return canonical_url


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--output", default="assets/site-qr.svg")
    arguments = parser.parse_args()
    print(f"QR code links to {generate(arguments.url, arguments.output)}")
