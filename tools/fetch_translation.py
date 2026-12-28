"""Install both pinned Argos packages. Stanza is not used at runtime."""

import hashlib
from pathlib import Path
import shutil
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (
    ("translate-en_zh-1_9", "translation", "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"),
    ("translate-zh_en-1_9", "translation-en", "62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d"),
)
FILES = ("README.md", "metadata.json", "sentencepiece.model",
         "model/config.json", "model/shared_vocabulary.json", "model/model.bin")


def verify(path: Path, digest: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def install(package_name: str, directory: str, digest: str) -> None:
    archive = ROOT / ".build" / "translation" / f"{package_name}.argosmodel"
    url = f"https://argos-net.com/v1/{archive.name}"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not verify(archive, digest):
        temp = archive.with_suffix(".part")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=90) as response, temp.open("wb") as target:
                    shutil.copyfileobj(response, target)
                if verify(temp,digest):
                    break
            except OSError:
                if attempt==2:
                    raise
            time.sleep(2**attempt)
        if not verify(temp, digest):
            raise ValueError(f"Unexpected SHA-256 digest for {url}")
        temp.replace(archive)

    with zipfile.ZipFile(archive) as package:
        for name in FILES:
            path = ROOT / "assets" / directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with package.open(f"{package_name}/{name}") as source, path.open("wb") as target:
                shutil.copyfileobj(source, target)
    notice=ROOT/"licenses"/"OPUS-MT.txt"
    if notice.exists():
        shutil.copyfile(notice,ROOT/"assets"/directory/"NOTICE.txt")
    print(f"{package_name} installed, archive SHA256 {digest}")


if __name__ == "__main__":
    for package in PACKAGES:
        install(*package)
