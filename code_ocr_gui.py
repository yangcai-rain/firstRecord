# -*- coding: utf-8 -*-
"""
图形界面：欢迎页 → 选择图片 → OCR 提取代码文本。
运行: python code_ocr_gui.py
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from extract_code_from_image import extract_text, load_image_bgr


class CodeOcrApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("代码截图提取")
        self.root.geometry("560x420")
        self.root.minsize(480, 360)

        self.image_path: Path | None = None
        self.path_var = tk.StringVar(value="尚未选择图片")
        self.gray_var = tk.BooleanVar(value=False)
        self._ocr: object | None = None
        self._queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self._busy = False

        self.frame_welcome = ttk.Frame(self.root, padding=48)
        self.frame_main = ttk.Frame(self.root, padding=20)

        self._build_welcome()
        self._build_main()

        self.frame_main.pack_forget()
        self.frame_welcome.pack(fill=tk.BOTH, expand=True)

        self.root.after(120, self._poll_queue)

    def _build_welcome(self) -> None:
        outer = ttk.Frame(self.frame_welcome)
        outer.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        title = ttk.Label(outer, text="代码截图提取", font=("", 22, "bold"))
        title.pack(pady=(0, 12))

        sub = ttk.Label(
            outer,
            text="从 IDE / 网页截图中识别文字，按行拼成可复制的代码。",
            font=("", 11),
            wraplength=420,
            justify=tk.CENTER,
        )
        sub.pack(pady=(0, 28))

        start_btn = ttk.Button(outer, text="开始", command=self._open_main, width=18)
        start_btn.pack()

        hint = ttk.Label(
            outer,
            text="首次识别会加载 OCR 模型，可能需要几十秒。",
            font=("", 9),
            foreground="#555",
        )
        hint.pack(pady=(24, 0))

    def _build_main(self) -> None:
        top = ttk.Frame(self.frame_main)
        top.pack(fill=tk.X, pady=(0, 10))

        ttk.Button(top, text="选择图片", command=self._pick_image).pack(side=tk.LEFT)
        path_lbl = ttk.Label(top, textvariable=self.path_var, wraplength=520)
        path_lbl.pack(side=tk.LEFT, padx=(12, 0), fill=tk.X, expand=True)

        opts = ttk.Frame(self.frame_main)
        opts.pack(fill=tk.X, pady=(0, 8))
        ttk.Checkbutton(
            opts,
            text="灰度预处理（减轻语法高亮颜色干扰）",
            variable=self.gray_var,
        ).pack(side=tk.LEFT)

        mid = ttk.Frame(self.frame_main)
        mid.pack(fill=tk.X, pady=(0, 8))

        self.run_btn = ttk.Button(
            mid,
            text="开始识别并提取",
            command=self._start_recognize,
            width=22,
        )
        self.run_btn.pack(side=tk.LEFT)

        self.progress = ttk.Progressbar(
            mid,
            mode="indeterminate",
            length=200,
        )
        self.progress.pack(side=tk.LEFT, padx=(16, 0))

        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(self.frame_main, textvariable=self.status_var).pack(anchor=tk.W)

        text_frame = ttk.Frame(self.frame_main)
        text_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        self.text = tk.Text(
            text_frame,
            wrap=tk.NONE,
            font=("Consolas", 11),
            undo=True,
            height=18,
        )
        sy = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self.text.yview)
        sx = ttk.Scrollbar(text_frame, orient=tk.HORIZONTAL, command=self.text.xview)
        self.text.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        text_frame.rowconfigure(0, weight=1)
        text_frame.columnconfigure(0, weight=1)

        bottom = ttk.Frame(self.frame_main)
        bottom.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(bottom, text="复制全部", command=self._copy_all).pack(side=tk.LEFT)
        ttk.Button(bottom, text="清空结果", command=self._clear_text).pack(side=tk.LEFT, padx=(8, 0))

    def _open_main(self) -> None:
        self.frame_welcome.pack_forget()
        self.root.geometry("920x700")
        self.frame_main.pack(fill=tk.BOTH, expand=True)

    def _pick_image(self) -> None:
        path = filedialog.askopenfilename(
            title="选择截图",
            filetypes=[
                ("图片", "*.png;*.jpg;*.jpeg;*.bmp;*.webp"),
                ("全部文件", "*.*"),
            ],
        )
        if path:
            self.image_path = Path(path)
            self.path_var.set(str(self.image_path.resolve()))
            self.status_var.set("已选择图片，点击「开始识别并提取」")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.run_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        if busy:
            self.progress.start(10)
        else:
            self.progress.stop()

    def _start_recognize(self) -> None:
        if self._busy:
            return
        if not self.image_path or not self.image_path.is_file():
            messagebox.showinfo("提示", "请先点击「选择图片」。")
            return

        self._set_busy(True)
        self.status_var.set("识别中，请稍候…")
        self.text.delete("1.0", tk.END)

        path = self.image_path
        use_gray = self.gray_var.get()

        def worker() -> None:
            try:
                img = load_image_bgr(path)
                if img is None:
                    self._queue.put(("err", "无法读取该图片文件。"))
                    return
                if self._ocr is None:
                    from paddleocr import PaddleOCR

                    self._ocr = PaddleOCR(
                        use_angle_cls=True,
                        lang="ch",
                        show_log=False,
                    )
                out = extract_text(img, use_gray, ocr=self._ocr)
                self._queue.put(("ok", out))
            except ImportError:
                self._queue.put(
                    (
                        "err",
                        "未安装依赖。请在当前目录执行：pip install -r requirements.txt",
                    )
                )
            except Exception as e:  # noqa: BLE001 — 展示给用户
                self._queue.put(("err", f"识别失败：{e}"))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                self._set_busy(False)
                if kind == "ok":
                    self.text.insert("1.0", payload)
                    if payload and not payload.endswith("\n"):
                        self.text.insert(tk.END, "\n")
                    self.status_var.set("完成。可复制结果或继续选择其他图片。")
                else:
                    self.status_var.set("出错")
                    messagebox.showerror("识别失败", payload)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_queue)

    def _copy_all(self) -> None:
        content = self.text.get("1.0", tk.END).rstrip("\n")
        if not content:
            messagebox.showinfo("提示", "没有可复制的内容。")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.status_var.set("已复制到剪贴板")

    def _clear_text(self) -> None:
        self.text.delete("1.0", tk.END)
        self.status_var.set("已清空")


def main() -> None:
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except tk.TclError:
        pass
    CodeOcrApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
