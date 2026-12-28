"""Build and verify a native macOS or Linux portable folder with Python 3.12."""
from __future__ import annotations

from importlib.metadata import distributions
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import sysconfig

ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/".build"/"native"
DIST=ROOT/"dist"
NAME="ScreenTranslator"
MAC=sys.platform=="darwin"


def run(*args,**kwargs):
    subprocess.run(list(map(str,args)),check=True,**kwargs)


def compile_mac():
    flags=["-O2","-fobjc-arc","-mmacosx-version-min=14.0"]
    for name in ("AppKit","ScreenCaptureKit","CoreMedia","CoreVideo","Carbon","CoreGraphics"):
        flags.extend(["-framework",name])
    run("clang",*flags,"-dynamiclib","-install_name","@rpath/libScreen.dylib",
        "native/Screen.m","-o","app/libScreen.dylib")
    run("clang",*flags,"native/check_mac.m","-o",BUILD/"check_mac")
    run(BUILD/"check_mac")


def notices():
    dest=BUILD/"licenses"
    shutil.copytree(ROOT/"licenses",dest,dirs_exist_ok=True)
    for package in distributions():
        name=package.metadata["Name"]
        for f in package.files or ():
            if not any(x in f.name.lower() for x in ("license","licence","notice","copying","copyright")):
                continue
            if f.suffix.lower() not in ("",".txt",".md",".rst",".html") or ".." in f.parts:
                continue
            src=Path(package.locate_file(f))
            if src.is_file():
                target=dest/name/str(f)
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(src,target)
    python_license=Path(sysconfig.get_path("stdlib"))/"LICENSE.txt"
    if python_license.exists():
        shutil.copyfile(python_license,dest/"Python.txt")
    return dest


def icon():
    from PIL import Image
    folder=BUILD/"App.iconset"
    folder.mkdir(exist_ok=True)
    logo=Image.open(ROOT/"assets/app.ico").convert("RGBA")
    for i in (16,32,128,256,512):
        for scale in (1,2):
            n=i*scale
            path=folder/(f"icon_{i}x{i}"+("@2x" if scale==2 else "")+".png")
            logo.resize((n,n),Image.Resampling.NEAREST).save(path)
    result=BUILD/"App.icns"
    run("iconutil","-c","icns",folder,"-o",result)
    return result


def main():
    if sys.platform not in ("darwin","linux"):
        raise SystemExit("Run on the target OS")
    os.chdir(ROOT)
    BUILD.mkdir(parents=True,exist_ok=True)
    DIST.mkdir(exist_ok=True)
    if MAC:
        compile_mac()
    if "--bridge-only" in sys.argv:
        return
    run(sys.executable,"start.pyw","--self-test",timeout=60)
    opts=["--name",NAME,"--onedir","--noconfirm","--clean","--noupx","--windowed",
          "--workpath",BUILD/"work","--specpath",BUILD,"--distpath",DIST,"--paths",ROOT,
          "--add-data",str(ROOT/"assets")+":assets","--add-data",str(ROOT/"app/terms.json")+":app",
          "--add-data",str(notices())+":licenses","--add-data",str(ROOT/"第三方组件.md")+":.",
          "--add-data",str(ROOT/"使用说明.txt")+":.",
          "--collect-binaries","ctranslate2","--collect-binaries","onnxruntime",
          "--exclude-module","tkinter","--exclude-module","matplotlib","--exclude-module","scipy",
          "--exclude-module","torch","--exclude-module","IPython","--exclude-module","sympy",
          "--exclude-module","PySide6.QtQml","--exclude-module","PySide6.QtOpenGLWidgets",
          "--exclude-module","PySide6.QtQuick"]
    if MAC:
        opts.extend(["--add-binary",str(ROOT/"app/libScreen.dylib")+":app",
                     "--icon",icon(),"--osx-bundle-identifier","com.timschendot.ScreenTranslator"])
    else:
        opts.extend(["--collect-submodules","Xlib"])
    run(sys.executable,"-m","PyInstaller",*opts,ROOT/"start.pyw")
    arch="arm64" if platform.machine() in ("arm64","aarch64") else "x64"
    if MAC:
        folder=DIST/(NAME+".app")
        info=folder/"Contents/Info.plist"
        meta=plistlib.loads(info.read_bytes())
        meta.update(CFBundleShortVersionString="1.0.0",CFBundleVersion="1",
                    LSMinimumSystemVersion="14.0",NSHighResolutionCapable=True,
                    CFBundleDisplayName="Screen Translator",
                    NSScreenCaptureUsageDescription="Read visible text for offline translation.")
        info.write_bytes(plistlib.dumps(meta))
        run("codesign","--force","--deep","--sign","-",folder)
        run("codesign","--verify","--strict","--deep",folder)
        run(folder/"Contents/MacOS"/NAME,"--self-test",cwd=BUILD,timeout=90)
        if os.getenv("GITHUB_ACTIONS")=="true":
            run(folder/"Contents/MacOS"/NAME,"--check-window",cwd=BUILD,timeout=45)
            print("Native Cocoa panel and global shortcuts OK")
        out=DIST/f"{NAME}-macOS-{arch}.zip"
        run("ditto","-c","-k","--keepParent",folder,out)
    else:
        folder=DIST/NAME
        shutil.copyfile(ROOT/"使用说明.txt",folder/"README.txt")
        run(folder/NAME,"--self-test",cwd=BUILD,timeout=90)
        if os.getenv("GITHUB_ACTIONS")=="true":
            run("xvfb-run","-a",folder/NAME,"--check-window",cwd=BUILD,timeout=45)
            print("Native xcb panel and global shortcuts OK")
        out=DIST/f"{NAME}-Linux-{arch}.tar.gz"
        run("tar","-C",DIST,"-czf",out,NAME)
    with out.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    print(f"Verified {out.name}  {digest}",flush=True)


if __name__=="__main__":
    main()
