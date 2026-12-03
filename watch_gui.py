# -*- coding: utf-8 -*-
"""
watch_gui.py — Trình giám sát Hot Reload cho AutoFlow Studio.
Tự động khởi động lại ứng dụng mỗi khi phát hiện thay đổi trong thư mục src/.
"""
import os
import sys
import time
import subprocess
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler


def kill_process(proc):
    if proc and proc.poll() is None:
        try:
            subprocess.call(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


class ReloadHandler(FileSystemEventHandler):
    def __init__(self, on_change_callback):
        super().__init__()
        self.on_change_callback = on_change_callback
        self.last_triggered = 0.0

    def on_any_event(self, event):
        if event.is_directory:
            return
        # Chỉ theo dõi file python
        if event.src_path.lower().endswith(".py"):
            now = time.time()
            # Debounce 0.5s tránh kích hoạt nhiều lần khi IDE lưu file
            if now - self.last_triggered > 0.5:
                self.last_triggered = now
                self.on_change_callback(event.src_path)


class DevReloader:
    def __init__(self, watch_dir="src", target_tab="🤖  Google Flow Bot"):
        self.watch_dir = watch_dir
        self.target_tab = target_tab
        self.proc = None

    def start_app(self):
        kill_process(self.proc)
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        if self.target_tab:
            env["AUTOFLOW_DEV_TAB"] = self.target_tab
        
        print("\n🚀 [HOT RELOAD] Khởi chạy ứng dụng AutoFlow (Tab: Google Flow Bot)...")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "src.main"],
            env=env
        )

    def on_file_changed(self, file_path):
        fname = os.path.basename(file_path)
        print(f"\n🔄 [HOT RELOAD] Phát hiện thay đổi trong {fname} -> Tải lại giao diện...")
        self.start_app()

    def run(self):
        print("=" * 60)
        print("   AutoFlow Studio — Live Hot Reload Dev Mode")
        print(f"   Đang giám sát thư mục: {self.watch_dir}/")
        print("   Bấm Ctrl+C trong cửa sổ này để tắt chế độ Hot Reload.")
        print("=" * 60)

        # Khởi động app lần đầu
        self.start_app()

        event_handler = ReloadHandler(self.on_file_changed)
        observer = Observer()
        observer.schedule(event_handler, path=self.watch_dir, recursive=True)
        observer.start()

        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("\n⏹ Đang đóng Hot Reload...")
        finally:
            observer.stop()
            observer.join()
            kill_process(self.proc)
            print("✔ Đã dừng.")


if __name__ == "__main__":
    reloader = DevReloader()
    reloader.run()
