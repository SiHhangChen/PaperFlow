'use strict';
window.Workspace = (() => {
  let job,
    doc,
    root,
    screen,
    mode = 'target',
    currentPanel = '',
    main,
    drawer,
    rail,
    panes,
    reader,
    readerScroll;
  let linked = true,
    fontSize = 17,
    spacing = 1.9,
    theme = 'paper';
  let menu = null,
    selected = null,
    focusAfter = null;
  let pairedFlow = false,
    landmarks = [];
  const assets = (name) => '/api/jobs/' + job.id + '/assets/' + encodeURIComponent(name);
  const filenames = {
    'translated.pdf': '译文 PDF',
    'bilingual.pdf': '双语对照 PDF',
    'original.pdf': '原文 PDF',
    'project.zip': 'LaTeX 工程包',
    'reader.html': '离线阅读页',
    'markdown.zip': 'Markdown 与图片',
    'paper.tex': '主文件 TeX',
    'paper.md': '正文 Markdown',
    'document.json': '结构化 JSON',
    'compile.log': '编译日志',
    'original.log': '原文编译日志',
  };
  filenames['formula.png'] = '排版公式 PNG';
  function leave() {
    document.querySelector('dialog.pf-lightbox[open]')?.close();
    closeMenu();
    if (root) root.replaceChildren();
    reader = null;
    readerScroll = null;
    panes = {};
    job = null;
    doc = null;
    selected = null;
  }
  function closeMenu() {
    if (menu) menu.remove();
    menu = null;
  }
  function popup(button, content) {
    const same = menu && menu.anchor === button;
    closeMenu();
    if (same) return;
    const r = button.getBoundingClientRect();
    menu = content;
    menu.anchor = button;
    menu.classList.add('ws-menu');
    root.append(menu);
    menu.style.right =
      Math.max(12, Math.min(innerWidth - r.right, innerWidth - menu.offsetWidth - 12)) + 'px';
    menu.style.top = Math.min(r.bottom + 9, innerHeight - menu.offsetHeight - 10) + 'px';
  }
  document.addEventListener('pointerdown', (e) => {
    if (menu && !menu.contains(e.target) && !menu.anchor.contains(e.target)) closeMenu();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeMenu();
      panes?.original?.stopCrop?.();
    }
  });
  matchMedia('(max-width: 850px)').addEventListener('change', (event) => {
    if (event.matches && job && screen !== 'formula' && currentPanel) {
      currentPanel = '';
      paintDrawer();
    }
  });
  function autoPanel() {
    return innerWidth > 1080 && doc.blocks.some((b) => ['title', 'heading', 'abstract'].includes(b.kind))
      ? 'toc'
      : '';
  }
  function downloads(event) {
    const panel = node('div', 'download-menu');
    for (const [file, name] of Object.entries(filenames)) {
      if (!job.files.includes(file)) continue;
      let label = name;
      if (file === 'bilingual.pdf' && !doc.translated) label = '原文与重排对照 PDF';
      if (file === 'translated.pdf' && !doc.translated)
        label = doc.mode === 'formula' ? '公式 PDF' : '排版 PDF';
      const a = node('a');
      a.href = endpoint(job, file) + '?download=true';
      a.download = file;
      a.append(
        icon(file.endsWith('.pdf') ? 'file' : file.endsWith('.zip') ? 'download' : 'code', 16),
        node('span', '', label),
      );
      a.addEventListener('click', () => setTimeout(closeMenu, 10));
      panel.append(a);
    }
    popup(event.currentTarget, panel);
  }
  function summary() {
    const content = node('div');
    const rows = [
      ['输入文件', job.name],
      ['处理方式', modes[doc.mode].name],
      ['翻译引擎', job.api_model || engineNames[job.engine] || '未翻译'],
      ['正文与标题', job.stats.translated + ' 个已译段落'],
      ['公式 / 图表', job.stats.formulas + ' / ' + job.stats.figures],
    ];
    if (doc.main) rows.push(['主文件', doc.main]);
    if (doc.metadata.files) rows.push(['源码文件', doc.metadata.files.length + ' 个']);
    if (doc.metadata.ocr_pages?.length)
      rows.push(['文字 OCR', '第 ' + doc.metadata.ocr_pages.join('、') + ' 页']);
    if (doc.metadata.resegmented) rows.push(['校验后重新分段', doc.metadata.resegmented + ' 处']);
    for (const [k, v] of rows) {
      const r = node('div', 'info-row');
      r.append(node('strong', '', k), node('span', '', v));
      content.append(r);
    }
    if (job.warnings.length) content.append(node('h3', '', '核对提示'));
    for (const warning of job.warnings) content.append(node('p', 'warning-text', warning));
    if (doc.mode === 'pdf')
      content.append(node('p', 'hint', '点击重排段落可定位原页。公式识别可能有误，建议对照截图核验。'));
    modal('文档信息', content, [action('关闭', '', () => $('dialog').close(), 'primary')]);
  }
  function open(meta, data) {
    job = meta;
    doc = data;
    root = $('workspace');
    root.replaceChildren();
    root.dataset.revision = job.revision;
    panes = {};
    const after = focusAfter && focusAfter.id === job.id ? focusAfter : null;
    focusAfter = null;
    const original = job.files.includes('original.pdf'),
      translated = job.files.includes('translated.pdf');
    screen =
      doc.mode === 'formula'
        ? 'formula'
        : after?.screen || (innerWidth < 850 || !original ? 'flow' : 'compare');
    pairedFlow = after?.pairedFlow ?? (doc.mode === 'pdf' || !translated);
    landmarks = buildLandmarks();
    if ((screen === 'compare' && !original) || (screen === 'pdf' && !translated)) screen = 'flow';
    mode = after?.mode || 'target';
    currentPanel = screen === 'flow' ? autoPanel() : '';
    const head = node('header', 'ws-header');
    const metaBlock = node('div', 'ws-meta');
    const back = toolButton('返回工作台', 'back', () => (location.hash = 'home'));
    const split = node('span', 'divider');
    const brand = node('img', 'ws-logo');
    brand.src = '/static/mark.svg';
    brand.alt = 'PaperFlow';
    const names = node('div', 'ws-ident');
    names.append(
      node('strong', '', job.title || job.name),
      node(
        'small',
        '',
        doc.mode === 'formula' ? 'LaTeX 公式' : job.name + ' · ' + job.stats.formulas + ' 处公式',
      ),
    );
    metaBlock.append(back, split, brand, names);
    const tabs = node('div', 'switcher ws-tabs');
    if (screen !== 'formula') {
      for (const [key, value, symbol] of [
        ['compare', doc.mode === 'pdf' ? '原文对照' : '原译对照', 'split'],
        ['flow', '流式阅读', 'book'],
        ['pdf', '排版 PDF', 'file'],
      ]) {
        if ((key === 'compare' && !original) || (key === 'pdf' && !translated)) continue;
        const btn = action(value, symbol, () => switchView(key), '');
        btn.dataset.tab = key;
        tabs.append(btn);
      }
    }
    const end = node('div', 'ws-end');
    const details = action(
      job.warnings.length ? '核对提示' : '文档信息',
      job.warnings.length ? 'failure' : 'help',
      summary,
      'ghost',
    );
    if (job.warnings.length) details.classList.add('has-warnings');
    details.title = '文档信息';
    const download = action('下载', 'download', downloads, 'primary');
    download.append(icon('down', 14));
    end.append(details, download);
    head.append(metaBlock, tabs, end);
    root.append(head);
    if (screen === 'formula') {
      soloFormula();
      return;
    }
    main = node('div', 'ws-main');
    rail = node('aside', 'ws-rail');
    drawer = node('aside', 'ws-drawer');
    for (const [key, text, name] of [
      ['toc', '目录', 'toc'],
      ['math', '公式', 'sigma'],
      ['figures', '图表', 'image'],
    ]) {
      const btn = action(
        text,
        name,
        () => {
          currentPanel = currentPanel === key ? '' : key;
          paintDrawer();
        },
        'rail-btn',
      );
      btn.dataset.panel = key;
      rail.append(btn);
    }
    if (doc.blocks.some((b) => b.note)) {
      const btn = action(
        '待核对',
        'failure',
        () => {
          currentPanel = currentPanel === 'issues' ? '' : 'issues';
          paintDrawer();
        },
        'rail-btn',
      );
      btn.dataset.panel = 'issues';
      rail.append(btn);
    }
    const changeModel = action('换模型', 'chip', () => chooseTranslation(job), 'rail-btn');
    changeModel.id = 'change-model';
    changeModel.title = '换模型重译或配置 API';
    rail.append(changeModel);
    const layout = node('div', 'ws-layout');
    layout.append(rail, drawer, main);
    root.append(layout);
    switchView(screen, true);
    if (after)
      requestAnimationFrame(() => {
        if (after.page && panes.original) panes.original.goToPage(after.page);
        else if (after.index != null) jump(after.index);
      });
  }
  function paintDrawer() {
    drawer.replaceChildren();
    rail
      .querySelectorAll('button')
      .forEach((el) => el.classList.toggle('active', el.dataset.panel === currentPanel));
    shown(drawer, !!currentPanel);
    if (!currentPanel) return;
    const top = node('div', 'drawer-head');
    top.append(
      node(
        'strong',
        '',
        { toc: '文档目录', math: '公式索引', figures: '图表索引', issues: '待核对段落' }[currentPanel],
      ),
      toolButton('收起侧栏', 'x', () => {
        currentPanel = '';
        paintDrawer();
      }),
    );
    const content = node('div', 'drawer-content');
    const choose = (i, k) => {
      if (innerWidth < 1000) {
        currentPanel = '';
        paintDrawer();
      }
      jump(i, k);
    };
    let count = 0;
    const mediaCounts = { figure: 0, table: 0 };
    const where = (b) =>
      b.page ? '第 ' + b.page + ' 页' : (b.file || '').split('/').pop() + ' · ' + b.line;
    doc.blocks.forEach((b, i) => {
      if (currentPanel === 'math') {
        const mathEntry = (tex, key, crop) => {
          count++;
          const btn = node('button', 'idx formula-idx');
          const label = node('div');
          label.append(node('span', '', '公式 ' + count), node('span', '', where(b)));
          const preview = node('div', 'formula-preview');
          PaperReader.math(preview, tex, false, doc.macros, crop && assets(crop));
          btn.append(label, preview);
          btn.onclick = () => choose(i, key);
          content.append(btn);
        };
        if (b.kind === 'formula') mathEntry(b.target || b.source, null, b.image);
        b.tokens.forEach((t, k) => {
          if (t.kind === 'math') mathEntry(t.text, k, t.image);
        });
      } else if (currentPanel === 'figures' && ['figure', 'table'].includes(b.kind)) {
        count++;
        const btn = node('button', 'idx picture-idx');
        const page = b.page || doc.metadata?.locations?.original?.[i]?.[0];
        const position = page ? '原文第 ' + page + ' 页' : where(b);
        const label = (b.kind === 'table' ? '表格 ' : '插图 ') + ++mediaCounts[b.kind];
        btn.append(node('span', '', label + ' · ' + position));
        btn.dataset.index = i;
        btn.title = label + ' · ' + where(b);
        if (b.image) {
          const img = node('img');
          img.src = assets(b.image);
          img.alt = '图表预览';
          img.loading = 'lazy';
          btn.append(img);
        } else if (b.table) {
          const sample = b.table.rows[0].cells
            .map((c) => c.parts.map((p) => p.label ?? p.value).join(''))
            .filter(Boolean)
            .join(' · ');
          btn.append(
            node(
              'span',
              'table-preview',
              sample || b.table.rows.length + ' 行 · ' + b.table.columns + ' 列',
            ),
          );
        }
        btn.onclick = () => choose(i);
        content.append(btn);
      } else if (
        (currentPanel === 'toc' && ['title', 'heading', 'abstract'].includes(b.kind)) ||
        (currentPanel === 'issues' && b.note)
      ) {
        if (currentPanel === 'toc' && b.kind === 'abstract' && doc.blocks[i - 1]?.kind === 'abstract')
          return;
        const label = b.kind === 'abstract' && currentPanel === 'toc' ? '摘要' : PaperReader.plain(b);
        const btn = node('button', 'idx toc-idx level-' + (b.level || 1), label);
        btn.title = label;
        btn.onclick = () => choose(i);
        btn.dataset.index = i;
        count++;
        content.append(btn);
      }
    });
    if (!count) content.append(node('p', 'empty-info', '本篇文档暂无相关内容。'));
    drawer.append(top, content);
  }
  function switchView(view, initial = false) {
    if (!initial && view === screen) return;
    closeMenu();
    screen = view;
    if (!initial && view === 'flow' && !currentPanel) currentPanel = autoPanel();
    if (!initial && view !== 'flow') currentPanel = '';
    root
      .querySelectorAll('[data-tab]')
      .forEach((el) => el.classList.toggle('active', el.dataset.tab === screen));
    panes = {};
    reader = null;
    readerScroll = null;
    main.replaceChildren();
    main.dataset.view = screen;
    if (screen === 'compare') {
      main.append(pdfPane('original'));
      if (!pairedFlow && job.output_pages) main.append(pdfPane('translated'));
      else main.append(flowPane());
    } else if (screen === 'pdf') main.append(pdfPane('translated'));
    else main.append(flowPane());
    paintDrawer();
  }
  function position(which, index) {
    const b = doc.blocks[index];
    if (which === 'original' && b.page && b.bbox.length === 4) return [b.page, ...b.bbox];
    return doc.metadata.locations?.[which]?.[index];
  }
  function positions(which, index) {
    const point = position(which, index);
    return point ? [point, ...(which === 'original' ? doc.blocks[index].continuations || [] : [])] : [];
  }
  function buildLandmarks() {
    let { original, translated } = doc.metadata.locations || {};
    if (doc.mode === 'pdf' && doc.metadata.selected_pages?.length === doc.pages) {
      original = doc.blocks.map((b) => [b.page, ...b.bbox]);
    }
    if (!original || !translated || !doc.pages || !job.output_pages) return [];
    const values = [];
    doc.blocks.forEach((b, i) => {
      if (
        !['heading', 'title', 'paragraph', 'abstract'].includes(b.kind) ||
        !original[i] ||
        !translated[i]
      )
        return;
      const a = original[i][0] - 1 + original[i][2],
        t = translated[i][0] - 1 + translated[i][2];
      if (Math.abs(a / doc.pages - t / job.output_pages) < 0.18) values.push([a, t]);
    });
    const points = [[0, 0]];
    for (const [a, t] of values.sort((x, y) => x[0] - y[0])) {
      const [prevA, prevT] = points.at(-1);
      if (a > prevA + 0.02 && t > prevT + 0.02) points.push([a, t]);
    }
    points.push([doc.pages, job.output_pages]);
    return points;
  }
  function syncPages(p, other, src, leaf) {
    const el = p.scroller,
      out = other.scroller;
    const limit = el.scrollHeight - el.clientHeight,
      otherLimit = out.scrollHeight - out.clientHeight;
    if (limit <= 0 || otherLimit <= 0) return;
    const ratio = el.scrollTop / limit;
    let to = ratio * otherLimit;
    if (landmarks.length > 2 && leaf && ratio > 0 && ratio < 1) {
      const x = src ? 0 : 1,
        y = 1 - x;
      const at =
        +leaf.dataset.n -
        1 +
        (el.scrollTop + 0.4 * el.clientHeight - leaf.offsetTop) / leaf.offsetHeight;
      const end = landmarks.findIndex((v) => v[x] >= at);
      if (end > 0) {
        const a = landmarks[end - 1],
          b = landmarks[end];
        const mapped = a[y] + ((at - a[x]) / (b[x] - a[x])) * (b[y] - a[y]);
        const target = other.leaves.get(1 + Math.floor(mapped));
        if (target) {
          const aligned = target.offsetTop + (mapped % 1) * target.offsetHeight - 0.4 * out.clientHeight;
          // Approach both ends smoothly even when source and target page counts differ.
          const weight = Math.min(1, ratio * 18, (1 - ratio) * 18);
          to += (aligned - to) * weight;
        }
      }
    }
    scrollPane(other, to);
  }
  function scrollPane(p, to) {
    p.scroller.scrollTop = to;
    p.syncedTop = p.scroller.scrollTop;
  }
  function jump(index, key) {
    const b = doc.blocks[index];
    if (!reader) {
      if (
        screen === 'compare' &&
        (key != null || b.kind === 'formula' || !position('original', index))
      ) {
        pairedFlow = true;
        switchView(screen, true);
      } else if (position('translated', index) || (panes.original && position('original', index))) {
        locate(index);
        for (const n of drawer.querySelectorAll('.toc-idx'))
          n.classList.toggle('active', +n.dataset.index === index);
        return;
      } else switchView('flow');
    }
    const el = $('block-' + index);
    if (!el) return;
    if (selected) selected.classList.remove('focused');
    selected = el;
    el.classList.add('focused');
    el.scrollIntoView({
      block: el.offsetHeight > readerScroll.clientHeight * 0.9 ? 'start' : 'center',
      behavior: 'instant',
    });
    if (key != null) el.querySelector('[data-token="' + key + '"]')?.focus({ preventScroll: true });
    if (panes.original) locate(index);
    for (const n of drawer.querySelectorAll('.toc-idx'))
      n.classList.toggle('active', +n.dataset.index === index);
  }
  function locate(index, from = '') {
    if (!Object.keys(panes).length) return;
    const el = $('block-' + index);
    if (selected) selected.classList.remove('focused');
    if (el) {
      selected = el;
      el.classList.add('focused');
      if (from) el.scrollIntoView({ block: 'center', behavior: 'instant' });
    }
    for (const [which, p] of Object.entries(panes)) {
      p.paper.querySelectorAll('.bounding').forEach((n) => n.remove());
      positions(which, index).forEach(([page, x, y, x2, y2], count) => {
        const leaf = p.leaves.get(page);
        if (!leaf) return;
        const outline = node('span', 'bounding');
        Object.assign(outline.style, {
          left: x * 100 + '%',
          top: y * 100 + '%',
          width: (x2 - x) * 100 + '%',
          height: (y2 - y) * 100 + '%',
        });
        leaf.append(outline);
        if (which !== from && !count)
          scrollPane(
            p,
            leaf.offsetTop + leaf.offsetHeight * (y + y2) * 0.5 - p.scroller.clientHeight * 0.4,
          );
      });
    }
  }
  function matchBlock(which, n, leaf, e) {
    const box = leaf.getBoundingClientRect(),
      x = (e.clientX - box.left) / box.width,
      y = (e.clientY - box.top) / box.height;
    let best = null,
      area = Infinity;
    doc.blocks.forEach((b, i) => {
      for (const [pg, l, t, r, d] of positions(which, i)) {
        if (
          pg === n &&
          l - 0.004 <= x &&
          x <= r + 0.004 &&
          t - 0.004 <= y &&
          y <= d + 0.004 &&
          (r - l) * (d - t) < area
        ) {
          best = i;
          area = (r - l) * (d - t);
        }
      }
    });
    if (best !== null) locate(best, which);
  }
  function pairToggle() {
    return action(
      pairedFlow ? '看 PDF' : '看段落',
      pairedFlow ? 'file' : 'book',
      () => {
        const first = panes.original.scroller,
          top = first.scrollTop / Math.max(1, first.scrollHeight);
        pairedFlow = !pairedFlow;
        switchView('compare', true);
        panes.original.scroller.scrollTop = top * panes.original.scroller.scrollHeight;
      },
      'pair-toggle',
    );
  }
  function cropTool(p, pane) {
    let active = false,
      drag;
    const hint = node('div', 'crop-hint', '拖动框选一个公式，避开右侧编号');
    const button = action('框选公式', 'crop', () => setActive(!active), 'crop-tool');
    button.title = '框选公式';
    button.setAttribute('aria-label', '框选公式');
    function setActive(on) {
      active = on;
      hint.hidden = false;
      if (drag) drag.overlay.remove();
      drag = null;
      p.paper.classList.toggle('cropping', on);
      button.setAttribute('aria-pressed', String(on));
      button.querySelector('span').textContent = on ? '取消框选' : '框选公式';
      if (on) pane.append(hint);
      else hint.remove();
    }
    p.stopCrop = () => setActive(false);
    function relative(e, box) {
      const unit = (v) => Math.max(0, Math.min(1, v));
      return [unit((e.clientX - box.left) / box.width), unit((e.clientY - box.top) / box.height)];
    }
    p.paper.addEventListener('pointerdown', (e) => {
      const leaf = e.target.closest('.pdf-page.loaded');
      if (!active || !leaf || e.button !== 0 || drag) return;
      e.preventDefault();
      const box = leaf.getBoundingClientRect(),
        start = relative(e, box),
        overlay = node('span', 'crop-box');
      drag = { leaf, box, start, overlay, pointer: e.pointerId };
      leaf.append(overlay);
      leaf.setPointerCapture(e.pointerId);
      hint.hidden = true;
    });
    function draw(e) {
      if (!drag || e.pointerId !== drag.pointer) return;
      const [a, b] = drag.start,
        [c, d] = relative(e, drag.box);
      const x0 = Math.min(a, c),
        y0 = Math.min(b, d),
        x1 = Math.max(a, c),
        y1 = Math.max(b, d);
      Object.assign(drag.overlay.style, {
        left: x0 * 100 + '%',
        top: y0 * 100 + '%',
        width: (x1 - x0) * 100 + '%',
        height: (y1 - y0) * 100 + '%',
      });
      return { x0, y0, x1, y1, page: +drag.leaf.dataset.n };
    }
    p.paper.addEventListener('pointermove', draw);
    p.paper.addEventListener('pointercancel', () => setActive(false));
    p.paper.addEventListener('pointerup', (e) => {
      const region = draw(e);
      if (!region) return;
      const { leaf, box } = drag,
        { x0, y0, x1, y1 } = region;
      hint.hidden = false;
      drag.overlay.remove();
      drag = null;
      if ((x1 - x0) * box.width < 10 || (y1 - y0) * box.height < 6) {
        toast('区域太小，请拖动框选完整的公式');
        return;
      }
      setActive(false);
      const image = leaf.querySelector('img'),
        preview = node('canvas', 'crop-preview');
      preview.width = Math.ceil((x1 - x0) * image.naturalWidth);
      preview.height = Math.ceil((y1 - y0) * image.naturalHeight);
      preview
        .getContext('2d')
        .drawImage(
          image,
          x0 * image.naturalWidth,
          y0 * image.naturalHeight,
          preview.width,
          preview.height,
          0,
          0,
          preview.width,
          preview.height,
        );
      const body = node('div', 'crop-panel');
      body.append(
        preview,
        node('p', 'hint', '将从原始 PDF 截取高清选区，单独识别并保存到文库。当前论文保持原样。'),
      );
      modal('第 ' + region.page + ' 页 · 公式选区', body, dialogButtons('识别此公式'), async () => {
        const created = await api('jobs/' + job.id + '/formulas', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(region),
        });
        location.hash = 'job/' + created.id;
      });
    });
    return button;
  }
  function pdfPane(which) {
    const src = which === 'original';
    const pages =
      src && doc.metadata.selected_pages
        ? doc.metadata.selected_pages
        : Array.from({ length: src ? doc.pages : job.output_pages }, (_, i) => i + 1);
    const pane = node('section', 'ws-pane pdf-pane');
    const header = node('div', 'pane-tools');
    const label = node(
      'strong',
      'pane-label',
      src ? '原文 PDF' : doc.translated ? '译文 PDF' : '重排 PDF',
    );
    header.append(label);
    if (!src && screen === 'compare') header.append(pairToggle());
    const nav = node('div', 'pdf-nav');
    const scroller = node('div', 'pdf-scroll'),
      paper = node('div', 'pdf-roll');
    scroller.tabIndex = 0;
    const p = (panes[which] = { scroller, paper, leaves: new Map(), index: 0 });
    if (src) header.append(cropTool(p, pane));
    const number = node('input', 'page-number');
    number.type = 'text';
    number.inputMode = 'numeric';
    number.value = pages[0];
    number.setAttribute('aria-label', '跳转到页码');
    const prev = toolButton('上一页', 'left', () => go(p.index - 1)),
      next = toolButton('下一页', 'right', () => go(p.index + 1));
    const indicator = node('span', 'total-pages', ' / ' + (src ? doc.pages : job.output_pages));
    function show(n) {
      p.index = n;
      if (document.activeElement !== number) number.value = pages[n];
      prev.disabled = n === 0;
      next.disabled = n >= pages.length - 1;
    }
    function go(n) {
      if (n < 0 || n >= pages.length) {
        number.value = pages[p.index];
        return;
      }
      show(n);
      scroller.scrollTop = p.leaves.get(pages[n]).offsetTop - 14;
      if (src && reader && doc.mode === 'pdf') {
        const first = doc.blocks.findIndex((b) => b.page === pages[n]);
        if (first >= 0) $('block-' + first)?.scrollIntoView({ block: 'start' });
      }
    }
    p.goToPage = (n) => go(pages.indexOf(n));
    number.onkeydown = (e) => {
      if (e.key === 'Enter') {
        number.blur();
      }
    };
    number.onblur = () => go(pages.indexOf(+number.value));
    nav.append(prev, number, indicator, next);
    header.append(nav);
    const actions = node('div', 'toolset');
    let scale = 100;
    const zoom = node('button', 'zoom', '100%');
    zoom.title = '恢复默认缩放';
    const change = (delta) => {
      scale = delta === 0 ? 100 : Math.max(50, Math.min(240, scale + delta));
      const ratio = scroller.scrollTop / Math.max(1, scroller.scrollHeight);
      paper.style.width = scale + '%';
      paper.style.maxWidth = 10.5 * scale + 'px';
      zoom.textContent = scale + '%';
      scroller.scrollTop = ratio * scroller.scrollHeight;
    };
    zoom.onclick = () => change(0);
    actions.append(
      toolButton('缩小', 'minus', () => change(-10)),
      zoom,
      toolButton('放大', 'plus', () => change(10)),
    );
    header.append(actions);
    for (const n of pages) {
      const leaf = node('div', 'pdf-page');
      leaf.dataset.n = n;
      const pic = node('img');
      pic.alt = (src ? '原文' : '排版') + '第 ' + n + ' 页';
      pic.decoding = 'async';
      pic.loading = 'lazy';
      pic.src = '/api/jobs/' + job.id + '/pages/' + which + '/' + n + '?width=1540&v=' + job.revision;
      pic.onload = () => {
        leaf.style.aspectRatio = pic.naturalWidth + '/' + pic.naturalHeight;
        leaf.classList.add('loaded');
      };
      pic.onerror = () => leaf.classList.add('unavailable');
      if (screen === 'compare' && (doc.metadata.locations?.[which] || (src && doc.mode === 'pdf'))) {
        leaf.classList.add('locatable');
        leaf.onclick = (e) => {
          if (!$('dialog').open && !paper.classList.contains('cropping')) matchBlock(which, n, leaf, e);
        };
        pic.draggable = false;
        pic.title = '点选原文或译文中的段落可对照定位';
      }
      leaf.append(pic);
      paper.append(leaf);
      p.leaves.set(n, leaf);
    }
    scroller.append(paper);
    pane.append(header, scroller);
    show(0);
    scroller.addEventListener(
      'scroll',
      () => {
        if (p.frame) return;
        p.frame = requestAnimationFrame(() => {
          p.frame = null;
          const y = scroller.scrollTop + scroller.clientHeight * 0.4;
          let n = 0;
          for (const leaf of p.leaves.values()) {
            if (leaf.offsetTop + leaf.offsetHeight >= y) break;
            n++;
          }
          show(Math.min(n, pages.length - 1));
          if (p.syncedTop === scroller.scrollTop) {
            p.syncedTop = null;
            return;
          }
          p.syncedTop = null;
          const other = panes[src ? 'translated' : 'original'];
          if (other && linked) syncPages(p, other, src, p.leaves.get(pages[p.index]));
        });
      },
      { passive: true },
    );
    if (src && !pairedFlow && screen === 'compare' && job.output_pages) {
      const button = action(
        '同步滚动',
        'split',
        () => {
          linked = !linked;
          button.classList.toggle('active', linked);
        },
        'ghost sync-toggle',
      );
      button.classList.toggle('active', linked);
      label.after(button);
    }
    return pane;
  }

  function drawReader() {
    const y = readerScroll.scrollTop / Math.max(1, readerScroll.scrollHeight);
    PaperReader.draw(reader, doc, {
      mode,
      asset: assets,
      onMath: showMath,
      onReference: jump,
      onEdit: editText,
      onLocate: locate,
    });
    readerScroll.scrollTop = y * readerScroll.scrollHeight;
    applyStyle();
  }
  function applyStyle() {
    readerScroll.dataset.theme = theme;
    reader.style.setProperty('--pf-size', fontSize + 'px');
    reader.style.setProperty('--pf-line', spacing);
  }
  function typeMenu(event) {
    const panel = node('div', 'type-menu');
    const controls = (title, init, min, max, step, fn) => {
      const row = node('div', 'type-row');
      let value = init;
      const label = node('span', '', value);
      const adjust = (dir) => {
        value = +Math.min(max, Math.max(min, value + dir * step)).toFixed(1);
        label.textContent = value;
        fn(value);
        applyStyle();
      };
      row.append(
        node('b', '', title),
        toolButton('减小' + title, 'minus', () => adjust(-1)),
        label,
        toolButton('增大' + title, 'plus', () => adjust(1)),
      );
      panel.append(row);
    };
    controls('字号', fontSize, 13, 28, 1, (v) => (fontSize = v));
    controls('行距', spacing, 1.4, 2.6, 0.1, (v) => (spacing = v));
    const colors = node('div', 'type-row');
    colors.append(node('b', '', '背景'));
    for (const [value, label] of [
      ['paper', '白纸'],
      ['warm', '米黄'],
      ['night', '夜间'],
    ]) {
      const btn = action(
        '',
        '',
        () => {
          theme = value;
          for (const c of colors.querySelectorAll('button')) c.classList.toggle('active', c === btn);
          applyStyle();
        },
        'dot ' + value,
      );
      btn.title = label;
      btn.setAttribute('aria-label', label);
      btn.classList.toggle('active', theme === value);
      colors.append(btn);
    }
    panel.append(colors);
    popup(event.currentTarget, panel);
  }
  function flowPane() {
    const box = node('section', 'ws-pane flow-pane'),
      head = node('div', 'pane-tools');
    head.append(node('strong', 'pane-label', doc.mode === 'pdf' ? '重排阅读' : '流式阅读'));
    if (screen === 'compare' && job.output_pages) head.append(pairToggle());
    const change = node('div', 'switcher langs');
    for (const [value, title] of [
      ['source', '原文'],
      ['target', '译文'],
      ['both', '双语'],
    ]) {
      const btn = action(
        title,
        '',
        () => {
          mode = value;
          change.querySelectorAll('button').forEach((n) => n.classList.toggle('active', n === btn));
          drawReader();
        },
        '',
      );
      btn.classList.toggle('active', value === mode);
      change.append(btn);
    }
    if (doc.translated) head.append(change);
    else head.append(node('span', 'spacer'));
    const type = action('Aa', '', typeMenu, 'font-toggle');
    type.title = '字号、行距和背景';
    head.append(type);
    readerScroll = node('div', 'paper-scroll');
    readerScroll.tabIndex = 0;
    reader = node('article', 'pf-paper');
    readerScroll.append(reader);
    box.append(head, readerScroll);
    drawReader();
    return box;
  }
  async function save(index, text, token = null) {
    await api('jobs/' + job.id, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ revision: job.revision, changes: [{ index, token, text }] }),
    });
    focusAfter = { id: job.id, index, screen, mode, pairedFlow };
    setTimeout(() => route(), 0);
  }
  function editText(i) {
    const b = doc.blocks[i],
      body = node('div', 'correction');
    body.append(node('h3', '', '原文'), node('div', 'original-para', PaperReader.plain(b, true)));
    const input = node('textarea', 'input');
    input.value = b.target || b.source;
    input.rows = 7;
    input.spellcheck = false;
    input.setAttribute('aria-label', '校对译文');
    body.append(node('h3', '', doc.translated ? '译文' : '校对结果'), input);
    if (b.tokens.length) {
      body.append(node('p', 'hint', '按原顺序保留 ⟦数字⟧ 标记，排版时会恢复对应内容。'));
      const tags = node('div', 'token-list');
      b.tokens.forEach((t, k) => {
        const value = t.kind === 'space' ? '不换行空格' : t.text || t.raw;
        const el = node('code', '', '⟦' + k + '⟧  ' + value);
        el.title = t.raw;
        tags.append(el);
      });
      body.append(tags);
    }
    modal(
      doc.translated ? '校对译文' : '校对原文',
      body,
      dialogButtons('保存并重新排版'),
      () => save(i, input.value),
      true,
    );
  }
  async function copyTex(input, button) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(input.value);
      else {
        input.focus();
        input.select();
        if (!document.execCommand('copy')) throw Error();
      }
      const span = button.querySelector('span'),
        previous = span.textContent;
      span.textContent = '已复制';
      setTimeout(() => (span.textContent = previous), 1500);
    } catch {
      input.select();
      msg($('dialog-error'), '请使用 Ctrl+C 复制已选中的代码。');
    }
  }
  function mathEditor(i, key, solo = false) {
    const b = doc.blocks[i],
      t = key == null ? b : b.tokens[key];
    const code = key == null ? b.target || b.source : t.text;
    const editable = doc.mode !== 'latex';
    const body = node('div', 'math-editor');
    if (t.image) {
      const segment = node('div', 'image-segment');
      const original = node('img', 'formula-img');
      original.src = assets(t.image);
      original.alt = '公式原图';
      const wrap = node('div', 'formula-img-wrap');
      wrap.append(original);
      segment.append(node('h3', '', '原图'), wrap);
      body.append(segment);
    }
    const render = node('div', 'render-segment'),
      preview = node('div', 'math-preview');
    render.append(node('h3', '', '排版预览'), preview);
    body.append(render);
    const editArea = node('div', 'code-segment');
    const input = node('textarea', 'input latex-input');
    input.rows = 4;
    input.value = code;
    input.spellcheck = false;
    input.readOnly = !editable;
    input.setAttribute('aria-label', 'LaTeX 公式代码');
    const top = node('div', 'code-head');
    const copy = action('复制 LaTeX', 'copy', () => copyTex(input, copy), 'link small');
    top.append(node('h3', '', 'LaTeX'), copy);
    editArea.append(top, input);
    const feedback = node('p', 'hint');
    editArea.append(feedback);
    const update = () => {
      const ok = PaperReader.math(preview, input.value, true, doc.macros);
      feedback.textContent = !ok
        ? '当前内容无法预览，请检查公式语法。'
        : editable
          ? '只输入公式主体，无需添加 $ 或环境分隔符。'
          : '公式来自 LaTeX 源码，已锁定。下载源码工程后可直接修改。';
      feedback.classList.toggle('invalid', !ok);
      return ok;
    };
    input.oninput = update;
    update();
    body.append(editArea);
    const commit = async () => {
      if (!update()) throw Error('请先修正公式语法。');
      if (input.value.trim() !== code.trim()) await save(i, input.value, key);
    };
    if (solo) {
      const row = node('div', 'actions');
      const restore = action('恢复原结果', '', () => {
        input.value = b.source;
        update();
      });
      const button = action(
        '保存并排版',
        'check',
        async () => {
          try {
            button.disabled = true;
            await commit();
            toast('已提交校对');
          } catch (e) {
            toast(e.message);
          } finally {
            button.disabled = false;
          }
        },
        'primary',
      );
      row.append(restore, button);
      editArea.append(row);
      return body;
    }
    modal(
      key == null ? '独立公式' : '行内公式',
      body,
      editable
        ? dialogButtons('保存并重新排版')
        : [action('关闭', '', () => $('dialog').close(), 'secondary')],
      commit,
      true,
    );
  }
  function showMath(i, k) {
    mathEditor(i, k);
  }
  function soloFormula() {
    const shell = node('div', 'solo-scroll'),
      wrap = node('div', 'shell solo');
    const head = node('div', 'section-head');
    head.append(node('h1', '', '公式识别'));
    if (job.parent) {
      const from = node('a', 'link small paper-origin', '返回第 ' + job.parent.page + ' 页原文');
      from.href = '#job/' + job.parent.id;
      from.title = job.parent.name;
      from.onclick = () => {
        focusAfter = { id: job.parent.id, screen: 'compare', page: job.parent.page };
      };
      head.append(from);
    }
    const more = action(
      '识别下一张',
      'plus',
      () => {
        setMode('formula');
        location.hash = 'home';
      },
      'secondary',
    );
    head.append(more);
    wrap.append(head);
    const panel = node('section', 'panel');
    panel.append(mathEditor(0, null, true));
    wrap.append(panel);
    wrap.append(
      node('p', 'solo-note', '请对照原图核对符号和上下标。校正后可复制 LaTeX 或下载排版后的 PDF。'),
    );
    shell.append(wrap);
    root.append(shell);
  }
  return { open, leave };
})();
