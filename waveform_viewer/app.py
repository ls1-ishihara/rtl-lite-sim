"""Waveform Viewer メイン GUI アプリケーション。"""
from __future__ import annotations

import os
import sys
import argparse
from collections.abc import Sequence
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .parser.base import WaveformData, Signal, RadixType
from .parser.loader import load_waveform_file
from .canvas import WaveformCanvas, THEME


class WaveformViewerApp:
    """Waveform Viewer のメインウィンドウおよびコントローラ。"""

    def __init__(self, root: tk.Tk, initial_file: str | None = None) -> None:
        self.root = root
        self.root.title("Waveform Viewer - [未読み込み]")
        self.root.geometry("1024x640")
        self.root.minsize(640, 400)

        # アプリテーマ設定 (ダーク背景)
        self.root.configure(bg=THEME["bg"])

        self.current_file_path: Path | None = None
        self.waveform_data: WaveformData | None = None

        self._apply_styles()
        self._create_menu()
        self._create_toolbar()
        self._create_main_content()
        self._create_statusbar()
        self._bind_shortcuts()

        if initial_file:
            self.load_file(initial_file)

    def _apply_styles(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        # ツールバーやボタンのダークテーマ用スタイル
        style.configure(
            "TFrame",
            background=THEME["panel_bg"],
        )
        style.configure(
            "Tool.TButton",
            background=THEME["header_bg"],
            foreground=THEME["text"],
            borderwidth=1,
            focuscolor="none",
            padding=4,
        )
        style.map(
            "Tool.TButton",
            background=[("active", THEME["selected_bg"]), ("pressed", THEME["grid_major"])],
            foreground=[("active", "#ffffff")],
        )
        style.configure(
            "Tool.TCombobox",
            fieldbackground=THEME["header_bg"],
            background=THEME["header_bg"],
            foreground=THEME["text"],
            arrowcolor=THEME["text"],
        )
        style.configure(
            "Tool.TEntry",
            fieldbackground=THEME["header_bg"],
            foreground=THEME["text"],
            insertcolor=THEME["text"],
        )

    def _create_menu(self) -> None:
        self.menubar = tk.Menu(self.root, bg=THEME["panel_bg"], fg=THEME["text"])

        # ファイルメニュー
        file_menu = tk.Menu(self.menubar, tearoff=0, bg=THEME["panel_bg"], fg=THEME["text"])
        file_menu.add_command(label="ファイルを開く... (Open)", command=self.open_file_dialog, accelerator="Ctrl+O")
        file_menu.add_command(label="再読み込み (Reload)", command=self.reload_file, accelerator="Ctrl+R")
        file_menu.add_separator()
        file_menu.add_command(label="終了 (Exit)", command=self.root.quit, accelerator="Ctrl+Q")
        self.menubar.add_cascade(label="ファイル (File)", menu=file_menu)

        # 表示メニュー
        view_menu = tk.Menu(self.menubar, tearoff=0, bg=THEME["panel_bg"], fg=THEME["text"])
        view_menu.add_command(label="ズームイン (Zoom In)", command=lambda: self.canvas.zoom_in(), accelerator="Ctrl++")
        view_menu.add_command(label="ズームアウト (Zoom Out)", command=lambda: self.canvas.zoom_out(), accelerator="Ctrl+-")
        view_menu.add_command(label="100% 表示 (Zoom 100%)", command=lambda: self.canvas.zoom_100(), accelerator="Ctrl+0")
        view_menu.add_command(label="全体表示 (Zoom Fit)", command=lambda: self.canvas.zoom_fit(), accelerator="Ctrl+F")
        view_menu.add_separator()

        # 基数サブメニュー
        radix_menu = tk.Menu(view_menu, tearoff=0, bg=THEME["panel_bg"], fg=THEME["text"])
        self.radix_var = tk.StringVar(value="hex")
        for r in [("16進数 (Hex)", "hex"), ("10進数 (Dec)", "dec"), ("2進数 (Bin)", "bin"), ("8進数 (Oct)", "oct"), ("生データ (Raw)", "raw")]:
            radix_menu.add_radiobutton(
                label=r[0],
                value=r[1],
                variable=self.radix_var,
                command=self._on_radix_change,
            )
        view_menu.add_cascade(label="全体の表示基数 (Radix)", menu=radix_menu)
        self.menubar.add_cascade(label="表示 (View)", menu=view_menu)

        # ナビゲーションメニュー
        nav_menu = tk.Menu(self.menubar, tearoff=0, bg=THEME["panel_bg"], fg=THEME["text"])
        nav_menu.add_command(label="前のエッジへ (Prev Edge)", command=lambda: self.canvas.go_prev_edge(), accelerator="[")
        nav_menu.add_command(label="次のエッジへ (Next Edge)", command=lambda: self.canvas.go_next_edge(), accelerator="]")
        self.menubar.add_cascade(label="移動 (Navigate)", menu=nav_menu)

        # ヘルプメニュー
        help_menu = tk.Menu(self.menubar, tearoff=0, bg=THEME["panel_bg"], fg=THEME["text"])
        help_menu.add_command(label="ショートカット一覧", command=self._show_shortcuts)
        help_menu.add_command(label="バージョン情報", command=self._show_about)
        self.menubar.add_cascade(label="ヘルプ (Help)", menu=help_menu)

        self.root.config(menu=self.menubar)

    def _create_toolbar(self) -> None:
        self.toolbar = tk.Frame(self.root, bg=THEME["panel_bg"], height=38, bd=1, relief=tk.RAISED)
        self.toolbar.pack(fill=tk.X, side=tk.TOP, padx=2, pady=2)

        # ファイル操作ボタン
        btn_open = tk.Button(
            self.toolbar, text="📁 開く", command=self.open_file_dialog,
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=8, pady=2
        )
        btn_open.pack(side=tk.LEFT, padx=3, pady=3)

        btn_reload = tk.Button(
            self.toolbar, text="🔄 再読込", command=self.reload_file,
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=8, pady=2
        )
        btn_reload.pack(side=tk.LEFT, padx=3, pady=3)

        # セパレータ
        tk.Frame(self.toolbar, width=2, bg=THEME["grid_major"]).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        # ズームボタン
        btn_zin = tk.Button(
            self.toolbar, text="🔍＋", command=lambda: self.canvas.zoom_in(),
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=6, pady=2
        )
        btn_zin.pack(side=tk.LEFT, padx=2, pady=3)

        btn_zout = tk.Button(
            self.toolbar, text="🔍－", command=lambda: self.canvas.zoom_out(),
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=6, pady=2
        )
        btn_zout.pack(side=tk.LEFT, padx=2, pady=3)

        btn_fit = tk.Button(
            self.toolbar, text="↔ 全体", command=lambda: self.canvas.zoom_fit(),
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=6, pady=2
        )
        btn_fit.pack(side=tk.LEFT, padx=2, pady=3)

        # セパレータ
        tk.Frame(self.toolbar, width=2, bg=THEME["grid_major"]).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        # エッジナビゲーションボタン
        btn_prev = tk.Button(
            self.toolbar, text="◀ 前エッジ [", command=lambda: self.canvas.go_prev_edge(),
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=6, pady=2
        )
        btn_prev.pack(side=tk.LEFT, padx=2, pady=3)

        btn_next = tk.Button(
            self.toolbar, text="▶ 次エッジ ]", command=lambda: self.canvas.go_next_edge(),
            bg=THEME["header_bg"], fg=THEME["text"], relief=tk.FLAT, padx=6, pady=2
        )
        btn_next.pack(side=tk.LEFT, padx=2, pady=3)

        # セパレータ
        tk.Frame(self.toolbar, width=2, bg=THEME["grid_major"]).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=4)

        # 基数選択 (Radix)
        tk.Label(self.toolbar, text="基数:", bg=THEME["panel_bg"], fg=THEME["text_dim"]).pack(side=tk.LEFT, padx=(4, 2))
        self.radix_combo = ttk.Combobox(
            self.toolbar,
            textvariable=self.radix_var,
            values=["hex", "dec", "bin", "oct", "raw"],
            state="readonly",
            width=6,
        )
        self.radix_combo.pack(side=tk.LEFT, padx=2, pady=3)
        self.radix_combo.bind("<<ComboboxSelected>>", lambda e: self._on_radix_change())

        # 右側: 信号フィルタ入力
        self.search_entry = tk.Entry(
            self.toolbar,
            bg=THEME["canvas_bg"],
            fg=THEME["text"],
            insertbackground=THEME["text"],
            relief=tk.FLAT,
            width=16,
        )
        self.search_entry.pack(side=tk.RIGHT, padx=6, pady=3)
        self.search_entry.bind("<KeyRelease>", self._on_filter_changed)

        tk.Label(self.toolbar, text="信号検索:", bg=THEME["panel_bg"], fg=THEME["text_dim"]).pack(side=tk.RIGHT, padx=2)

    def _create_main_content(self) -> None:
        self.canvas = WaveformCanvas(
            self.root,
            on_cursor_change=self._on_cursor_change,
            on_signal_select=self._on_signal_select,
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

    def _create_statusbar(self) -> None:
        self.statusbar = tk.Frame(self.root, bg=THEME["header_bg"], height=24)
        self.statusbar.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_file_label = tk.Label(
            self.statusbar,
            text="ファイル: なし",
            bg=THEME["header_bg"],
            fg=THEME["text"],
            anchor=tk.W,
            font=("Segoe UI", 9),
        )
        self.status_file_label.pack(side=tk.LEFT, padx=8)

        self.status_cursor_label = tk.Label(
            self.statusbar,
            text="Cursor: 0",
            bg=THEME["header_bg"],
            fg=THEME["cursor"],
            font=("Segoe UI", 9, "bold"),
        )
        self.status_cursor_label.pack(side=tk.RIGHT, padx=12)

        self.status_info_label = tk.Label(
            self.statusbar,
            text="",
            bg=THEME["header_bg"],
            fg=THEME["text_dim"],
            font=("Segoe UI", 9),
        )
        self.status_info_label.pack(side=tk.RIGHT, padx=12)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-o>", lambda e: self.open_file_dialog())
        self.root.bind("<Control-O>", lambda e: self.open_file_dialog())
        self.root.bind("<Control-r>", lambda e: self.reload_file())
        self.root.bind("<Control-R>", lambda e: self.reload_file())
        self.root.bind("<Control-q>", lambda e: self.root.quit())
        self.root.bind("<Control-plus>", lambda e: self.canvas.zoom_in())
        self.root.bind("<Control-minus>", lambda e: self.canvas.zoom_out())
        self.root.bind("<Control-0>", lambda e: self.canvas.zoom_100())
        self.root.bind("<Control-f>", lambda e: self.canvas.zoom_fit())
        self.root.bind("<bracketleft>", lambda e: self.canvas.go_prev_edge())
        self.root.bind("<bracketright>", lambda e: self.canvas.go_next_edge())

    def open_file_dialog(self) -> None:
        filetypes = [
            ("All Supported Waveform Files", "*.vcd;*.txt;*.ascii;*.log"),
            ("VCD Files (*.vcd)", "*.vcd"),
            ("Text/ASCII Waveform Files (*.txt, *.ascii)", "*.txt;*.ascii"),
            ("All Files", "*.*"),
        ]
        initial_dir = str(self.current_file_path.parent) if self.current_file_path else os.getcwd()
        path = filedialog.askopenfilename(
            title="波形ファイルを開く",
            filetypes=filetypes,
            initialdir=initial_dir,
        )
        if path:
            self.load_file(path)

    def load_file(self, filepath: str | Path) -> None:
        try:
            path = Path(filepath).resolve()
            data = load_waveform_file(path)
            self.waveform_data = data
            self.current_file_path = path

            # UI 更新
            self.root.title(f"Waveform Viewer - {path.name}")
            self.status_file_label.config(text=f"ファイル: {path.name} ({path.parent})")
            total_time = data.max_time - data.min_time
            self.status_info_label.config(
                text=f"信号数: {len(data.signals)} | 範囲: {data.min_time}〜{data.max_time} ({data.timescale})"
            )

            self.canvas.set_waveform_data(data)
            self._update_cursor_status(self.canvas.cursor_time)
        except Exception as e:
            messagebox.showerror("エラー", f"波形ファイルの読み込みに失敗しました:\n{e}")

    def reload_file(self) -> None:
        if self.current_file_path:
            self.load_file(self.current_file_path)

    def _on_radix_change(self) -> None:
        radix = self.radix_var.get()
        if radix in ("hex", "dec", "bin", "oct", "raw"):
            self.canvas.set_global_radix(radix)

    def _on_filter_changed(self, event: tk.Event) -> None:
        query = self.search_entry.get()
        self.canvas.filter_signals(query)

    def _on_cursor_change(self, time: int) -> None:
        self._update_cursor_status(time)

    def _update_cursor_status(self, time: int) -> None:
        unit = self.waveform_data.timescale if self.waveform_data else ""
        self.status_cursor_label.config(text=f"Cursor: {time}{unit}")

    def _on_signal_select(self, signal: Signal | None) -> None:
        if signal:
            radix = self.canvas.get_signal_radix(signal.name)
            val = signal.format_value(signal.get_value_at(self.canvas.cursor_time), radix)
            self.status_info_label.config(
                text=f"選択中: {signal.name} (幅: {signal.width}bit, 基数: {radix.upper()}) = {val}"
            )

    def _show_shortcuts(self) -> None:
        msg = (
            "【ショートカットキー】\n\n"
            "Ctrl + O : ファイルを開く\n"
            "Ctrl + R : ファイルの再読み込み\n"
            "Ctrl + + / マウスホイール上 (Ctrl) : ズームイン\n"
            "Ctrl + - / マウスホイール下 (Ctrl) : ズームアウト\n"
            "Ctrl + 0 : ズーム 100%\n"
            "Ctrl + F : 全体表示 (Fit)\n"
            "[ : 前のエッジへ移動\n"
            "] : 次のエッジへ移動\n"
            "Shift + マウスホイール : 横スクロール\n"
            "マウス左クリック : カーソル移動\n"
            "マウス左ドラッグ : 範囲ズーム\n"
            "信号行を選択して Delete : 表示から除外\n"
            "左ペイン右クリック : 信号ごとの基数変更・並べ替え\n"
        )
        messagebox.showinfo("ショートカット一覧", msg)

    def _show_about(self) -> None:
        messagebox.showinfo(
            "Waveform Viewer",
            "Waveform Viewer v1.0.0\nVCD / テキスト波形 (ASCII) 対応波形ビューワ GUI ツール\n\nPure Python & Tkinter Implementation",
        )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="VCD / テキスト波形 GUI ビューワ")
    parser.add_argument("file", nargs="?", help="読み込む波形ファイルパス (*.vcd, *.txt など)")
    parser.add_argument("--export-png", type=Path, help="GUIを開かずPNGを保存")
    parser.add_argument("--list-signals", action="store_true", help="信号名を一覧表示して終了")
    parser.add_argument("--signal", action="append", help="出力信号名。表示順に繰り返し指定")
    parser.add_argument("--start", type=int, help="開始時刻（波形の整数tick）")
    parser.add_argument("--end", type=int, help="終了時刻（波形の整数tick）")
    parser.add_argument("--width", type=int, help="PNGの幅。既定1280")
    parser.add_argument("--height", type=int, help="PNGの高さ。既定720")
    parser.add_argument("--radix", choices=("hex", "dec", "bin", "oct", "raw"),
                        help="PNGの表示基数。既定hex")
    args = parser.parse_args(argv)
    export_options = (args.signal, args.start, args.end, args.width, args.height, args.radix)
    if any(option is not None for option in export_options) and not args.export_png:
        parser.error("--signal/--start/--end/--width/--height/--radix require --export-png")
    if args.list_signals and args.export_png:
        parser.error("--list-signals and --export-png cannot be combined")
    if args.list_signals or args.export_png:
        if not args.file:
            parser.error("A waveform file is required")
        if args.export_png and args.export_png.resolve() == Path(args.file).resolve():
            parser.error("Output must not overwrite the input waveform")
        try:
            data = load_waveform_file(args.file)
            if args.list_signals:
                print(f"Timescale: {data.timescale}; range: {data.min_time}..{data.max_time}")
                for signal in data.signals:
                    print(signal.name)
                return
            try:
                from .png_export import export_png
            except ModuleNotFoundError as error:
                if error.name != "PIL":
                    raise
                parser.error("PNG export requires Pillow: pip install -r waveform_viewer\\requirements.txt")
            output = export_png(
                data, args.export_png, signals=args.signal, start=args.start, end=args.end,
                width=args.width if args.width is not None else 1280,
                height=args.height if args.height is not None else 720,
                radix=args.radix or "hex",
            )
        except (ValueError, OSError) as error:
            parser.error(str(error))
        print(f"Saved PNG: {output}")
        return

    root = tk.Tk()
    app = WaveformViewerApp(root, initial_file=args.file)
    root.mainloop()


if __name__ == "__main__":
    main()
