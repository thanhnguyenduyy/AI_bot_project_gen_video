"""
watermark_worker.py — Worker giữ Chrome head‑less mở suốt quá trình batch.

Mục tiêu:
- Khởi tạo Chrome duy nhất một lần.
- Cung cấp phương thức `process(video_path, output_path)` để xóa watermark.
- Đóng Chrome khi không còn công việc (`shutdown`).

Sử dụng `playwright` (đã có sẵn trong dự án) hoặc `selenium` tùy môi trường.
"""

import os
import asyncio
from pathlib import Path

# Thư viện Playwright được dùng trong các phần khác của dự án (đã có trong môi trường).
from playwright.async_api import async_playwright

class WatermarkWorker:
    """Quản lý một instance Chrome head‑less để xóa watermark khỏi video.

    - Khởi tạo một lần khi tạo đối tượng.
    - `process` nhận đường dẫn video đầu vào và đường dẫn đầu ra, thực hiện xóa logo.
    - `shutdown` đóng trình duyệt.
    """

    def __init__(self):
        self.browser = None
        self.context = None
        self.page = None
        # Thông tin cấu hình có thể lấy từ config nếu cần
        self._init_task = asyncio.get_event_loop().run_until_complete(self._launch_browser())

    async def _launch_browser(self):
        """Khởi tạo Chrome head‑less và mở trang xử lý watermark.
        Đường dẫn URL và script cụ thể tùy thuộc vào dự án (có thể đổi ở config).
        """
        playwright = await async_playwright().start()
        self.browser = await playwright.chromium.launch(headless=False, args=["--start-fullscreen"])
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        # Ví dụ: mở một công cụ web nội bộ để xóa watermark
        # self.page.goto("http://localhost:8000/remove_watermark")
        # Đợi cho trang tải xong (timeout tùy chỉnh)
        await self.page.wait_for_load_state('networkidle')
        return True

    async def _process_async(self, input_path: str, output_path: str) -> bool:
        """Thực hiện xóa watermark cho một video.
        Thực thi các thao tác trên `self.page`.
        Trả về True nếu thành công, False nếu có lỗi.
        """
        try:
            # Đưa video vào trang (có thể dùng input file element)
            input_selector = "input[type='file']"
            await self.page.set_input_files(input_selector, input_path)
            # Click nút bắt đầu xử lý – selector tùy dự án
            await self.page.click("button#start")
            # Đợi quá trình hoàn thành – có thể dùng selector kết quả
            await self.page.wait_for_selector("#result", timeout=120000)  # 2 phút max
            # Tải file kết quả xuống
            download = await self.page.wait_for_event('download')
            await download.save_as(output_path)
            return True
        except Exception as e:
            # Ghi log lỗi (có thể dùng hàm log chung của dự án)
            from src.config import write_log
            write_log(f"⚠️ WatermarkWorker error: {e}", is_error=True)
            return False

    def process(self, input_path: str, output_path: str) -> bool:
        """Giao diện đồng bộ cho các phần khác của ứng dụng.
        Dùng asyncio để chạy `_process_async` và chờ kết quả.
        """
        return asyncio.get_event_loop().run_until_complete(
            self._process_async(input_path, output_path)
        )

    def shutdown(self):
        """Đóng trình duyệt khi batch kết thúc.
        """
        if self.page:
            asyncio.get_event_loop().run_until_complete(self.page.close())
        if self.context:
            asyncio.get_event_loop().run_until_complete(self.context.close())
        if self.browser:
            asyncio.get_event_loop().run_until_complete(self.browser.close())
        # Playwright sẽ tự đóng khi đóng browser
        # Không cần explicit stop vì đã dùng async_playwright().start() trong _launch_browser

    # Đảm bảo tài nguyên được giải phóng khi đối tượng bị garbage‑collected
    def __del__(self):
        try:
            self.shutdown()
        except Exception:
            pass
