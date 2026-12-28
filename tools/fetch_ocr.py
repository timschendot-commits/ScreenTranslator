"""Restore the original OCR assets. Run manually, never from the app."""
import hashlib
from pathlib import Path
from urllib.request import urlopen


DEST = Path(__file__).resolve().parents[1] / "assets" / "ocr"
BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/"
FILES = {
    BASE + "det/PP-OCRv6_det_tiny.onnx":
        "f42c0fbd294d95eac1a550e131b277dac97462c8025fa4b6c3cec1b7894bd3d5",
    BASE + "rec/PP-OCRv6_rec_tiny.onnx":
        "e16e242de5937ad92609223f19bc2aff3727ee40b095f996907c24749bad251b",
    "https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/LICENSE":
        "3840c5c0c61c294264d2dd77b8777be6ddd90121ef4e0e64abcd22edea581d6e",
}


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    for url, digest in FILES.items():
        path = DEST / url.rsplit("/", 1)[1]
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            with urlopen(url, timeout=60) as response:
                data = response.read(12 * 1024 * 1024)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch for {path.name}")
            temp = path.with_suffix(".part")
            temp.write_bytes(data)
            temp.replace(path)
        print(f"OK {path.name} {digest}")


if __name__ == "__main__":
    main()
