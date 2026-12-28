"""Assemble the local Windows x64 portable package, retaining native library licenses."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import sys

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
NAME = "ScreenTranslator"
EXE = "屏幕实时翻译器.exe"
QT_FILES = {
    "__init__.py", "_config.py", "_git_pyside_version.py",
    "pyside6.abi3.dll", "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd",
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll",
    "plugins/platforms/qwindows.dll", "plugins/platforms/qoffscreen.dll",
    "plugins/styles/qmodernwindowsstyle.dll", "plugins/styles/qwindowsvistastyle.dll",
    "plugins/imageformats/qico.dll",
}

def keep(path):
    if "__pycache__" in path.parts or path.suffix in {".pyc",".pyi",".pdb",".lib",".h"}:
        return False
    if path.parts[0] != "runtime":
        return True
    if "site-packages" not in path.parts:
        return not (set(path.parts) & {"__phello__","test","tests","idlelib","tkinter","turtledemo","ensurepip"})
    name = path.relative_to("runtime/Lib/site-packages")
    package = name.parts[0]
    if package == "dxcam-0.0.5.dist-info":
        return False
    if package.endswith(".dist-info"):
        return path.name in {"METADATA","WHEEL"} or "license" in str(name).lower() or "notice" in str(name).lower()
    if package == "PySide6":
        return name.relative_to(package).as_posix() in QT_FILES
    if set(name.parts) & {"tests", "test", "benchmarks", "examples", "bin"}:
        return False
    if package == "cv2":
        return not (path.name.startswith("opencv_videoio_ffmpeg") or "data" in path.parts)
    if package == "onnxruntime":
        return len(name.parts) == 2 or name.parts[1] == "capi"
    return package in {"numpy","numpy.libs","cv2","onnxruntime","shiboken6","comtypes","mss",
                       "dxcam","ctranslate2","sentencepiece","yaml","_yaml","psutil",
                       "packaging","google","flatbuffers"}

def all_files():
    for filename in [EXE,"start.pyw","使用说明.txt","第三方组件.md"]:
        yield Path(filename)
    for group in ("app","assets","runtime","licenses"):
        for item in sorted((ROOT/group).rglob("*")):
            if item.is_file() and keep(item.relative_to(ROOT)):
                yield item.relative_to(ROOT)

def main():
    DIST.mkdir(exist_ok=True)
    bundle = DIST / f"{NAME}-Windows-x64.zip"
    stage = bundle.with_suffix(".part")
    total = 0
    with ZipFile(stage,"w",compression=ZIP_DEFLATED,compresslevel=5) as out:
        for rel in all_files():
            out.write(ROOT / rel, NAME+"/"+("ScreenTranslator.exe" if rel.name==EXE else rel.as_posix()))
            total += (ROOT/rel).stat().st_size
    with stage.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if "--check" in sys.argv:
        from tempfile import mkdtemp
        from subprocess import run
        (ROOT/".build").mkdir(exist_ok=True)
        target = Path(mkdtemp(prefix="run-",dir=ROOT/".build"))
        with ZipFile(stage) as pack:
            pack.extractall(target)
        demo = target/NAME
        print(demo)
        run([str(demo/"runtime/python.exe"),"-B","-X","utf8",str(demo/"start.pyw"),"--self-test"],cwd=demo,check=True)
        run([str(demo/"runtime/python.exe"),"-B","-X","utf8",str(ROOT/"tools/check_release.py"),str(demo)],
            cwd=demo,check=True)
    # A failed extraction or smoke test leaves the last working pair intact.
    checksum=bundle.with_suffix(".sha256.part")
    checksum.write_text(f"{digest}  {bundle.name}\n",encoding="utf-8")
    stage.replace(bundle)
    checksum.replace(bundle.with_suffix(".sha256"))
    print(f"Portable {bundle.stat().st_size/1048576:.1f} MiB, extracted {total/1048576:.1f} MiB")
    print(digest)

if __name__=="__main__":
    main()
