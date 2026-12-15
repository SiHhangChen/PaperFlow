'use strict';
const $ = (id) => document.getElementById(id);
function node(tag, cls, value) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (value != null) el.textContent = value;
  return el;
}
function action(label, name, fn, cls = 'secondary') {
  const btn = node('button', cls);
  btn.type = 'button';
  if (name) btn.append(icon(name));
  if (label) btn.append(node('span', '', label));
  btn.onclick = fn;
  return btn;
}
function toolButton(label, name, fn) {
  const el = action('', name, fn, 'square');
  el.title = label;
  el.setAttribute('aria-label', label);
  return el;
}
function shown(el, value) {
  el.hidden = !value;
}
function msg(el, message) {
  el.textContent = message || '';
  shown(el, !!message);
}
let noticeTimer;
function toast(message) {
  msg($('toast'), message);
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => shown($('toast'), false), 3500);
}
async function api(url, options = {}) {
  const res = await fetch('/api/' + url, {
    ...options,
    headers: { 'X-PaperFlow': '1', ...options.headers },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok)
    throw new Error(typeof body.detail === 'string' ? body.detail : '操作失败，请检查输入内容。');
  return body;
}
function modal(title, body, buttons = [], onsubmit = null, wide = false) {
  const d = $('dialog');
  $('dialog-title').textContent = title;
  $('dialog-body').replaceChildren(body);
  $('dialog-actions').replaceChildren(...buttons);
  shown($('dialog-actions'), buttons.length > 0);
  msg($('dialog-error'), '');
  d.classList.toggle('wide', wide);
  $('dialog-form').onsubmit = async (e) => {
    e.preventDefault();
    if (!onsubmit) return;
    const submit = buttons.find((x) => x.type === 'submit');
    if (submit) submit.disabled = true;
    try {
      await onsubmit();
      d.close();
    } catch (error) {
      msg($('dialog-error'), error.message);
    } finally {
      if (submit) submit.disabled = false;
    }
  };
  if (!d.open) d.showModal();
}
function dialogButtons(label = '保存', danger = false) {
  const cancel = action('取消', '', () => $('dialog').close());
  const save = action(label, '', null, 'primary' + (danger ? ' danger' : ''));
  save.type = 'submit';
  return [cancel, save];
}
function readableBytes(size) {
  return size >= 1048576
    ? (size / 1048576).toFixed(2) + ' MB'
    : Math.max(1, Math.round(size / 1024)) + ' KB';
}
const modes = {
  latex: {
    name: 'LaTeX 源码',
    title: '源码翻译与排版',
    caption: '多文件项目 · 保留公式与引用',
    icon: 'code',
    drop: '拖拽 LaTeX 文件到这里，或',
    types: '支持 .tex、.zip、.tar.gz、.tar 格式，最大 100 MB',
    accept: '.tex,.ltx,.latex,.zip,.tar,.tar.gz,.tgz,.gz',
    start: '开始翻译',
  },
  pdf: {
    name: 'PDF 重排',
    title: '双栏 PDF 重排',
    caption: '双栏转单栏 · 图表与公式识别',
    icon: 'file',
    drop: '拖拽 PDF 文件到这里，或',
    types: '支持文字版与扫描版 PDF，最大 100 MB',
    accept: '.pdf',
    start: '识别并翻译',
  },
  formula: {
    name: '公式识别',
    title: '公式图片转 LaTeX',
    caption: '识别上下标、分式等数学结构',
    icon: 'sigma',
    drop: '拖拽公式图片到这里，或',
    types: '支持 PNG、JPG、WebP，每次识别一个公式',
    accept: '.png,.jpg,.jpeg,.webp',
    start: '识别公式',
  },
};
const state = {
  mode: 'latex',
  file: null,
  url: null,
  info: null,
  jobs: [],
  active: null,
  form: { glossary: '', main: '', ocr: false },
  busy: false,
  page: 'home',
};
const labels = {
  queued: '排队中',
  running: '处理中',
  cancelling: '停止中',
  cancelled: '已停止',
  failed: '失败',
  done: '已完成',
};
const engineNames = {
  hy7: '混元翻译 · 7B',
  hy: '混元翻译 · 1.8B',
  local: 'OPUS-MT · 轻量',
  api: '兼容 API',
  none: '仅重排',
};
const busyJob = (job) => ['queued', 'running', 'cancelling'].includes(job.state);
const endpoint = (job, file) => '/api/jobs/' + job.id + '/files/' + file;
let timer,
  sequence = 0;
decorate();
$('dismiss').onclick = () => $('dialog').close();
$('dialog').onclick = (e) => {
  if (e.target === $('dialog') && e.target.getBoundingClientRect().top > e.clientY) $('dialog').close();
};
function setFile(file) {
  if (state.url) {
    URL.revokeObjectURL(state.url);
    state.url = null;
  }
  if (file) {
    if (!file.size || file.size > 100 * 1024 * 1024) {
      msg($('form-error'), '请选择 100 MB 以内的非空文件。');
      return;
    }
    const name = file.name.toLowerCase();
    const found = Object.keys(modes).find((m) =>
      modes[m].accept.split(',').some((ext) => name.endsWith(ext)),
    );
    if (!found) {
      msg($('form-error'), '不支持这种文件格式，请选择 LaTeX 源码、PDF 或公式图片。');
      return;
    }
    if (found !== state.mode) setMode(found);
    $('arxiv').value = '';
    $('file-name').textContent = file.name;
    $('file-meta').textContent = readableBytes(file.size) + '  ·  点击重新选择';
    shown($('selection-preview'), found === 'formula');
    shown($('selection-icon'), found !== 'formula');
    if (found === 'formula') {
      state.url = URL.createObjectURL(file);
      $('selection-preview').src = state.url;
    }
  }
  state.file = file;
  $('file').value = '';
  shown($('empty-drop'), !file);
  shown($('selected'), !!file);
  msg($('form-error'), '');
}
function setMode(mode) {
  if (!modes[mode]) return;
  state.mode = mode;
  setFile(null);
  const data = modes[mode];
  $('arxiv').value = '';
  document
    .querySelectorAll('[data-mode]')
    .forEach((tab) => tab.setAttribute('aria-selected', String(tab.dataset.mode === mode)));
  $('file').accept = data.accept;
  $('drop-text').textContent = data.drop;
  $('drop-types').textContent = data.types;
  $('file-art').innerHTML = fileArt(mode);
  shown($('arxiv-section'), mode !== 'formula');
  shown($('pdf-section'), mode === 'pdf');
  shown($('source-paste'), mode === 'latex');
  shown($('paste-hint'), mode === 'formula');
  shown($('formula-settings'), mode === 'formula');
  shown($('normal-fields'), mode !== 'formula');
  updateForm();
}
function updateForm() {
  const viewOnly = $('language').value === 'none';
  $('engine').disabled = viewOnly;
  $('start').querySelector('span').textContent =
    viewOnly && state.mode !== 'formula' ? '开始重排' : modes[state.mode].start;
  const remoteModel = $('engine').selectedOptions[0]?.dataset.model;
  const external = remoteModel && state.mode !== 'formula' && !viewOnly;
  $('engine').title = $('engine').selectedOptions[0]?.textContent || '';
  msg(
    $('external'),
    external
      ? '本次会将待翻译的文字和相关术语发送到 ' +
          state.info.api.host +
          '，使用 ' +
          remoteModel +
          ' 翻译。'
      : '',
  );
  $('privacy').textContent = external
    ? '上传文件保存在本机，待翻译的文字将发送到已配置的 API。'
    : '使用本地模型时，文件和译文仅保存在这台设备上。';
  shown(
    $('custom-dot'),
    !!state.form.glossary || !!(state.mode === 'latex' ? state.form.main : state.form.ocr),
  );
}
function selectFile() {
  $('file').click();
}
$('drop').onclick = selectFile;
$('drop').onkeydown = (e) => {
  if (e.target === $('drop') && ['Enter', ' '].includes(e.key)) {
    e.preventDefault();
    selectFile();
  }
};
$('file').onchange = (e) => {
  if (e.target.files[0]) setFile(e.target.files[0]);
};
$('clear-file').onclick = (e) => {
  e.stopPropagation();
  setFile(null);
};
let sourceDraft = '',
  pastedFile = null;
function pasteSource(value) {
  const body = node('div', 'source-input');
  const prompt = node(
    'p',
    'hint',
    '可粘贴完整的 .tex 文件或正文片段。片段将自动补上 article 文档框架。多文件论文请上传压缩包。',
  );
  const input = node('textarea', 'input');
  input.id = 'source-body';
  input.setAttribute('aria-label', 'LaTeX 源码');
  input.spellcheck = false;
  input.placeholder =
    '\\section{Results}\nWe estimate the mean using $n$ samples.\n\\[\\bar{x}=\\frac{1}{n}\\sum_i x_i\\]';
  input.value = value || sourceDraft;
  body.append(prompt, input);
  modal(
    '粘贴 LaTeX 源码',
    body,
    dialogButtons('使用这份源码'),
    () => {
      let tex = input.value.trim();
      if (!tex) throw Error('请先粘贴 LaTeX 内容。');
      if (new Blob([tex]).size > 8 * 1024 * 1024) throw Error('单个 TeX 文件不能超过 8 MB。');
      const stripped = tex.replace(/(?<!\\)%[^\n]*/g, '');
      if (!/\\documentclass\b/.test(stripped)) {
        if (!/\\begin\s*\{document\}/.test(stripped))
          tex = '\\begin{document}\n' + tex + '\n\\end{document}';
        tex = '\\documentclass{article}\n\\usepackage{amsmath,amssymb,graphicx,booktabs}\n' + tex;
      } else if (!/\\begin\s*\{document\}/.test(stripped))
        throw Error('未找到文档正文，请检查 \\begin{document}。');
      sourceDraft = input.value;
      pastedFile = new File([tex + '\n'], 'main.tex', { type: 'application/x-tex' });
      setFile(pastedFile);
      state.form.main = '';
      updateForm();
      $('file-meta').textContent = readableBytes(state.file.size) + '  ·  点击编辑粘贴的源码';
    },
    true,
  );
  input.focus();
}
$('source-paste').onclick = (e) => {
  e.stopPropagation();
  pasteSource();
};
$('selected').onclick = (e) => {
  if (state.file && state.file === pastedFile && sourceDraft) {
    e.stopPropagation();
    pasteSource();
  }
};
$('arxiv').oninput = () => {
  if (state.file) setFile(null);
  msg($('form-error'), '');
};
$('engine').onchange = updateForm;
$('language').onchange = updateForm;
document.querySelectorAll('[data-mode]').forEach(
  (el) =>
    (el.onclick = () => {
      if (el.dataset.mode !== state.mode) setMode(el.dataset.mode);
    }),
);
$('drop').ondragover = (e) => {
  e.preventDefault();
  $('drop').classList.add('drag');
};
$('drop').ondragleave = () => $('drop').classList.remove('drag');
document.ondragover = (e) => e.preventDefault();
document.ondrop = (e) => {
  e.preventDefault();
  $('drop').classList.remove('drag');
  if (state.page === 'home' && !$('dialog').open && e.dataTransfer.files.length)
    setFile(e.dataTransfer.files[0]);
};
document.addEventListener('paste', (e) => {
  if (state.page !== 'home' || $('dialog').open) return;
  const item = Array.from(e.clipboardData.files).find((f) => f.type.startsWith('image/'));
  if (item) {
    e.preventDefault();
    setFile(item);
    return;
  }
  if (state.mode === 'latex' && !e.target.closest('input,textarea,[contenteditable]')) {
    const text = e.clipboardData.getData('text/plain');
    if (/\\(?:documentclass|section|subsection|begin|title)\b/.test(text)) {
      e.preventDefault();
      pasteSource(text);
    }
  }
});
function settings() {
  const body = node('div');
  const field = (label, id, type) => {
    const l = node('label', 'field-head', label);
    l.htmlFor = id;
    const inp = node(type, 'input');
    inp.id = id;
    inp.value = state.form[id];
    body.append(l, inp);
    return inp;
  };
  const glossary = field('术语表', 'glossary', 'textarea');
  glossary.placeholder = 'self-attention = 自注意力\nembedding = 嵌入表示';
  body.append(node('p', 'hint', '每行一个英文术语和中文译法，用等号分隔。最多 500 条。'));
  let main, ocr;
  if (state.mode === 'latex') {
    main = field('主文件路径（可选）', 'main', 'input');
    main.placeholder = '自动检测，例如 paper/main.tex';
    body.append(node('p', 'hint', '按压缩包内的相对路径填写，适用于包含多个主文件的项目。'));
  } else {
    const l = node('label', 'check');
    ocr = node('input');
    ocr.type = 'checkbox';
    ocr.checked = state.form.ocr;
    l.append(ocr, '强制对每一页进行文字 OCR');
    body.append(l, node('p', 'hint', '默认检测文字层，扫描页会自动识别。提取乱码时可启用此选项。'));
  }
  modal('术语表与高级设置', body, dialogButtons('应用设置'), () => {
    const value = glossary.value.trim();
    if (
      value
        .split('\n')
        .some((s) => s.trim() && !s.startsWith('#') && !/^\s*[^=→\t]+\s*(?:=>|=|→|\t)\s*\S+/.test(s))
    )
      throw Error('请按“英文术语 = 中文译法”填写。');
    state.form.glossary = value;
    if (main) state.form.main = main.value.trim();
    if (ocr) state.form.ocr = ocr.checked;
    updateForm();
  });
}
$('options').onclick = settings;
$('guide').onclick = () => {
  const body = node('div');
  for (const [h, p] of [
    [
      '有源码时，优先使用 LaTeX',
      '上传 .tex 或完整的 ZIP、tar.gz 项目，也可输入 arXiv 编号。程序保留作者、公式、引用键、表格结构与图片，再用 XeLaTeX 编译。',
    ],
    [
      '只有 PDF 时，使用 PDF 重排',
      '按页识别标题、正文、公式和图表，将双栏内容重组为单栏。扫描页自动进行 OCR。图表保留原图，部分含文字层的表格可查看识别数据。',
    ],
    [
      '配置翻译服务',
      '点击翻译模型旁的「配置 API」，填写兼容服务的地址、密钥和模型 ID。可先获取模型、测试连接。阅读器里的「换模型」可从原稿新建译文。',
    ],
    [
      '阅读图表',
      '流式阅读支持选中并复制常见 LaTeX 表格里的文字。宽表可横向滚动，点击插图或「放大表格」可缩放查看。',
    ],
    [
      '核对原文与公式',
      '进入阅读器可切换双语视图。点击公式查看或复制 LaTeX。PDF 中识别的公式可以校正，源码内的公式保持锁定。',
    ],
    [
      '下载与保存',
      '可下载 PDF、源码工程、离线阅读页与 Markdown。翻译和 OCR 都可能出错，请核对关键数值和结论。删除文库记录会同时删除该任务的输入副本和本地结果。',
    ],
  ])
    body.append(node('h3', '', h), node('p', '', p));
  modal('使用指南', body, [action('知道了', '', () => $('dialog').close(), 'primary')]);
};
$('system').onclick = async () => {
  const i = await api('info').catch(() => null);
  if (!i) {
    toast('无法连接本地服务');
    return;
  }
  const box = node('div');
  for (const [label, on, detail] of [
    ['XeLaTeX 隔离编译', i.compiler, '已安装'],
    ['PDF 版面识别', i.layout, 'DocLayout-YOLO'],
    ['公式检测与识别', i.math, 'Pix2Text'],
    ['本地精译', i.engines.hy || i.engines.hy7, i.gpu ? '混元翻译 · GPU' : '混元翻译 · CPU'],
    ['本地轻量翻译', i.engines.local, 'OPUS-MT'],
    ['自定义 API', i.engines.api, i.api_model],
  ]) {
    const line = node('div', 'info-row');
    line.append(node('strong', '', label), node('span', '', on ? detail : '未配置'));
    box.append(line);
  }
  box.append(
    node(
      'p',
      'hint',
      'PaperFlow v' +
        i.version +
        ' · 文档默认保存在本机 .paperflow/jobs 目录。支持 OpenAI 兼容的翻译服务。',
    ),
  );
  modal('运行环境', box, [action('配置 API', 'settings', () => configureApi(), 'primary')]);
};

async function submit(sample) {
  if (state.busy) return;
  const fd = new FormData();
  const mode = state.mode;
  if (sample) fd.append('example', mode);
  else if (state.file) fd.append('file', state.file);
  else if (mode !== 'formula' && $('arxiv').value.trim()) fd.append('arxiv', $('arxiv').value.trim());
  else {
    msg(
      $('form-error'),
      mode === 'latex'
        ? '请上传源码文件或输入 arXiv 链接，也可以先试用示例。'
        : '请先上传文件，也可以在下方选择示例。',
    );
    $('drop').focus();
    return;
  }
  fd.append('mode', mode);
  if (mode === 'formula' || $('language').value === 'none') fd.append('engine', 'none');
  else addEngine(fd, $('engine'));
  if (mode !== 'formula') fd.append('glossary', state.form.glossary);
  if (!sample && mode === 'pdf') {
    fd.append('pages', $('pages').value.trim());
    fd.append('ocr', state.form.ocr);
  }
  if (!sample && mode === 'latex') fd.append('main', state.form.main);
  state.busy = true;
  $('start').disabled = true;
  msg($('form-error'), '');
  try {
    const data = await api('jobs', { method: 'POST', body: fd });
    if (!sample) {
      setFile(null);
      $('arxiv').value = '';
    }
    location.hash = 'job/' + data.id;
  } catch (err) {
    msg($('form-error'), err.message);
  } finally {
    state.busy = false;
    $('start').disabled = false;
  }
}
$('importer').onsubmit = (e) => {
  e.preventDefault();
  submit(false);
};
$('sample').onclick = () => submit(true);
function samplePic(mode) {
  const el = node('span', 'sample-pic');
  const color = { latex: '#305fe2', pdf: '#d66d45', formula: '#845bd9' }[mode];
  let detail = '';
  if (mode === 'latex') {
    detail =
      '<text x="7" y="20" font-size="12" font-weight="bold" font-family="serif" fill="' +
      color +
      '">T<tspan dy="2.5" font-size="10">E</tspan><tspan dy="-2.5">X</tspan></text>';
    for (let j = 0; j < 6; j++)
      detail +=
        '<rect fill="' +
        (j === 0 ? color : '#b7c6e9') +
        '" x="' +
        (j === 2 || j === 3 ? 12 : 7) +
        '" y="' +
        (27 + j * 5) +
        '" width="' +
        [34, 41, 32, 21, 38, 23][j] +
        '" height="1.7" rx=".8"/>';
  } else if (mode === 'pdf') {
    detail =
      '<rect x="7" y="8" width="39" height="3" fill="#687b9b"/><rect x="7" y="15" width="23" height="1.7" fill="#a2b1c8"/>';
    for (let i = 0; i < 2; i++)
      for (let j = 0; j < 9; j++)
        if (i || j > 3)
          detail +=
            '<rect x="' +
            (7 + 22 * i) +
            '" y="' +
            (23 + j * 4) +
            '" width="' +
            (j % 3 === 2 ? 13 : 18) +
            '" height="1.4" fill="#b8c3d6"/>';
    detail +=
      '<path d="M7 35q4-11 8-6t10-6" fill="none" stroke="#ed8a64" stroke-width="1.7"/><path d="M7 34q5-8 8-2t10-3" fill="none" stroke="#7399e6"/>';
  } else {
    detail =
      '<text x="9" y="41" font-size="23" fill="' +
      color +
      '" font-family="serif" font-style="italic">∫</text><text x="20" y="37" font-size="12" fill="' +
      color +
      '" font-family="serif" font-style="italic">x² dx</text><path stroke="#bec8e1" fill="none" d="M7 21v-7h8m25 0h8v7m0 24v7h-8m-25 0H7v-7"/>';
  }
  el.innerHTML =
    '<svg viewBox="0 0 56 65"><rect fill="#fdfdff" width="56" height="65"/>' + detail + '</svg>';
  return el;
}
function jobChip(job) {
  const chip = node('span', 'file-chip ' + job.mode);
  chip.append(icon(modes[job.mode]?.icon || 'file', 22));
  return chip;
}
function jobName(job) {
  const result = node('div', 'job-desc');
  result.append(
    node('strong', '', job.title || job.name),
    node('small', '', (modes[job.mode]?.name || '文档') + ' · ' + (labels[job.state] || job.state)),
  );
  return result;
}
function renderRecent() {
  const recent = $('recent-list');
  recent.replaceChildren();
  const exists = state.jobs.length > 0;
  shown($('all-link'), exists);
  $('recents-title').textContent = exists ? '最近文档' : '示例文档';
  if (exists) {
    state.jobs.slice(0, 3).forEach((j) => {
      const card = node('a', 'job-card');
      card.href = '#job/' + j.id;
      card.append(jobChip(j), jobName(j));
      recent.append(card);
    });
  } else {
    for (const [mode, data] of Object.entries(modes)) {
      const card = node('button', 'sample-card');
      const info = node('div');
      info.append(node('strong', '', data.title), node('small', '', data.caption));
      card.append(samplePic(mode), info, icon('right'));
      card.onclick = () => {
        setMode(mode);
        submit(true);
      };
      recent.append(card);
    }
  }
}
function renderLibrary() {
  const list = $('history');
  list.replaceChildren();
  const keyword = $('search').value.toLowerCase().trim();
  const filter = $('filter').value;
  const jobs = state.jobs.filter(
    (j) =>
      (!filter || filter === j.mode) && (j.name + ' ' + (j.title || '')).toLowerCase().includes(keyword),
  );
  $('count').textContent = state.jobs.length || '';
  if (!jobs.length) {
    const empty = node('div', 'history-empty');
    empty.append(icon('book', 40));
    empty.append(node('p', '', state.jobs.length ? '没有符合条件的文档' : '处理过的文档会保存在这里'));
    const a = node('a', 'primary', '前往工作台');
    a.href = '#home';
    empty.append(a);
    list.append(empty);
    return;
  }
  for (const j of jobs) {
    const row = node('div', 'history-row');
    const a = node('a');
    a.href = '#job/' + j.id;
    const info = jobName(j);
    info.lastChild.textContent =
      (modes[j.mode]?.name || '文档') +
      ' · ' +
      (j.api_model || engineNames[j.engine] || '本地') +
      (j.stats ? ' · ' + j.stats.formulas + ' 处公式' : '');
    a.append(jobChip(j), info);
    const badge = node(
      'span',
      'badge ' + j.state,
      labels[j.state] + (busyJob(j) ? ' ' + j.progress + '%' : ''),
    );
    const date = new Date(j.created * 1000).toLocaleString('zh-CN', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
    const del = toolButton('删除文档', 'remove', () => confirmRemove(j));
    del.classList.add('remove');
    del.disabled = busyJob(j);
    row.append(a, badge, node('time', '', date), del);
    list.append(row);
  }
}
$('search').oninput = renderLibrary;
$('filter').onchange = renderLibrary;
function confirmRemove(j) {
  const body = node(
    'p',
    '',
    '将从这台设备删除「' + (j.title || j.name) + '」的任务副本、译稿和导出文件。此操作无法撤销。',
  );
  modal('删除这份文档？', body, dialogButtons('确认删除', true), async () => {
    await api('jobs/' + j.id, { method: 'DELETE' });
    state.jobs = state.jobs.filter((item) => item.id !== j.id);
    renderLibrary();
    toast('文档已删除');
  });
}
function switchPage(page) {
  state.page = page;
  for (const id of ['home', 'progress', 'library', 'workspace']) shown($(id), page === id);
  shown($('top'), page !== 'workspace');
  document.body.classList.toggle('reading', page === 'workspace');
  document
    .querySelectorAll('[data-nav]')
    .forEach((n) => n.classList.toggle('active', n.dataset.nav === page));
}
function paintProgress(job) {
  switchPage('progress');
  const busy = busyJob(job);
  $('process-icon').replaceChildren(icon(busy ? modes[job.mode]?.icon || 'file' : 'failure', 32));
  $('progress-title').textContent = busy
    ? job.revision
      ? '正在重新排版'
      : job.state === 'queued'
        ? '等待处理'
        : '正在处理文档'
    : job.state === 'cancelled'
      ? '任务已停止'
      : '未能完成处理';
  $('progress-name').textContent = job.name;
  $('pct').textContent = job.progress + '%';
  $('done-bar').style.width = job.progress + '%';
  $('step').textContent = job.message;
  shown($('cancel'), busy);
  $('cancel').disabled = job.state === 'cancelling';
  shown($('retry'), !busy);
  shown($('process-note'), busy);
  msg($('error-message'), job.error);
}
async function route() {
  const seq = ++sequence;
  clearTimeout(timer);
  if ($('dialog').open) $('dialog').close();
  if (window.Workspace) Workspace.leave();
  state.active = null;
  const hash = location.hash.slice(1);
  const id = hash.match(/^job\/([a-f0-9]{32})$/)?.[1];
  window.scrollTo(0, 0);
  document.title = 'PaperFlow · 论文翻译与重排';
  try {
    if (!id) {
      const page = hash === 'library' ? 'library' : 'home';
      switchPage(page);
      const refresh = async () => {
        const jobs = await api('jobs');
        if (seq !== sequence) return;
        state.jobs = jobs;
        if (page === 'library') renderLibrary();
        else renderRecent();
        if (jobs.some(busyJob)) timer = setTimeout(() => refresh().catch(handle), 1700);
      };
      await refresh();
      return;
    }
    const poll = async () => {
      const job = await api('jobs/' + id);
      if (seq !== sequence) return;
      state.active = job;
      if (job.state === 'done') {
        const doc = await api('jobs/' + id + '/files/document.json');
        if (seq !== sequence) return;
        switchPage('workspace');
        document.title = (job.title || job.name) + ' · PaperFlow';
        Workspace.open(job, doc);
        if (job.error) toast(job.error);
      } else {
        paintProgress(job);
        if (busyJob(job)) timer = setTimeout(() => poll().catch(handle), 850);
      }
    };
    await poll();
  } catch (err) {
    handle(err);
  }
  function handle(err) {
    if (seq !== sequence) return;
    if (id && err.message.includes('未找到')) location.hash = 'library';
    else {
      toast(err.message || '暂时无法连接服务');
      timer = setTimeout(route, 4000);
    }
  }
}
$('cancel').onclick = async () => {
  const j = state.active;
  if (!j) return;
  try {
    paintProgress(await api('jobs/' + j.id + '/cancel', { method: 'POST' }));
  } catch (error) {
    toast(error.message);
  }
};
$('retry').onclick = async () => {
  const j = state.active;
  if (!j) return;
  try {
    await api('jobs/' + j.id + '/retry', { method: 'POST' });
    route();
  } catch (error) {
    toast(error.message);
  }
};
async function boot() {
  setMode('latex');
  PaperReader.math($('mini-formula'), '\\int_0^1 x^2\\, dx = \\frac{1}{3}', true, {});
  try {
    const info = (state.info = await api('info'));
    $('server-state').lastElementChild.textContent = '本地运行';
    fillEngines($('engine'), info);
    if (!info.engines.hy7 && !info.engines.hy && !info.engines.local) $('language').value = 'none';
    updateForm();
  } catch {
    $('server-state').lastElementChild.textContent = '连接失败';
    $('server-state').classList.add('offline');
    msg($('form-error'), '无法连接本地服务，请启动服务后刷新页面。');
  }
  route();
}
window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', boot);
