import os
import random
import subprocess
import time
import ctypes
import json
import psutil
import re  # 正規表現モジュールを追加[cite: 2]
import tkinter as tk
from tkinter import filedialog, messagebox
import tkinter.font as tkfont
import win32gui
import win32process
import win32con
import win32com.client
from ctypes import wintypes

# --- Windows DPI設定 ---
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2) 
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except: pass

CONFIG_FILE = "config.json"
MPC_BE_PATH = r"C:\Program Files\MPC-BE x64\mpc-be64.exe"
BUFFER_SEC = 1800

# --- ショートカット解決関数 ---
def get_shortcut_target(shortcut_path):
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(shortcut_path)
        return shortcut.TargetPath
    except:
        return shortcut_path

# --- タスクバー制御 ---
class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

def set_taskbar_autohide(autohide=True):
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(abd)
    abd.hWnd = win32gui.FindWindow("Shell_TrayWnd", None)
    if abd.hWnd:
        abd.lParam = 0x00000001 if autohide else 0x00000002
        ctypes.windll.shell32.SHAppBarMessage(0x0000000A, ctypes.byref(abd))

# --- 動画処理ロジック ---
def get_video_duration(file_path):
    cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', file_path]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, timeout=5)
        return float(result.stdout)
    except: return None

def get_hwnds_for_pid(pid):
    def callback(hwnd, hwnds):
        if win32gui.IsWindowVisible(hwnd):
            _, found_pid = win32process.GetWindowThreadProcessId(hwnd)
            if found_pid == pid: hwnds.append(hwnd)
        return True
    hwnds = []
    win32gui.EnumWindows(callback, hwnds)
    return hwnds

