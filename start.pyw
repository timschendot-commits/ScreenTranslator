"""Start the panel. The portable build includes the models and fonts."""
import os
import sys


def report(kind,exc,trace):
    message="无法启动，请完整解压后重试。\nExtract the whole archive before opening the app.\n"+kind.__name__+" · "+str(exc)[:220]
    if sys.platform=="win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,message,"Screen Translator",0x10)
    elif sys.stderr:
        print(message,file=sys.stderr)


if __name__=="__main__":
    if sys.argv[1:] in (["--self-test"],["--check-window"]):
        gui=sys.argv[1]=="--check-window"
        if not gui:
            os.environ["QT_QPA_PLATFORM"]="offscreen"
        os.environ["OPENBLAS_NUM_THREADS"]="1"
        os.environ["KMP_BLOCKTIME"]="1"
        try:
            from app.verify import verify,verify_window
            (verify_window if gui else verify)()
        except Exception:
            import traceback
            try:
                os.write(2,traceback.format_exc().encode("utf-8"))
            except OSError:
                pass
            raise SystemExit(1)
        raise SystemExit(0)
    sys.excepthook=report
    from app.main import main
    raise SystemExit(main())
