"""Download the original Simplified Chinese Fusion Pixel font and its notices."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

VERSION = "2026.11.10"
REPO = "https://github.com/TakWolf/fusion-pixel-font"
URL = f"{REPO}/releases/download/{VERSION}/fusion-pixel-font-12px-proportional-ttf-v{VERSION}.zip"
DIGEST = "aa6b4da3f80d95af45f41d74b37db0fa3a832d7f428adeb7234b4758d50bbae9"
DEST = Path(__file__).resolve().parents[1] / "assets" / "fonts"
FILES = ("fusion-pixel-12px-proportional-zh_hans.ttf", "OFL.txt",
         "LICENSES/ark-pixel/OFL.txt", "LICENSES/cubic-11/OFL.txt",
         "LICENSES/galmuri/LICENSE.txt")


def main():
    with urlopen(URL, timeout=60) as response:
        package = response.read()
    if sha256(package).hexdigest() != DIGEST:
        raise ValueError("Fusion Pixel release ZIP failed SHA-256 verification")
    with ZipFile(BytesIO(package)) as archive:
        for name in FILES:
            destination = DEST / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(name))
            print(name)


if __name__ == "__main__":
    main()
