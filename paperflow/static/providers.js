'use strict';

// Remote options carry the service identity that was visible at selection time.
function fillEngines(select, info, preferApi = false) {
  select.replaceChildren();
  for (const id of ['hy7', 'hy', 'local']) {
    if (info.engines[id]) select.add(new Option(engineNames[id], id));
  }
  const conf = info.api;
  if (conf?.model && conf.base) {
    const group = node('optgroup');
    group.label = 'API · ' + conf.host;
    for (const [index, id] of conf.models.entries()) {
      const option = new Option('API · ' + id, index ? 'api:' + index : 'api');
      option.dataset.model = id;
      option.dataset.provider = conf.id;
      group.append(option);
    }
    select.append(group);
    if (preferApi) select.value = 'api';
  }
  if (!select.options.length) select.add(new Option('请先配置模型', 'none'));
}
function addEngine(data, select) {
  const chosen = select.selectedOptions[0];
  if (chosen?.dataset.model) {
    data.append('engine', 'api');
    data.append('api_model', chosen.dataset.model);
    data.append('api_id', chosen.dataset.provider);
  } else data.append('engine', select.value || 'auto');
}
function selectProvider(config, preferApi) {
  const info = state.info;
  info.api = config;
  info.api_model = config.model;
  info.api_host = config.host;
  info.engines.api = !!config.model;
  fillEngines($('engine'), info, preferApi);
  if (preferApi) $('language').value = 'zh';
  else if (!info.engines.hy7 && !info.engines.hy && !info.engines.local) $('language').value = 'none';
  updateForm();
}
async function configureApi(afterSave = null) {
  const current = await api('settings/api').catch(() => null);
  if (!current || !state.info) {
    toast('无法读取 API 设置，请刷新后重试。');
    return;
  }
  const body = node('div', 'api-config');
  body.append(node('p', 'api-intro', '连接支持 OpenAI Chat Completions 的服务，可使用本机或远程模型。'));
  function field(label, id, value, placeholder, type = 'text') {
    const row = node('div', 'api-field');
    const head = node('label', 'field-head', label);
    head.htmlFor = id;
    const input = node('input', 'input');
    input.id = id;
    input.type = type;
    input.value = value;
    input.placeholder = placeholder;
    input.spellcheck = false;
    input.autocomplete = type === 'password' ? 'new-password' : 'off';
    input.autocapitalize = 'none';
    row.append(head, input);
    body.append(row);
    return { head, row, input };
  }
  const { input: base, row: baseRow } = field(
    'API 地址 · Base URL',
    'api-base',
    current.base,
    'https://api.example.com/v1',
    'url',
  );
  base.maxLength = 2048;
  base.required = true;
  const baseHint = node('p', 'hint');
  baseRow.append(baseHint);
  const {
    input: key,
    row: keyRow,
    head: keyHead,
  } = field('API Key', 'api-key', '', '无需密钥的服务可留空', 'password');
  key.maxLength = 8192;
  const keyBadge = node('small', 'api-key-state');
  keyHead.append(keyBadge);
  const clearKey = node('input');
  clearKey.type = 'checkbox';
  clearKey.id = 'api-clear-key';
  const clearLine = node('label', 'check');
  clearLine.append(clearKey, '移除已保存的密钥');
  keyRow.append(clearLine);
  const {
    input: model,
    row: modelRow,
    head: modelHead,
  } = field('模型 ID', 'api-model', current.model, '手动填写，或从列表中选择');
  model.required = true;
  model.maxLength = 256;
  let models = current.models.slice();
  const choices = node('select', 'input');
  choices.id = 'api-choices';
  choices.setAttribute('aria-label', '可用模型');
  const fetchModels = action('获取模型', '', () => probe('models'), 'link');
  fetchModels.id = 'api-load';
  const modelLabel = node('div', 'api-model-head');
  modelRow.prepend(modelLabel);
  modelLabel.append(modelHead, fetchModels);
  modelRow.insertBefore(choices, model);
  function populate() {
    choices.replaceChildren(new Option('手动填写模型 ID…', ''));
    for (const name of models) choices.add(new Option(name, name));
    choices.value = models.includes(model.value) ? model.value : '';
    shown(choices, models.length > 0);
    shown(model, !choices.value);
    modelHead.htmlFor = choices.value ? choices.id : model.id;
  }
  function normalized() {
    try {
      const url = new URL(base.value.trim());
      const path = url.pathname
        .replace(/\/+$/, '')
        .replace(/\/(chat\/completions)$/, '')
        .replace(/\/models$/, '');
      return url.origin + (path || '/v1');
    } catch {
      return '';
    }
  }
  let lastBase = normalized();
  function syncKey() {
    const same = normalized() === current.base && current.has_key;
    if (!same) clearKey.checked = false;
    shown(clearLine, same);
    key.disabled = clearKey.checked;
    if (key.disabled) key.value = '';
    key.placeholder =
      same && !key.disabled ? '留空沿用现有密钥，输入新值可替换' : '无需密钥的服务可留空';
    keyBadge.textContent =
      same && !key.disabled ? (current.source === 'env' ? '来自环境变量' : '已保存在本机') : '可选';
    const insecure =
      /^http:\/\//i.test(base.value) &&
      !/^http:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?=[:/]|$)/i.test(base.value);
    baseHint.classList.toggle('api-warning', insecure);
    baseHint.textContent = insecure
      ? 'HTTP 会明文传输密钥和正文，远程服务建议使用 HTTPS。'
      : current.has_key && !same
        ? '地址已更改，不会沿用原服务的密钥。'
        : '可粘贴完整接口地址。只填域名时会补上 /v1。';
  }
  const status = node('div', 'api-status');
  status.setAttribute('role', 'status');
  const test = action('测试连接', 'play', () => probe('test'), 'secondary');
  test.id = 'api-test';
  const testRow = node('div', 'api-test-row');
  testRow.append(test, status);
  body.append(
    testRow,
    node('p', 'hint', '密钥保存在本机配置文件中。测试只发送一句简短指令，可能产生少量费用。'),
  );
  const buttons = dialogButtons('保存并选用');
  const save = buttons[1];
  save.id = 'api-save';
  const remove = action(
    '清除配置',
    '',
    async () => {
      if (!remove.dataset.confirm) {
        remove.dataset.confirm = 'true';
        remove.textContent = '确认清除';
        status.textContent = '清除本机保存的设置，恢复环境变量。';
        status.classList.add('api-warning');
        return;
      }
      await run(async () => {
        const reset = await api('settings/api', { method: 'DELETE' });
        selectProvider(reset, false);
        if (body.isConnected && $('dialog').open) $('dialog').close();
        toast(reset.model ? '已恢复环境变量中的服务' : '已清除 API 配置');
      });
    },
    'api-remove',
  );
  if (['saved', 'invalid'].includes(current.source)) buttons.unshift(remove);
  const controller = new AbortController();
  function payload() {
    const data = { base: base.value.trim(), model: model.value.trim(), models };
    if (clearKey.checked || key.value.trim()) data.key = key.value.trim();
    return JSON.stringify(data);
  }
  function send(url, method = 'POST') {
    return api('settings/api' + url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: payload(),
      signal: controller.signal,
    });
  }
  let busy = false;
  async function run(fn) {
    if (busy) return;
    busy = true;
    const controls = [base, key, clearKey, model, choices, fetchModels, test, save, remove];
    for (const element of controls) element.disabled = true;
    msg($('dialog-error'), '');
    status.classList.remove('api-warning');
    try {
      await fn();
    } catch (error) {
      if (!controller.signal.aborted) {
        status.textContent = '';
        msg($('dialog-error'), error.message);
      }
    } finally {
      busy = false;
      for (const element of controls) element.disabled = false;
      syncKey();
    }
  }
  async function probe(kind) {
    if (!base.reportValidity() || (kind === 'test' && !model.reportValidity())) return;
    await run(async () => {
      status.textContent = kind === 'test' ? '正在测试模型…' : '正在获取模型…';
      const result = await send('/' + kind);
      if (kind === 'test') status.textContent = '连接成功，模型可用';
      else {
        models = result.models;
        if (!model.value || !models.includes(model.value)) model.value = models[0];
        populate();
        status.textContent = '已获取 ' + models.length + ' 个模型';
      }
    });
  }
  function resetStatus() {
    status.textContent = '';
    status.classList.remove('api-warning');
    msg($('dialog-error'), '');
    delete remove.dataset.confirm;
    remove.textContent = '清除配置';
  }
  base.oninput = () => {
    resetStatus();
    if (normalized() !== lastBase) {
      lastBase = normalized();
      models = lastBase === current.base ? current.models.slice() : [];
      populate();
    }
    syncKey();
  };
  clearKey.onchange = () => {
    resetStatus();
    syncKey();
  };
  key.oninput = resetStatus;
  choices.onchange = () => {
    resetStatus();
    model.value = choices.value;
    shown(model, !choices.value);
    modelHead.htmlFor = choices.value ? choices.id : model.id;
    if (!choices.value) model.focus();
  };
  model.oninput = () => {
    resetStatus();
  };
  populate();
  syncKey();
  modal('配置翻译 API', body, buttons, async () => {
    const config = await send('', 'PUT');
    selectProvider(config, true);
    toast('已选用 ' + config.model);
    if (afterSave) $('dialog').addEventListener('close', afterSave, { once: true });
  });
  $('dialog').addEventListener(
    'close',
    () => {
      key.value = '';
      controller.abort();
    },
    { once: true },
  );
  if (current.source === 'invalid') msg($('dialog-error'), '现有配置无法读取，请重新填写或清除。');
  base.focus();
}
$('api-settings').onclick = () => configureApi();

