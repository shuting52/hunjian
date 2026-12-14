import os, sys, threading, time, socket, traceback
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as core

PORT = 8765

def serve():
    core.QuietServer(("127.0.0.1", PORT), core.H).serve_forever()

def wait_port():
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.1)
    return False

def msgbox(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "AI可视化批量剪辑", 0x10)
    except Exception:
        pass

def main():
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    if not wait_port():
        msgbox("软件启动失败：本地服务没有起来。")
        return
    try:
        import webview
        webview.create_window("AI可视化批量剪辑", f"http://127.0.0.1:{PORT}", width=1400, height=900, min_size=(1000, 650))
        webview.start(gui="edgechromium")
    except Exception:
        with open("desktop_error.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        msgbox("桌面窗口打开失败，错误已写入 desktop_error.log。把这个文件发我，我来修。")

if __name__ == "__main__":
    main()
