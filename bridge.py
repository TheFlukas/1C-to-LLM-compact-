# -*- coding: utf-8 -*-
"""Мост между браузером (Pyodide) и скриптами cfg2compact.py / cfg_pack.py.
Все функции принимают и возвращают строки/JSON — так проще передавать через границу JS<->Python."""
import contextlib
import io
import json
import os
import shutil
import sys

import cfg2compact
import cfg_pack

OUT = '/out'


def list_configs(out=OUT):
    res = []
    if os.path.isdir(out):
        for root, dirs, _ in os.walk(out):
            if os.path.relpath(root, out).count(os.sep) > 2:
                dirs[:] = []
                continue
            if os.path.isfile(os.path.join(root, '_index.md')) or os.path.isfile(os.path.join(root, '_README.md')):
                res.append(root)
                dirs[:] = []
    return json.dumps(sorted(res), ensure_ascii=False)


def find(d, q):
    cfg = cfg_pack.Config(d)
    q = q.lower().strip()
    rows = []
    for g in sorted(cfg.groups()):
        hits = []
        for n in cfg.names(g):
            if not q or q in n.lower():
                hits.append(n)
            else:
                b = cfg.block(g, n) or ''
                if q in b.split('\n', 1)[0].lower():
                    hits.append(n)
        if hits:
            rows.append({'group': g, 'names': sorted(hits), 'total': len(hits)})
    return json.dumps(rows, ensure_ascii=False)


def pack(d, objects_json, linked, budget, max_linked, tmp='/tmp/pack.md'):
    objs = json.loads(objects_json)
    argv = [d] + objs + ['-o', tmp, '--budget', str(int(budget)), '--max-linked', str(int(max_linked))]
    if linked:
        argv.append('--linked')
    sys.argv = ['cfg_pack.py'] + argv
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            cfg_pack.main()
    except SystemExit as e:
        if e.code not in (None, 0):
            msg = e.code if isinstance(e.code, str) else err.getvalue()
            return json.dumps({'ok': False, 'error': str(msg).strip()}, ensure_ascii=False)
    with open(tmp, encoding='utf-8') as f:
        text = f.read()
    return json.dumps({'ok': True, 'text': text, 'size': len(text.encode('utf-8'))}, ensure_ascii=False)


def compress(inputs_json, no_refs, out=OUT, tmp='/tmp/new'):
    """Сжимает во временный каталог и затем заменяет папки конфигураций целиком (без «хвостов» старых файлов)."""
    inputs = json.loads(inputs_json)
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    sys.argv = ['cfg2compact.py'] + inputs + ['-o', tmp] + (['--no-refs'] if no_refs else [])
    cfg2compact.main()
    names = os.listdir(tmp)
    os.makedirs(out, exist_ok=True)
    for n in names:
        dst = os.path.join(out, n)
        shutil.rmtree(dst, ignore_errors=True)
        shutil.move(os.path.join(tmp, n), dst)
    return json.dumps(names, ensure_ascii=False)


def wipe(out=OUT):
    for n in os.listdir(out):
        shutil.rmtree(os.path.join(out, n), ignore_errors=True)
    return 'ok'


def remove_dirs(rel_json, out=OUT):
    """Удаляет папки конфигураций (первые сегменты путей) перед импортом готового out."""
    for n in json.loads(rel_json):
        shutil.rmtree(os.path.join(out, n), ignore_errors=True)
    return 'ok'