function chooseTranslation(job, preferApi = false) {
  if (!job || !state.info) return;
  const box = node('div', 'choose-translation');
  const label = node('div', 'field-head engine-label');
  const title = node('label', '', '翻译模型');
  title.htmlFor = 'new-engine';
  label.append(
    title,
    action('配置 API', '', () => configureApi(() => chooseTranslation(job, true)), 'link'),
  );
  const select = node('select', 'input');
  select.id = 'new-engine';
  fillEngines(select, state.info, preferApi);
  if (!preferApi && $('engine').selectedOptions[0]?.dataset.model) select.value = $('engine').value;
  const external = node('p', 'notice');
  function refresh() {
    msg(
      external,
      select.selectedOptions[0]?.dataset.model
        ? '待翻译的正文和相关术语会发送到 ' + state.info.api.host + '，可能产生 API 费用。'
        : '',
    );
  }
  select.onchange = refresh;
  refresh();
  box.append(
    label,
    select,
    node(
      'p',
      'hint',
      '当前模型为 ' +
        (job.api_model || engineNames[job.engine] || '未翻译') +
        '。将从原始文件创建一份新译文，沿用页码范围和术语表。原文档与校对记录会保留。',
    ),
    external,
  );
  modal('换模型重译', box, dialogButtons('新建译文'), async () => {
    if (select.value === 'none') throw Error('请先配置 API 或安装翻译模型。');
    const data = new FormData();
    addEngine(data, select);
    const newJob = await api('jobs/' + job.id + '/retranslate', { method: 'POST', body: data });
    location.hash = 'job/' + newJob.id;
  });
}
