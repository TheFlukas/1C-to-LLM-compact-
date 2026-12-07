// Web Worker: держит Pyodide, чтобы интерфейс не зависал на сжатии больших выгрузок.
// Если на сервере нет интернета — скачайте Pyodide (full) в папку pyodide/ рядом и поставьте BASE = 'pyodide/'.
const BASE = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/';
importScripts(BASE + 'pyodide.js');

let py, bridge;
const post = (m) => self.postMessage(m);
const sync = (populate) => new Promise((res, rej) => py.FS.syncfs(populate, (e) => (e ? rej(e) : res())));

async function init() {
  post({ type: 'status', text: 'Загрузка Python (≈10 МБ, один раз — дальше из кэша браузера)…' });
  py = await loadPyodide({ indexURL: BASE });
  py.setStdout({ batched: (s) => post({ type: 'log', text: s }) });
  py.setStderr({ batched: (s) => post({ type: 'log', text: s }) });
  py.FS.mkdirTree('/out');
  py.FS.mount(py.FS.filesystems.IDBFS, {}, '/out');
  await sync(true); // подтягиваем ранее сжатое из IndexedDB
  py.FS.mkdirTree('/py');
  for (const f of ['cfg2compact.py', 'cfg_pack.py', 'bridge.py']) {
    const r = await fetch(f, { cache: 'no-cache' });
    if (!r.ok) throw new Error('Не загрузился ' + f);
    py.FS.writeFile('/py/' + f, await r.text());
  }
  py.runPython("import sys; sys.path.insert(0, '/py')");
  bridge = py.pyimport('bridge');
  post({ type: 'status', text: 'Готово' });
}

// Пишем файл в виртуальную ФС кусками, не держа весь файл в памяти ещё и как ArrayBuffer.
async function writeStreamed(path, file) {
  const fd = py.FS.open(path, 'w');
  const reader = file.stream().getReader();
  let done = 0;
  for (;;) {
    const { value, done: end } = await reader.read();
    if (end) break;
    py.FS.write(fd, value, 0, value.length);
    done += value.length;
  }
  py.FS.close(fd);
}

const handlers = {
  async configs() { return JSON.parse(bridge.list_configs()); },
  async find({ dir, q }) { return JSON.parse(bridge.find(dir, q)); },
  async pack({ dir, objects, linked, budget, maxLinked }) {
    return JSON.parse(bridge.pack(dir, JSON.stringify(objects), linked, budget, maxLinked));
  },
  async compress({ files, noRefs }) {
    py.FS.mkdirTree('/in');
    const paths = [];
    try {
      for (let i = 0; i < files.length; i++) {
        post({ type: 'log', text: 'Читаю ' + files[i].name + ' (' + Math.round(files[i].size / 1048576) + ' МБ)…' });
        const p = '/in/' + i + '.txt';
        await writeStreamed(p, files[i]);
        paths.push(p);
      }
      post({ type: 'log', text: 'Сжимаю (в браузере это дольше, чем в нативном Python — подождите)…' });
      const names = JSON.parse(bridge.compress(JSON.stringify(paths), !!noRefs));
      post({ type: 'log', text: 'Сохраняю в браузере…' });
      await sync(false);
      return names;
    } finally {
      for (const p of paths) { try { py.FS.unlink(p); } catch (e) {} }
    }
  },
  async importOut({ items }) {
    const tops = [...new Set(items.map((it) => it.rel.split('/')[0]))];
    bridge.remove_dirs(JSON.stringify(tops));
    let n = 0;
    for (const it of items) {
      const dir = it.rel.split('/').slice(0, -1).join('/');
      py.FS.mkdirTree('/out/' + dir);
      py.FS.writeFile('/out/' + it.rel, new Uint8Array(await it.file.arrayBuffer()));
      if (++n % 200 === 0) post({ type: 'log', text: 'Загружено файлов: ' + n + ' из ' + items.length });
    }
    post({ type: 'log', text: 'Сохраняю в браузере…' });
    await sync(false);
    return tops;
  },
  async wipe() { bridge.wipe(); await sync(false); return 'ok'; },
};

const ready = init().catch((e) => post({ type: 'fatal', text: String(e) }));
self.onmessage = async (e) => {
  const { id, cmd, args } = e.data;
  try {
    await ready;
    post({ id, result: await handlers[cmd](args || {}) });
  } catch (err) {
    post({ id, error: String(err && err.message ? err.message : err) });
  }
};
