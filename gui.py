"""SGF 转 PDF 桌面界面。"""
from __future__ import annotations

import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from sgf_to_pdf import read_sgf, write_pdf


def convert_one(source: Path, folder: Path, *, white_number_style: int = 0) -> Path:
    """自动编号避免覆盖；完整生成后再替换预留文件。"""
    folder.mkdir(parents=True, exist_ok=True)
    index = 1
    while True:
        suffix = '' if index == 1 else f' ({index})'
        destination = folder / f'{source.stem}{suffix}.pdf'
        try:
            with destination.open('xb'):
                pass
            break
        except FileExistsError:
            index += 1
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, suffix='.pdf', delete=False) as stream:
            temporary = Path(stream.name)
        write_pdf(read_sgf(source), temporary, white_number_style=white_number_style)
        os.replace(temporary, destination)
        return destination
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.paths: list[Path] = []
        self.output_folder: Path | None = None
        self.results: list[Path] = []
        self.busy = False
        self.events = queue.Queue()
        root.title('SGF to PDF · 围棋手记')
        root.geometry('720x660')
        root.minsize(680, 630)
        root.configure(bg='#f3f5f7')
        root.protocol('WM_DELETE_WINDOW', self.close)
        resource_dir = Path(__file__).resolve().parent
        if (resource_dir / 'rengo.ico').is_file():
            root.iconbitmap(str(resource_dir / 'rengo.ico'))
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('TFrame', background='#f3f5f7')
        style.configure('TLabel', background='#f3f5f7', foreground='#263344')
        style.configure('Sub.TLabel', foreground='#697789')
        style.configure('TButton', padding=(14, 9))
        style.configure('Primary.TButton', background='#234d44', foreground='white')
        style.map('Primary.TButton', background=[('disabled', '#aebdb8'), ('active', '#316557')])
        style.configure('Treeview', rowheight=34, background='white', fieldbackground='white', borderwidth=0)
        style.configure('Treeview.Heading', background='#e7ecef', padding=(8, 7))
        style.configure('Horizontal.TProgressbar', background='#397363', troughcolor='#e1e7e5')
        panel = ttk.Frame(root, padding=28)
        panel.pack(fill='both', expand=True)
        ttk.Label(panel, text='把一局棋，留在纸上。', font=('Microsoft YaHei UI', 22, 'bold')).pack(anchor='w')
        ttk.Label(panel, text='19 路 SGF → A4 手记棋谱 PDF', style='Sub.TLabel').pack(anchor='w', pady=(6, 22))
        toolbar = ttk.Frame(panel)
        toolbar.pack(fill='x')
        self.choose_btn = ttk.Button(toolbar, text='＋ 添加棋谱', command=self.choose)
        self.choose_btn.pack(side='left')
        self.clear_btn = ttk.Button(toolbar, text='清空', command=self.clear)
        self.clear_btn.pack(side='left', padx=8)
        self.counter = ttk.Label(toolbar, text='尚未添加棋谱', style='Sub.TLabel')
        self.counter.pack(side='right')
        table_frame = ttk.Frame(panel)
        table_frame.pack(fill='both', expand=True, pady=14)
        self.table = ttk.Treeview(table_frame, columns=('file', 'state'), show='headings', selectmode='browse', height=4)
        self.table.heading('file', text='棋谱文件')
        self.table.heading('state', text='状态')
        self.table.column('file', width=460, minwidth=280)
        self.table.column('state', width=100, minwidth=80, stretch=False, anchor='center')
        scroll = ttk.Scrollbar(table_frame, orient='vertical', command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.table.pack(side='left', fill='both', expand=True)
        self.folder_btn = ttk.Button(panel, text='选择输出文件夹…', command=self.choose_folder)
        self.folder_btn.pack(anchor='w')
        self.folder_label = ttk.Label(panel, text='默认：每份棋谱旁的 output 文件夹；同名文件自动编号', style='Sub.TLabel', wraplength=620)
        self.folder_label.pack(anchor='w', pady=(7, 14))
        options = ttk.Frame(panel)
        options.pack(fill='x', pady=(0, 14))
        ttk.Label(options, text='白方手数').pack(side='left', padx=(0, 12))
        self.white_style = tk.IntVar(master=root, value=0)
        self.white_style_buttons = []
        for value, label in enumerate(('红字', '白字灰底（黑白打印）')):
            button = ttk.Radiobutton(options, text=label, variable=self.white_style, value=value)
            button.pack(side='left', padx=(0, 12))
            self.white_style_buttons.append(button)
        self.progress = ttk.Progressbar(panel, mode='determinate')
        self.progress.pack(fill='x')
        bottom = ttk.Frame(panel)
        bottom.pack(fill='x', pady=(16, 0))
        self.status = ttk.Label(bottom, text='添加棋谱后即可开始', style='Sub.TLabel')
        self.status.pack(side='left')
        self.open_btn = ttk.Button(bottom, text='打开结果', command=self.open_output, state='disabled')
        self.open_btn.pack(side='right', padx=(8, 0))
        self.convert_btn = ttk.Button(bottom, text='生成 PDF', style='Primary.TButton', command=self.convert, state='disabled')
        self.convert_btn.pack(side='right')
        root.after(100, self.poll)

    def choose(self):
        if self.busy:
            return
        files = filedialog.askopenfilenames(parent=self.root, title='添加 SGF 棋谱', filetypes=[('SGF 棋谱', '*.sgf'), ('所有文件', '*.*')])
        for filename in files:
            path = Path(filename).resolve()
            if path not in self.paths:
                index = len(self.paths)
                self.paths.append(path)
                self.table.insert('', 'end', iid=str(index), values=(path.name, '待转换'))
        self.counter.configure(text=f'已添加 {len(self.paths)} 份棋谱')
        self.convert_btn.configure(state='normal' if self.paths else 'disabled')

    def clear(self):
        if self.busy:
            return
        self.paths.clear()
        self.table.delete(*self.table.get_children())
        self.counter.configure(text='尚未添加棋谱')
        self.convert_btn.configure(state='disabled')
        self.progress['value'] = 0
        self.status.configure(text='添加棋谱后即可开始')

    def choose_folder(self):
        if self.busy:
            return
        folder = filedialog.askdirectory(parent=self.root, title='选择 PDF 输出文件夹')
        if folder:
            self.output_folder = Path(folder)
            self.folder_label.configure(text=str(self.output_folder))

    def convert(self):
        if self.busy or not self.paths:
            return
        self.busy = True
        self.results = []
        sources, output = tuple(self.paths), self.output_folder
        white_number_style = self.white_style.get()
        for button in (self.choose_btn, self.clear_btn, self.folder_btn, self.convert_btn, self.open_btn):
            button.configure(state='disabled')
        for button in self.white_style_buttons:
            button.state(['disabled'])
        self.progress.configure(maximum=len(sources), value=0)
        for index in range(len(sources)):
            self.table.set(str(index), 'state', '等待中')
        self.status.configure(text='正在生成，请稍候…')
        def worker():
            failures = []
            for index, source in enumerate(sources):
                self.events.put(('working', index))
                try:
                    destination = convert_one(source, output or source.parent / 'output',
                                              white_number_style=white_number_style)
                    self.events.put(('success', index, destination))
                except Exception as exc:
                    failures.append(f'{source.name}: {exc}')
                    self.events.put(('failure', index))
            self.events.put(('finished', failures))
        threading.Thread(target=worker, daemon=False).start()

    def poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == 'working':
                    self.table.set(str(event[1]), 'state', '生成中…')
                elif kind in ('success', 'failure'):
                    self.table.set(str(event[1]), 'state', '已完成' if kind == 'success' else '失败')
                    self.progress['value'] += 1
                    if kind == 'success':
                        self.results.append(event[2])
                elif kind == 'finished':
                    self.busy = False
                    for button in (self.choose_btn, self.clear_btn, self.folder_btn, self.convert_btn):
                        button.configure(state='normal')
                    for button in self.white_style_buttons:
                        button.state(['!disabled'])
                    self.open_btn.configure(state='normal' if self.results else 'disabled')
                    self.status.configure(text=f'完成 {len(self.results)} 份' + (f'，失败 {len(event[1])} 份' if event[1] else ' · 可打开结果文件夹'))
                    if event[1]:
                        messagebox.showerror('部分棋谱转换失败', '\n'.join(event[1]), parent=self.root)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def open_output(self):
        if self.results:
            try:
                os.startfile(str(self.results[-1].parent))
            except OSError as exc:
                messagebox.showerror('无法打开文件夹', str(exc), parent=self.root)

    def close(self):
        if self.busy:
            messagebox.showinfo('正在生成棋谱', '请等待转换完成后再关闭，避免生成不完整的 PDF。', parent=self.root)
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    if '--self-test' in sys.argv:
        root.withdraw()
        try:
            app = App(root)
            root.update_idletasks()
            if app.white_style.get() != 0:
                raise RuntimeError('白方手数默认样式应为红字')
            with tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / 'test.sgf'
                source.write_text('(;SZ[19];B[aa];W[bb];B[bb];W[])', encoding='utf-8')
                for value, button in enumerate(app.white_style_buttons):
                    button.invoke()
                    if app.white_style.get() != value:
                        raise RuntimeError('白方手数样式切换失败')
                    result = convert_one(source, Path(folder) / 'output',
                                         white_number_style=app.white_style.get())
                    if not result.read_bytes().startswith(b'%PDF-'):
                        raise RuntimeError('PDF 自检失败')
        finally:
            root.destroy()
        return
    App(root)
    root.mainloop()


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        import traceback
        log = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir()) / 'sgf2pdf-self-test.log'
        try:
            main()
        except Exception:
            log.write_text(traceback.format_exc(), encoding='utf-8')
            sys.exit(1)
        log.write_text('PASS: Tk, fonts and PDF conversion', encoding='utf-8')
    else:
        main()
