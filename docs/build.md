# Build from source

Use 64-bit Python 3.12 from the project root. A virtual environment is recommended. The OCR weights and font are included. The two translation packages are downloaded once from Argos or a [mirror](https://huggingface.co/TiberiuCristianLeon/Argostranslate/tree/5943ac1866209da4a4d265445285a934b31d392b). Both sources must match the same pinned SHA-256 hashes.

```sh
python -m pip install -r requirements.txt
python tools/fetch_ocr.py
python tools/fetch_translation.py
```

On macOS 14 or newer, install the Xcode command-line tools and build the ScreenCaptureKit bridge before starting the app.

```sh
python tools/native_build.py --bridge-only
```

On Linux, use X11 with a running compositing manager and Qt's xcb dependencies. On Ubuntu 22.04 or 24.04 these include libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-image0, libxcb-render-util0, libxkbcommon-x11-0, libgl1 and libegl1. Install a Chinese font such as fonts-noto-cjk for the Sans option.

```sh
python start.pyw --self-test
python start.pyw
```

The self-test uses generated images and exits without capturing your desktop. For the portable test subset, set QT_QPA_PLATFORM to offscreen, then run the following command.

```sh
python -m unittest tests.test_bilingual tests.test_focus_mode tests.test_options tests.test_session tests.test_stability tests.test_translation
```

## Windows portable build

Use a clean checkout, a standard 64-bit CPython 3.12 installation and .NET Framework's C# compiler. In PowerShell, replace the Python path with your local installation.

```powershell
.\tools\bootstrap.ps1 -Python C:\Python312\python.exe
.\runtime\python.exe -B -X utf8 tools\package.py --check
```

The script extracts the finished archive and runs its own interpreter for verification. The full Windows test suite also uses Segoe UI.

## macOS and Linux packages

Build on the target OS. The script creates a directory bundle, runs its binary against a generated screen, then archives the result in dist. The macOS app uses an ad hoc signature and is not notarized.

```sh
python -m pip install pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.11
python tools/native_build.py
```

The manual **Build desktop packages** job opens the packaged panel on each target and checks its shortcut registration. It also runs a Linux display test inside Xvfb and checks the native pixel buffer path on macOS. It does not publish releases.
