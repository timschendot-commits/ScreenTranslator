"""Install both pinned Argos packages. Stanza is not used at runtime."""

import hashlib
from http.client import HTTPException
from pathlib import Path
import shutil
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ORIGINS = (
    "https://argos-net.com/v1/",
    "https://huggingface.co/TiberiuCristianLeon/Argostranslate/resolve/"
    "5943ac1866209da4a4d265445285a934b31d392b/",
)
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


def download(archive: Path, digest: str) -> None:
    """Verify either copy against the original Argos hash before unpacking."""
    temp = archive.with_suffix(".part")
    try:
        for attempt in range(2):
            for base in ORIGINS:
                try:
                    with urllib.request.urlopen(base + archive.name, timeout=90) as src, temp.open("wb") as dst:
                        while chunk := src.read(1024 * 1024):
                            if dst.tell() + len(chunk) > 80 * 1024 * 1024:
                                raise OSError("Unexpected file size")
                            dst.write(chunk)
                    if verify(temp, digest):
                        temp.replace(archive)
                        return
                    print(f"Unexpected SHA-256 from {base}")
                except (OSError, HTTPException) as exc:
                    print(f"Cannot download from {base} ({type(exc).__name__})")
            if not attempt:
                time.sleep(2)
        raise OSError(f"No verified copy of {archive.name} available")
    finally:
        temp.unlink(missing_ok=True)


def install(package_name: str, directory: str, digest: str) -> None:
    archive = ROOT / ".build" / "translation" / f"{package_name}.argosmodel"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not verify(archive, digest):
        download(archive, digest)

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
