"""
main.py — Entry point chính của ứng dụng AutoFlow.
Khởi tạo và chạy giao diện CustomTkinter.
"""
import sys
from pathlib import Path

# Đảm bảo thư mục gốc dự án luôn có trong sys.path
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.gui import App


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
