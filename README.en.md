# Screen Translator

Read English in Chinese, or Chinese in English, without leaving your game or browser. The downloads include the OCR and translation models. No account, API key or Python installation is needed.

[Download for Windows, macOS or Linux](https://github.com/timschendot-commits/ScreenTranslator/releases/latest) · [中文](README.md)

<img src="docs/panel-en.png" alt="Screen Translator with Hover selected" width="420">

1. Click the yellow arrows to swap languages. The button at the top changes the panel language.
2. Choose **Window** to follow the active window, **Screen** to translate everything visible, or **Hover** to read just the text near the pointer.
3. Click **Start translation**. The panel minimizes. Press **Ctrl + Alt + F8** to pause or resume, or **Ctrl + Alt + D** to bring back the panel.

Click either shortcut to change it. Press Esc to cancel or Backspace to restore its default. On a Mac, use Option for Alt.

Use Game for menus and dialogue. Reading follows text as you scroll. A yellow pointer connects a side note to its source. A faded teal translation ending in an ellipsis means part of the line may be hidden.

| Platform | What to open after extraction |
| --- | --- |
| Windows 10 version 2004 or later, x64 | ScreenTranslator.exe |
| macOS 14 or later | ScreenTranslator.app. Choose arm64 for Apple silicon or x64 for Intel. Allow Screen Recording, then reopen the app. This build is not notarized. |
| Linux x64 | Run ./ScreenTranslator on a composited X11 desktop. Wayland is not supported. |

Use windowed or borderless mode for games. Exclusive fullscreen and protected content may not be visible to the app. Frames are processed in memory and never uploaded. Small, stylized or obscured text can be misread.

The panel measures time from capture to the first translation and to completion of the current frame. Hover waits about 0.14 seconds for the pointer to settle before capturing.

[Build from source](docs/build.md) · [Third-party notices](第三方组件.md)
