# SPDX-License-Identifier: GPL-3.0-only
"""BMX desktop application — run with python gui.py."""
import queue
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import bmx
import gui_jobs

BG='#151922'
PANEL='#202633'
BORDER='#343e50'
FG='#edf2fb'
MUTED='#a5afc0'
ACCENT='#80e5bc'
DARK='#132a22'
FONT=('Segoe UI',11)


def human(n):
    if n is None:
        return '—'
    for unit in ('Б','КБ','МБ','ГБ','ТБ'):
        if n<1024 or unit=='ТБ':
            return f'{n:.1f} {unit}' if unit!='Б' else f'{int(n)} Б'
        n/=1024


class App:
    def __init__(self,root):
        self.root=root
        root.title('BMX 1.0 — Burmax Compression')
        root.configure(bg=BG)
        root.geometry('920x680')
        root.minsize(720,580)
        root.option_add('*Font',FONT)
        self.files=[]
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.busy=False
        self.op=tk.StringVar(value='c')
        self.profile=tk.StringVar(value='balanced')
        self.directory=tk.StringVar()
        self.status=tk.StringVar(value='Выберите файлы для обработки.')
        self.summary=tk.StringVar(value='')
        self.percent=tk.DoubleVar(value=0)
        self.setup_styles()
        self.build()
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.poll)

    def setup_styles(self):
        s=ttk.Style(self.root)
        s.theme_use('clam')
        s.configure('.',background=BG,foreground=FG,font=FONT)
        s.configure('TButton',background=PANEL,foreground=FG,padding=(14,9),bordercolor=BORDER)
        s.map('TButton',background=[('active',BORDER),('disabled',BG)],foreground=[('disabled',MUTED)])
        s.configure('Accent.TButton',background=ACCENT,foreground=DARK,padding=(22,10),font=('Segoe UI',11,'bold'))
        s.map('Accent.TButton',background=[('active','#a4f3d2'),('disabled',BORDER)],foreground=[('disabled',MUTED)])
        s.configure('TRadiobutton',background=BG,foreground=FG,padding=6)
        s.map('TRadiobutton',background=[('active',BG)],foreground=[('disabled',MUTED)])
        s.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=35,borderwidth=0)
        s.configure('Treeview.Heading',background=BORDER,foreground=FG,font=('Segoe UI',10,'bold'),padding=8)
        s.map('Treeview',background=[('selected','#3a5a55')],foreground=[('selected',FG)])
        s.configure('TEntry',fieldbackground=PANEL,foreground=FG,insertcolor=FG,padding=7,bordercolor=BORDER)
        s.configure('Horizontal.TProgressbar',background=ACCENT,troughcolor=PANEL,bordercolor=PANEL,lightcolor=ACCENT,darkcolor=ACCENT)

    def label(self,parent,text='',**kw):
        return tk.Label(parent,text=text,bg=BG,fg=FG,anchor='w',**kw)

    def build(self):
        root=self.root
        body=tk.Frame(root,bg=BG,padx=24,pady=20)
        body.pack(fill='both',expand=True)
        header=tk.Frame(body,bg=BG)
        header.pack(fill='x')
        tk.Label(header,text='BMX',bg=BG,fg=ACCENT,font=('Segoe UI',30,'bold')).pack(side='left')
        tk.Label(header,text='1.0  /  Burmax Compression',bg=BG,fg=MUTED,font=('Segoe UI',11)).pack(side='left',padx=14,pady=(12,0))
        self.label(body,'Операция',font=('Segoe UI',12,'bold')).pack(fill='x',pady=(16,2))
        ops=tk.Frame(body,bg=BG);ops.pack(fill='x')
        self.radios=[]
        for title,val in [('Сжать','c'),('Распаковать','d'),('Проверить архив','v')]:
            b=ttk.Radiobutton(ops,text=title,value=val,variable=self.op,command=self.change_mode)
            b.pack(side='left',padx=(0,12));self.radios.append(b)
        tools=tk.Frame(body,bg=BG);tools.pack(fill='x',pady=(12,8))
        self.add=ttk.Button(tools,text='+ Добавить файлы',command=self.add_files);self.add.pack(side='left')
        self.remove=ttk.Button(tools,text='Удалить из списка',command=self.remove_files);self.remove.pack(side='left',padx=8)
        self.clear=ttk.Button(tools,text='Очистить',command=self.clear_files);self.clear.pack(side='left')
        self.count=tk.Label(tools,text='0 файлов',bg=BG,fg=MUTED);self.count.pack(side='right')
        table=tk.Frame(body,bg=PANEL);table.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(table,columns=('name','size','state'),show='headings',selectmode='extended',height=6)
        for field,title,width in [('name','Файл',370),('size','Размер',110),('state','Состояние',190)]:
            self.tree.heading(field,text=title);self.tree.column(field,width=width,minwidth=75,stretch=field=='name')
        self.tree.pack(side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview)
        scroll.pack(side='right',fill='y');self.tree.configure(yscrollcommand=scroll.set)
        self.label(body,'Папка назначения',font=('Segoe UI',11,'bold')).pack(fill='x',pady=(13,4))
        dest=tk.Frame(body,bg=BG);dest.pack(fill='x')
        self.entry=ttk.Entry(dest,textvariable=self.directory);self.entry.pack(side='left',fill='x',expand=True)
        self.browse=ttk.Button(dest,text='Выбрать…',command=self.choose_directory);self.browse.pack(side='left',padx=(8,0))
        profiles=tk.Frame(body,bg=BG);profiles.pack(fill='x',pady=(9,4))
        self.label(profiles,'Режим:').pack(side='left',padx=(0,10))
        self.profile_buttons=[]
        for title,val in [('Быстрый','fast'),('Баланс','balanced'),('Максимум','max')]:
            b=ttk.Radiobutton(profiles,text=title,value=val,variable=self.profile)
            b.pack(side='left',padx=(0,10));self.profile_buttons.append(b)
        progress=tk.Frame(body,bg=BG);progress.pack(fill='x',pady=(7,5))
        tk.Label(progress,textvariable=self.status,bg=BG,fg=FG,anchor='w').pack(fill='x')
        ttk.Progressbar(progress,variable=self.percent,maximum=100).pack(fill='x',pady=6)
        tk.Label(progress,textvariable=self.summary,bg=BG,fg=MUTED,anchor='w').pack(fill='x')
        footer=tk.Frame(body,bg=BG);footer.pack(fill='x',pady=(6,0))
        self.start=ttk.Button(footer,text='Начать сжатие',style='Accent.TButton',command=self.start_jobs);self.start.pack(side='left')
        self.stop=ttk.Button(footer,text='Отменить',command=self.request_cancel,state='disabled');self.stop.pack(side='left',padx=9)
        tk.Label(footer,text='SHA-256  •  без перезаписи',bg=BG,fg=MUTED).pack(side='right')

    def change_mode(self):
        op=self.op.get()
        self.start.configure(text={'c':'Начать сжатие','d':'Распаковать','v':'Проверить'}[op])
        for w in self.profile_buttons:
            w.configure(state='normal' if op=='c' and not self.busy else 'disabled')
        for w in (self.entry,self.browse):
            w.configure(state='normal' if op!='v' and not self.busy else 'disabled')
        self.summary.set('')
        self.percent.set(0)
        for i in self.tree.get_children():
            self.tree.set(i,'state','Готов к обработке')

    def add_files(self):
        types=[('Архивы BMX','*.bmx'),('Все файлы','*')] if self.op.get()!='c' else [('Все файлы','*')]
        paths=filedialog.askopenfilenames(title='Выберите файлы',filetypes=types)
        for raw in paths:
            p=Path(raw).resolve()
            if p not in self.files:
                try:
                    size=p.stat().st_size
                except OSError as e:
                    messagebox.showerror('Файл недоступен',str(e));continue
                self.files.append(p)
                self.tree.insert('', 'end',iid=str(p),values=(p.name,human(size),'Готов к обработке'))
        if paths and not self.directory.get():
            self.directory.set(str(Path(paths[0]).resolve().parent))
        self.count.configure(text=f'Файлов: {len(self.files)}')

    def remove_files(self):
        for iid in self.tree.selection():
            self.files.remove(Path(iid))
            self.tree.delete(iid)
        self.count.configure(text=f'Файлов: {len(self.files)}')

    def clear_files(self):
        children=self.tree.get_children()
        if children:self.tree.delete(*children)
        self.files.clear();self.count.configure(text='Файлов: 0')

    def choose_directory(self):
        p=filedialog.askdirectory(initialdir=self.directory.get() or str(Path.home()))
        if p:self.directory.set(p)

    def set_busy(self,flag):
        self.busy=flag
        for w in [self.add,self.remove,self.clear,self.start,*self.radios]:
            w.configure(state='disabled' if flag else 'normal')
        for w in self.profile_buttons:
            w.configure(state='normal' if not flag and self.op.get()=='c' else 'disabled')
        for w in (self.entry,self.browse):
            w.configure(state='normal' if not flag and self.op.get()!='v' else 'disabled')
        self.stop.configure(state='normal' if flag else 'disabled')

    def start_jobs(self):
        op,profile=self.op.get(),self.profile.get()
        try:
            jobs=gui_jobs.plan(self.files,op,self.directory.get())
        except (OSError,ValueError) as e:
            messagebox.showerror('Не удалось начать',str(e));return
        self.cancel.clear();self.set_busy(True);self.percent.set(0);self.summary.set('')
        self.status.set('Подготовка…')
        for source,_ in jobs:self.tree.set(str(source),'state','В очереди')
        threading.Thread(target=self.worker,args=(jobs,op,profile),daemon=True).start()

    def worker(self,jobs,op,profile):
        ok=failed=0
        total_in=total_out=0
        begun=time.monotonic()
        for index,(source,target) in enumerate(jobs):
            if self.cancel.is_set():break
            self.events.put(('row',str(source),'Обработка…'))
            last=[0.0]
            def progress(done,total):
                now=time.monotonic()
                if now-last[0]<0.1 and done!=total:return
                last[0]=now
                percent=100*(index+(done/total if total else 0))/len(jobs)
                self.events.put(('progress',min(percent,99.9),f'{index+1}/{len(jobs)}  {source.name}  ·  {human(done)} / {human(total)}'))
            try:
                a,b=gui_jobs.run_job(source,target,op,profile,progress,self.cancel.is_set)
                ok+=1
                total_in+=a
                if b is not None:total_out+=b
                text='SHA-256 совпадает' if op=='v' else f'Готово · {human(b)}'
                self.events.put(('row',str(source),text))
            except gui_jobs.Cancelled:
                self.events.put(('row',str(source),'Отменено'))
                break
            except Exception as e:
                failed+=1
                self.events.put(('row',str(source),'Ошибка'))
                self.events.put(('error',source.name,str(e)))
        if self.cancel.is_set():
            for source,_ in jobs:
                self.events.put(('pending',str(source)))
        self.events.put(('done',ok,failed,len(jobs),total_in,total_out,time.monotonic()-begun,op,self.cancel.is_set()))

    def poll(self):
        try:
            while True:
                event=self.events.get_nowait();kind=event[0]
                if kind=='row':
                    self.tree.set(event[1],'state',event[2])
                elif kind=='pending':
                    if self.tree.set(event[1],'state')=='В очереди':self.tree.set(event[1],'state','Пропущено')
                elif kind=='progress':
                    self.percent.set(event[1]);self.status.set(event[2])
                elif kind=='error':
                    messagebox.showerror(event[1],event[2])
                elif kind=='done':
                    _,ok,fail,total,a,b,seconds,op,cancelled=event
                    self.set_busy(False)
                    if not cancelled:self.percent.set(100)
                    self.status.set(f'{"Отменено" if cancelled else "Завершено"}: {ok}/{total} успешно, ошибок: {fail}')
                    text=f'Время: {seconds:.2f} с'
                    if op=='c' and a:text+=f'  ·  {human(a)} → {human(b)}  ·  экономия {100*(1-b/a):.1f}%'
                    self.summary.set(text)
        except queue.Empty:
            pass
        self.root.after(100,self.poll)

    def request_cancel(self):
        self.cancel.set();self.status.set('Отмена после текущего блока…')
        self.stop.configure(state='disabled')

    def close(self):
        if self.busy:
            self.request_cancel()
            messagebox.showinfo('Операция активна','Дождитесь завершения отмены, затем закройте окно.')
        else:self.root.destroy()


if __name__=='__main__':
    root=tk.Tk()
    App(root)
    root.mainloop()
