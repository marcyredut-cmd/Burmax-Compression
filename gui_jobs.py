# SPDX-License-Identifier: GPL-3.0-only
"""GUI-independent queue operations; no source files are modified."""
from pathlib import Path
import bmx


class Cancelled(Exception):
    pass


def plan(files, operation, directory=None):
    if operation not in ('c','d','v'):
        raise ValueError('Неизвестная операция')
    sources=list(dict.fromkeys(Path(p).resolve() for p in files))
    if not sources:
        raise ValueError('Выберите файлы')
    if operation!='v':
        if not directory or not Path(directory).is_dir():
            raise ValueError('Выберите существующую папку назначения')
        directory=Path(directory).resolve()
    jobs=[]
    targets=set()
    for source in sources:
        if not source.is_file():
            raise ValueError(f'Файл не найден: {source}')
        target=None
        if operation=='c':
            target=directory/(source.name+'.bmx')
        elif operation=='d':
            name=source.name
            restored=name[:-4] if name.lower().endswith('.bmx') else name+'.restored'
            if restored in ('','.','..'):
                restored=name+'.restored'
            target=directory/restored
        if target is not None:
            if target in targets or target.exists() or target.resolve() in sources:
                raise FileExistsError(f'Конфликт имён: {target}. Выберите другую папку.')
            targets.add(target)
        jobs.append((source,target))
    return jobs


def run_job(source,target,operation,profile,progress,cancelled):
    def callback(done,total):
        if cancelled():
            raise Cancelled('Операция отменена')
        progress(done,total)
    callback(0,None)
    if operation=='v':
        return bmx.verify_archive(source,callback),None
    return bmx.process(operation,source,target,profile,callback)