# --- GUIクラス ---
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MPC-BE Multi-Tile Controller")
        
        self.default_font = tkfont.Font(family="Yu Gothic UI", size=10)
        self.option_add("*Font", self.default_font)
        
        self.video_folder = tk.StringVar()
        self.screen_width = tk.StringVar(value="4096")
        self.screen_height = tk.StringVar(value="2160")
        self.cols = tk.StringVar(value="4")
        self.rows = tk.StringVar(value="4")
        self.filter_text = tk.StringVar()
        
        self.load_config()
        self.create_widgets()

    def create_widgets(self):
        main_frame = tk.Frame(self, padx=20, pady=20)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        grid_params = {'pady': 5, 'sticky': tk.W}
        label_font = ("Yu Gothic UI", 10, "bold")
        short_width = 6 
        long_width = 25 
        
        # 1. 動画フォルダ
        tk.Label(main_frame, text="動画フォルダ:", font=label_font).grid(row=0, column=0, **grid_params)
        folder_frame = tk.Frame(main_frame)
        folder_frame.grid(row=0, column=1, columnspan=2, sticky=tk.W, pady=5)
        tk.Entry(folder_frame, textvariable=self.video_folder, width=long_width).pack(side=tk.LEFT, padx=(0, 5))
        tk.Button(folder_frame, text="参照...", command=self.browse_folder).pack(side=tk.LEFT)
        
        # 2. 画面解像度
        tk.Label(main_frame, text="画面解像度 [横/縦]:", font=label_font).grid(row=1, column=0, **grid_params)
        res_frame = tk.Frame(main_frame)
        res_frame.grid(row=1, column=1, sticky=tk.W)
        tk.Entry(res_frame, textvariable=self.screen_width, width=short_width).pack(side=tk.LEFT)
        tk.Label(res_frame, text=" x ").pack(side=tk.LEFT)
        tk.Entry(res_frame, textvariable=self.screen_height, width=short_width).pack(side=tk.LEFT)
        
        # 3. 分割数
        tk.Label(main_frame, text="分割数 (COLS/ROWS):", font=label_font).grid(row=2, column=0, **grid_params)
        div_frame = tk.Frame(main_frame)
        div_frame.grid(row=2, column=1, sticky=tk.W)
        tk.Entry(div_frame, textvariable=self.cols, width=short_width).pack(side=tk.LEFT)
        tk.Label(div_frame, text=" / ").pack(side=tk.LEFT)
        tk.Entry(div_frame, textvariable=self.rows, width=short_width).pack(side=tk.LEFT)
        
        # 4. フィルタ (正規表現対応の表示に変更)
        tk.Label(main_frame, text="正規表現フィルタ:", font=label_font).grid(row=4, column=0, **grid_params)
        filter_frame = tk.Frame(main_frame)
        filter_frame.grid(row=4, column=1, columnspan=2, sticky=tk.W, pady=5)
        tk.Entry(filter_frame, textvariable=self.filter_text, width=long_width).pack(side=tk.LEFT)
        tk.Label(filter_frame, text="(Regex)", fg="#666666", font=("Yu Gothic UI", 9)).pack(side=tk.LEFT, padx=5)

        # 5. ボタンエリア
        btn_frame = tk.Frame(main_frame, pady=20)
        btn_frame.grid(row=5, column=0, columnspan=3)
        
        btn_font = ("Yu Gothic UI", 11, "bold")
        btn_config = {'font': btn_font, 'fg': 'white', 'width': 18, 'height': 2, 'relief': tk.RAISED, 'bd': 2}
        
        tk.Button(btn_frame, text="実行 (Launch)", bg="#2E7D32", command=self.run_launch, **btn_config).pack(side=tk.LEFT, padx=5)
        tk.Button(btn_frame, text="全て再生/一時停止", bg="#FF9800", command=self.toggle_play_pause_all, **btn_config).pack(side=tk.LEFT, padx=5)
        tk.Button(btn_frame, text="全て終了 (Clean)", bg="#D32F2F", command=self.kill_all_and_restore, **btn_config).pack(side=tk.LEFT, padx=5)

    def browse_folder(self):
        folder = filedialog.askdirectory()
        if folder: self.video_folder.set(folder)

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    conf = json.load(f)
                    self.video_folder.set(conf.get("video_folder", ""))
                    self.screen_width.set(conf.get("screen_width", "4096"))
                    self.screen_height.set(conf.get("screen_height", "2160"))
                    self.cols.set(conf.get("cols", "4"))
                    self.rows.set(conf.get("rows", "4"))
                    self.filter_text.set(conf.get("filter_text", ""))
            except: pass

    def save_config(self):
        conf = {
            "video_folder": self.video_folder.get(),
            "screen_width": self.screen_width.get(),
            "screen_height": self.screen_height.get(),
            "cols": self.cols.get(),
            "rows": self.rows.get(),
            "filter_text": self.filter_text.get()
        }
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(conf, f, indent=4, ensure_ascii=False)

    def toggle_play_pause_all(self):
        for proc in psutil.process_iter(['name', 'pid']):
            try:
                if proc.info['name'] in ['mpc-be64.exe', 'mpc-be.exe']:
                    hwnds = get_hwnds_for_pid(proc.info['pid'])
                    for hwnd in hwnds:
                        rect = win32gui.GetClientRect(hwnd)
                        w = rect[2] - rect[0]
                        h = rect[3] - rect[1]
                        center_x = w // 2
                        center_y = h // 2
                        lparam = (center_y << 16) | center_x
                        win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
                        win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lparam)
            except: continue

    def kill_all_and_restore(self):
        set_taskbar_autohide(False)
        for proc in psutil.process_iter(['name']):
            try:
                if proc.info['name'] in ['mpc-be64.exe', 'mpc-be.exe']:
                    proc.kill()
            except: continue

    def run_launch(self):
        self.save_config()
        folder = self.video_folder.get()
        if not os.path.exists(folder):
            messagebox.showerror("エラー", "動画フォルダが見つかりません。")
            return

        set_taskbar_autohide(True)
        
        try:
            sw, sh = int(self.screen_width.get()), int(self.screen_height.get())
            c, r = int(self.cols.get()), int(self.rows.get())
        except: return

        # 正規表現パターンのコンパイル[cite: 2]
        try:
            pattern = re.compile(self.filter_text.get())
        except re.error:
            messagebox.showerror("エラー", "正規表現の構文が正しくありません。")
            return

        # re.search() を使用してフィルタリングを実装[cite: 2]
        all_files = [os.path.join(folder, f) for f in os.listdir(folder) 
                     if pattern.search(f) and f.lower().endswith(('.mp4', '.mkv', '.avi', '.mov', '.lnk'))]
        
        if not all_files:
            messagebox.showwarning("警告", "条件に合う動画が見つかりません。")
            return

        selected = random.sample(all_files, min(len(all_files), c * r))
        w_px, h_px = sw // c, sh // r

        for i, file_path in enumerate(selected):
            if file_path.lower().endswith('.lnk'):
                file_path = get_shortcut_target(file_path)
                
            col, row = i % c, i // c
            left, top = col * w_px, row * h_px
            
            duration = get_video_duration(file_path)
            start_ms = int(random.uniform(0, duration - BUFFER_SEC) * 1000) if duration and duration > BUFFER_SEC else 0

            cmd = [MPC_BE_PATH, file_path, "/new", "/open", "/start", str(start_ms)]
            proc = subprocess.Popen(cmd)

            time.sleep(0.1)
            for _ in range(30):
                hwnds = get_hwnds_for_pid(proc.pid)
                if hwnds:
                    for hwnd in hwnds:
                        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNORMAL)
                        win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, left, top, w_px, h_px, win32con.SWP_SHOWWINDOW)
                        win32gui.MoveWindow(hwnd, left, top, w_px, h_px, True)
                    break
                time.sleep(0.1)

if __name__ == "__main__":
    app = App()
    app.mainloop()