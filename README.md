# 屏幕实时翻译器

在游戏或网页上直接看译文。英文和中文可以互译，识别、翻译都在本机完成。下载包里有模型，解压后不用再装 Python，也不用填 API 密钥。

[下载 Windows、macOS 和 Linux 版](https://github.com/timschendot-commits/ScreenTranslator/releases/latest) · [English](README.en.md)

<img src="docs/看板.png" alt="翻译方向、范围、性能模式和字体都在看板上设置" width="420">

## 怎么用

1. 打开翻译器。点黄色双箭头切换英译中或中译英。右上角的 EN 只切换界面语言。
2. 选「当前窗口」「全部屏幕」或「鼠标聚焦」。只想看一句时选鼠标聚焦，把指针停在文字上。
3. 点「开始翻译」，看板会最小化。按 **Ctrl + Alt + F8** 暂停或继续，按 **Ctrl + Alt + D** 打开看板。

点击看板底部的按键可以改快捷键。按 Esc 取消，退格键恢复默认。macOS 上 Alt 对应 Option。

玩游戏用「轻量」，滚动看长文用「阅读」。原文下方放不下时，黄色指示会指回原句。浅青色省略号表示文字可能被挡住了。

![在测试游戏画面上翻译菜单和对话](docs/游戏翻译预览.png)

## 选哪个包

| 系统 | 解压后打开 |
| --- | --- |
| Windows 10 2004 或更新版本，x64 | ScreenTranslator.exe |
| macOS 14 或更新版本 | Apple 芯片选 arm64，Intel 选 x64。打开 ScreenTranslator.app，允许屏幕录制后重启应用。此版本未经 Apple 公证 |
| Linux x64 | 在启用了桌面合成的 X11 会话下运行 ./ScreenTranslator。暂不支持 Wayland |

游戏建议用窗口或无边框模式。独占全屏和受保护画面可能抓不到。截图不会写入文件或上传。文字太小、字体花哨或句子被挡住时，识别和翻译都可能出错。

看板里的「首条」从截取画面算到第一条译文出现，「全部」算到这次识别的内容处理完。鼠标聚焦会先等指针停稳约 0.14 秒，再开始截图。

[从源码运行](docs/build.md) · [第三方组件](第三方组件.md)
