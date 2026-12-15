/* Shared by the web reader and the self-contained offline export. */
window.PaperReader = (() => {
  const $el = (tag, cls = '', value) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (value != null) el.textContent = value;
    return el;
  };
  function math(el, tex, display, macros, fallback) {
    try {
      if (!tex.trim()) throw new Error('empty');
      katex.render(tex, el, {
        displayMode: display,
        output: 'htmlAndMathml',
        throwOnError: true,
        strict: 'ignore',
        trust: false,
        maxSize: 12,
        maxExpand: 500,
        macros: { ...macros },
      });
      return true;
    } catch {
      el.replaceChildren();
      if (fallback) {
        const img = $el('img', 'pf-math-crop');
        img.src = fallback;
        img.alt = tex || '原始公式';
        el.append(img);
      } else {
        el.append($el('code', 'pf-raw', tex || '未识别出公式'));
      }
      return false;
    }
  }
  function plain(block, source = false) {
    return (source ? block.source : block.target || block.source).replace(/⟦(\d+)⟧/g, (_, n) => {
      const token = block.tokens[+n];
      if (!token) return '';
      if (token.kind === 'cite' || token.kind === 'bibitem') return '[' + token.text + ']';
      if (token.kind === 'ref' && token.raw.startsWith('\\eqref')) return '(' + token.text + ')';
      return token.text;
    });
  }
  function mediaButton(label, fn, cls = 'pf-media-action') {
    const button = $el('button', cls, label);
    button.type = 'button';
    button.onclick = (e) => {
      e.stopPropagation();
      fn();
    };
    return button;
  }
  function gridView(data, macros) {
    const table = $el('table', 'pf-grid');
    table.setAttribute('aria-label', '论文表格，' + data.rows.length + ' 行 ' + data.columns + ' 列');
    if (data.columns > 7) table.classList.add('pf-wide-grid');
    const head = $el('thead'),
      body = $el('tbody');
    table.append(head, body);
    data.rows.forEach((row, index) => {
      const header = index < data.head;
      const tr = $el('tr');
      if (row.rule && index !== data.head) tr.classList.add('pf-midrule');
      if (row.tint) tr.classList.add('pf-tint-row');
      for (const cell of row.cells) {
        const td = $el(header ? 'th' : 'td');
        if (header) td.scope = cell.colspan > 1 ? 'colgroup' : 'col';
        if (cell.colspan) td.colSpan = cell.colspan;
        if (cell.rowspan) td.rowSpan = cell.rowspan;
        td.style.textAlign = cell.align;
        const plain = cell.parts.map((p) => p.label ?? p.value).join('');
        if (plain.length < 14 && !plain.includes('\n')) td.classList.add('pf-short-cell');
        if (/^[✓✗]$/.test(plain)) td.classList.add(plain === '✓' ? 'pf-yes' : 'pf-no');
        for (const part of cell.parts) {
          const tag =
            { bold: 'strong', italic: 'em', underline: 'u', sup: 'sup', sub: 'sub', code: 'code' }[
              part.style
            ] || 'span';
          const span = $el(tag);
          if (part.type === 'math') math(span, part.value, false, macros);
          else {
            if (['cite', 'ref', 'eqref'].includes(part.type)) {
              span.className = 'pf-cite';
              span.title = part.value;
            }
            span.textContent = part.label ?? part.value;
          }
          td.append(span);
        }
        tr.append(td);
      }
      (header ? head : body).append(tr);
    });
    return table;
  }
  function expandMedia(title, getContent) {
    const dialog = $el('dialog', 'pf-lightbox');
    dialog.setAttribute('aria-label', title);
    const bar = $el('div', 'pf-media-bar');
    const stage = $el('div', 'pf-media-stage');
    const content = getContent();
    const image = content.tagName === 'IMG';
    let scale = 1;
    function zoom(next) {
      const old = scale;
      scale = Math.min(5, Math.max(0.5, next));
      const x = (stage.scrollLeft + stage.clientWidth / 2) / old;
      const y = (stage.scrollTop + stage.clientHeight / 2) / old;
      if (image) {
        if (!content.naturalWidth) return;
        const fit = Math.min(
          (stage.clientWidth - 28) / content.naturalWidth,
          (stage.clientHeight - 28) / content.naturalHeight,
          2,
        );
        content.style.width = Math.round(content.naturalWidth * fit * scale) + 'px';
      } else content.style.zoom = scale;
      reset.textContent = Math.round(scale * 100) + '%';
      plus.disabled = scale >= 5;
      minus.disabled = scale <= 0.5;
      stage.scrollTo(x * scale - stage.clientWidth / 2, y * scale - stage.clientHeight / 2);
    }
    const minus = mediaButton('−', () => zoom(scale / 1.25));
    const plus = mediaButton('＋', () => zoom(scale * 1.25));
    const reset = mediaButton('100%', () => zoom(1));
    const close = mediaButton('关闭', () => dialog.close());
    for (const [btn, label] of [
      [minus, '缩小'],
      [plus, '放大'],
      [reset, '重置缩放'],
    ]) {
      btn.setAttribute('aria-label', label);
      btn.title = label;
    }
    bar.append($el('strong', '', title), minus, reset, plus, close);
    dialog.append(bar, stage);
    stage.append(content);
    document.body.append(dialog);
    const observer = new ResizeObserver(() => zoom(scale));
    observer.observe(stage);
    dialog.addEventListener(
      'close',
      () => {
        observer.disconnect();
        dialog.remove();
      },
      { once: true },
    );
    dialog.addEventListener('click', (e) => {
      if (e.target === dialog) dialog.close();
    });
    dialog.onkeydown = (e) => {
      if (e.key === '+' || e.key === '=') zoom(scale * 1.25);
      if (e.key === '-') zoom(scale / 1.25);
      if (e.key === '0') zoom(1);
    };
    if (image) {
      content.onload = () => zoom(scale);
      content.ondblclick = () => zoom(scale === 1 ? 2 : 1);
    }
    dialog.showModal();
    close.focus();
    zoom(1);
  }
  function media(item, b, macros, asset, eager) {
    const isTable = b.kind === 'table';
    const title = isTable ? '表格' : '插图';
    const url = b.image && asset(b.image);
    const picture = () => {
      const img = $el('img', 'pf-picture');
      img.alt = title;
      img.src = url;
      return img;
    };
    if (!url && !b.table) {
      if (b.source) {
        const details = $el('details');
        details.append($el('summary', '', title + ' · 查看源代码'), $el('pre', '', b.source));
        item.append(details);
      }
      return;
    }
    const expandPicture = () => expandMedia(title + (isTable ? '原图' : ''), picture);
    if (b.table && (!b.table.uncertain || !url)) {
      const viewport = $el('div', 'pf-grid-scroll');
      viewport.tabIndex = 0;
      viewport.setAttribute('role', 'region');
      viewport.setAttribute('aria-label', '表格数据，宽表可横向滚动');
      viewport.append(gridView(b.table, macros));
      item.append(viewport);
    } else if (url) {
      const img = picture();
      img.loading = eager ? 'eager' : 'lazy';
      img.title = '点击放大' + title;
      img.tabIndex = 0;
      img.setAttribute('role', 'button');
      img.setAttribute('aria-label', img.title);
      const width = b.display_width || (b.bbox?.length === 4 ? (b.bbox[2] - b.bbox[0]) / 0.76 : 1);
      img.style.maxWidth = Math.min(100, Math.max(isTable ? 55 : 4, width * 100)) + '%';
      img.onclick = (e) => {
        e.stopPropagation();
        expandPicture();
      };
      img.onkeydown = (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          expandPicture();
        }
      };
      item.append(img);
    }
    if (b.table) {
      const actions = $el('div', 'pf-table-tools');
      actions.append($el('span', '', b.table.rows.length + ' 行 · ' + b.table.columns + ' 列'));
      if (url && !b.table.uncertain) actions.append(mediaButton('查看原图', expandPicture));
      actions.append(
        mediaButton(b.table.uncertain && url ? '查看识别数据' : '放大表格', () =>
          expandMedia(b.table.uncertain ? '表格数据 · 请核对原图' : '表格', () =>
            gridView(b.table, macros),
          ),
        ),
      );
      item.append(actions);
    }
  }
  function draw(container, doc, settings = {}) {
    const asset = settings.asset || ((name) => doc.assets[name]);
    const nodes = document.createDocumentFragment();
    const mode = settings.mode || 'target';
    const macros = doc.macros || {};
    const references = doc.metadata?.printed_references;
    const formula = (b, i, key = null, source = false) => {
      const inline = key != null;
      const tok = inline ? b.tokens[key] : b;
      const tex = inline
        ? source && doc.mode === 'pdf'
          ? tok.raw
          : tok.text
        : source
          ? b.source
          : b.target || b.source;
      const el = $el(
        settings.onMath ? 'button' : 'span',
        'pf-math ' + (inline ? 'pf-inline' : 'pf-display'),
      );
      const url = tok.image && asset(tok.image);
      if (tok.score === 0 && url && !source) {
        const pic = $el('img', 'pf-math-crop');
        pic.src = url;
        pic.alt = '公式原图';
        el.append(pic);
      } else math(el, tex, !inline, macros, url);
      if (settings.onMath) {
        el.type = 'button';
        el.title = '查看公式与 LaTeX';
        el.setAttribute('aria-label', '查看公式 ' + (tex || '原图'));
        el.onclick = (event) => {
          event.stopPropagation();
          settings.onMath(i, key);
        };
      }
      if (tok.score != null && tok.score < 0.8) el.classList.add('pf-review');
      if (inline) el.dataset.token = key;
      return el;
    };
    function citation(label, anchor, raw) {
      const printed = typeof anchor === 'string' && /^\d+$/.test(anchor) && references?.[anchor];
      const linked = printed || (Number.isInteger(anchor) && doc.blocks[anchor]);
      const ref = $el(linked ? 'button' : 'span', 'pf-cite', label);
      ref.title = printed || (linked ? '前往引用位置 · ' : '') + raw;
      if (linked) {
        ref.type = 'button';
        ref.onclick = (event) => {
          event.stopPropagation();
          if (printed) document.getElementById('pf-ref-' + anchor)?.scrollIntoView({ block: 'center' });
          else if (settings.onReference) settings.onReference(anchor);
          else document.getElementById('block-' + anchor)?.scrollIntoView({ block: 'center' });
        };
      }
      return ref;
    }
    function line(b, i, source) {
      const tag =
        b.kind === 'title'
          ? 'h1'
          : b.kind === 'heading'
            ? 'h' + Math.min(5, Math.max(2, b.level + 1))
            : 'p';
      const el = $el(tag, 'pf-text' + (source && b.target && mode === 'both' ? ' pf-source' : ''));
      const text = source ? b.source : b.target || b.source;
      let pos = 0;
      for (const match of text.matchAll(/⟦(\d+)⟧/g)) {
        el.append(document.createTextNode(text.slice(pos, match.index)));
        const key = +match[1],
          t = b.tokens[key];
        if (t?.kind === 'math') {
          el.append(formula(b, i, key, source));
        } else if (t?.kind === 'cite' && (doc.metadata?.bibliography_index || references)) {
          el.append('[');
          for (const bit of t.text.split(/(\d+)/)) {
            const anchor = doc.metadata.bibliography_index?.[bit] ?? (references?.[bit] ? bit : null);
            el.append(anchor != null ? citation(bit, anchor, t.raw) : bit);
          }
          el.append(']');
        } else if (t?.kind === 'cite' || t?.kind === 'bibitem') {
          el.append(citation('[' + t.text + ']', null, t.raw));
        } else if (t?.kind === 'ref') {
          const label = t.raw.startsWith('\\eqref') ? '(' + t.text + ')' : t.text;
          const key = t.raw.match(/\{([^{}]+)\}\s*$/)?.[1];
          el.append(citation(label, doc.metadata?.anchors?.[key], t.raw));
        } else if (t?.kind === 'code') el.append($el('code', '', t.text));
        else if (t) el.append(document.createTextNode(t.text));
        pos = match.index + match[0].length;
      }
      el.append(document.createTextNode(text.slice(pos)));
      return el;
    }
    let lastPage = 0,
      lastKind = '';
    doc.blocks.forEach((b, i) => {
      if (b.page && b.page !== lastPage && doc.pages > 1) {
        const sep = $el('div', 'pf-separator', '原文第 ' + b.page + ' 页');
        sep.dataset.page = b.page;
        nodes.append(sep);
        lastPage = b.page;
      }
      const item = $el('section', 'pf-block pf-' + b.kind);
      item.id = 'block-' + i;
      item.dataset.index = i;
      if (b.line) item.title = b.file + ' · 第 ' + b.line + ' 行';
      if (b.page) item.dataset.page = b.page;
      if (b.kind === 'formula') {
        item.append(formula(b, i, null, mode === 'source'));
        if (b.number) item.append($el('span', 'pf-number', b.number));
      } else if (b.kind === 'figure' || b.kind === 'table') {
        media(item, b, macros, asset, settings.eager);
      } else {
        if (b.kind === 'abstract' && lastKind !== 'abstract') {
          item.append(
            $el('h3', 'pf-abstract-title', mode === 'source' || !doc.translated ? 'Abstract' : '摘要'),
          );
        }
        if (mode === 'both' && b.target && b.target !== b.source) item.append(line(b, i, true));
        item.append(line(b, i, mode === 'source'));
        if (b.note && mode !== 'source') item.append($el('span', 'pf-note', b.note));
        if (settings.onEdit && b.translate && mode !== 'source') {
          const edit = $el('button', 'pf-edit', '校对');
          edit.title = doc.translated ? '修改译文' : '校对原文';
          edit.onclick = (event) => {
            event.stopPropagation();
            settings.onEdit(i);
          };
          item.append(edit);
        }
      }
      if (settings.onLocate)
        item.addEventListener('click', () => {
          if (!window.getSelection().toString()) settings.onLocate(i);
        });
      if (b.edited) item.classList.add('pf-edited');
      nodes.append(item);
      lastKind = b.kind;
    });
    if (references) {
      const section = $el('section', 'pf-bibliography');
      const title = mode === 'source' || !doc.translated ? 'References' : '参考文献';
      section.append($el('h2', 'pf-abstract-title', title));
      for (const [key, value] of Object.entries(references)) {
        const item = $el('p', 'pf-references', '[' + key + '] ' + value);
        item.id = 'pf-ref-' + key;
        section.append(item);
      }
      nodes.append(section);
    }
    container.replaceChildren(nodes);
  }
  return { draw, math, plain };
})();
