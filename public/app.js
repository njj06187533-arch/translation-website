const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="app-token"]').content;
const launched = ['http:', 'https:'].includes(location.protocol) && token !== '__APP_TOKEN__';
const launchMessage = '当前打开的是界面源文件，请返回「译页」文件夹，双击「译页.exe」启动。';
let jobs = [], selectedId = null, engineReady = false, uploading = false;
let config = {provider: 'ollama', model: 'qwen3:8b', base_url: 'http://127.0.0.1:11434', api_key: ''};
let draftProvider = 'ollama', toastTimer, previewJob = null, connected = true;
let savedDraftIdentity = '';
const sessions = {};
const defaults = {
  ollama: {model: 'qwen3:8b', base_url: 'http://127.0.0.1:11434', api_key: ''},
  gemini: {model: 'gemini-2.5-flash-lite', base_url: 'https://generativelanguage.googleapis.com/v1beta/openai', api_key: ''},
  openai: {model: '', base_url: '', api_key: ''}
};
const providerNames = {ollama: 'Ollama 本地模型', gemini: 'Gemini 云端模型', openai: '兼容接口模型'};
const descriptions = {
  ollama: '模型在本机运行，无需 API Key。先安装 Ollama 并下载模型；8B 模型约需数 GB 下载空间，速度取决于电脑配置。',
  gemini: '连接 Google Gemini。需要你自己的 API Key；免费额度、可用模型及地区限制以 Google 当前规则为准。使用后论文文本将发送至 Google。',
  openai: '接入支持 OpenAI 格式的平台，例如你已有免费额度的模型服务。请填写以 /v1 等路径结尾的 API 基础地址，额度与价格以所选平台为准。'
};
const statuses = {uploaded: '待翻译', queued: '排队中', running: '翻译中', completed: '已完成', failed: '未完成', cancelled: '已取消'};
const layouts = {mono: '中文译文', side: '左右双语', alternating: '原译交替'};
const stageNames = {
  'Parse PDF and Create Intermediate Representation': '正在解析论文结构',
  'DetectScannedFile': '正在检查扫描页面', 'Layout Analysis': '正在识别版面',
  'Paragraph Finder': '正在整理段落', 'Styles and Formulas': '正在识别样式与公式',
  'Translate Paragraphs': '正在翻译段落', 'Typesetting': '正在排版译文',
  'Generate PDF': '正在生成 PDF', 'Font Mapping': '正在映射字体',
  'PDF Parsing': '正在解析 PDF', 'Document Layout Analysis': '正在分析论文版面',
  'Parse PDF': '正在解析 PDF', 'Parse PDF and Create IR': '正在解析论文结构',
  'Detect Scanned File': '正在检查扫描页面', 'Paragraph Translation': '正在翻译段落',
  'Generate drawing instructions': '正在生成页面绘制信息', 'Subset font': '正在嵌入中文字体', 'Save PDF': '正在保存 PDF'
};

function element(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {$('toast').hidden = true;}, 6500);
}
async function api(path, data, extraHeaders = {}) {
  if (!launched) throw new Error(launchMessage);
  const options = data === undefined ? {} : {method: 'POST', body: data instanceof File ? data : JSON.stringify(data), headers: {'X-App-Token': token, ...extraHeaders}};
  let response;
  try { response = await fetch(path, options); }
  catch { throw new Error('无法连接译页程序，请重新启动。'); }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '操作未完成，请重试。');
  return result;
}
function sizeLabel(size) {return size >= 1048576 ? (size / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(size / 1024)) + ' KB';}
function fileUrl(id, kind, download = false) {return `/api/files/${id}/${kind}${download ? '?download=1' : ''}`;}
function selectedJob() {return jobs.find(j => j.id === selectedId);}

function updateModelLabel() {
  $('current-model').textContent = providerNames[config.provider] || '翻译模型';
  $('current-model-detail').textContent = `${config.model || '尚未设置'} · ${config.provider === 'ollama' ? '无需 API Key' : (config.has_saved_key ? '已记住 API Key' : config.api_key ? 'Key 已在本次会话设置' : '请填写 API Key')}`;
}
function updateSelection() {
  const job = selectedJob();
  $('dropzone').hidden = !!job;
  $('selected-file').hidden = !job;
  $('scan-note').hidden = !job || job.selectable;
  if (job) {
    $('file-name').textContent = job.name;
    $('file-info').textContent = `${job.page_count} 页 / ${sizeLabel(job.size)}`;
    $('page-count').textContent = `共 ${job.page_count} 页`;
  } else $('page-count').textContent = '未选择文件';
  const busy = job && ['running', 'queued'].includes(job.status);
  $('start-button').disabled = !job || busy || !engineReady || uploading;
  $('start-button').firstElementChild.textContent = busy ? (job.status === 'queued' ? '正在排队' : '正在翻译') : '开始翻译';
  $('start-note').textContent = !connected ? '后台未连接，请双击译页.exe启动后重新连接' : !engineReady ? '排版引擎尚未就绪，请查看使用说明' : !job ? '先导入一篇论文，再开始翻译' : busy ? '可以继续导入其他论文，任务将依次处理' : '翻译耗时取决于论文长度与模型速度';
}

async function uploadFile(file) {
  if (!launched) return toast(launchMessage);
  if (!file || uploading) return;
  if (!file.name.toLowerCase().endsWith('.pdf')) return toast('请选择 PDF 文件。');
  if (file.size > 150 * 1024 * 1024) return toast('文件超过 150 MB，请先拆分 PDF。');
  uploading = true;
  $('dropzone').classList.add('uploading');
  $('dropzone').querySelector('strong').textContent = '正在导入并检查 PDF…';
  updateSelection();
  try {
    const job = await api('/api/upload', file, {'X-Filename': encodeURIComponent(file.name), 'Content-Type': 'application/pdf'});
    selectedId = job.id;
    jobs.unshift(job);
    $('page-range').value = '';
    renderJobs();
    toast('文献已导入，选择模型和输出排版即可开始。');
  } catch (err) {toast(err.message);}
  finally {
    uploading = false;
    $('dropzone').classList.remove('uploading');
    $('dropzone').querySelector('strong').textContent = '将论文拖到这里';
    $('file-input').value = '';
    updateSelection();
  }
}

function jobAction(text, action) {
  const button = element('button', 'text-button', text);
  button.addEventListener('click', action);
  return button;
}
function renderJobs() {
  $('job-count').textContent = jobs.length;
  const complete = jobs.filter(j => j.status === 'completed').length;
  const running = jobs.filter(j => ['queued', 'running'].includes(j.status)).length;
  $('jobs-summary').textContent = jobs.length ? `${jobs.length} 篇文献，${complete} 篇已完成${running ? `，${running} 篇处理中` : ''}` : '历史结果会保存在这里';
  if (!jobs.length) return;
  const list = document.createDocumentFragment();
  for (const job of jobs) {
    const row = element('article', 'job-row');
    const info = element('div');
    const title = element('div', 'job-title');
    title.append(element('span', '', '▤'), element('span', '', job.name), element('span', 'job-status ' + job.status, statuses[job.status] || job.status));
    info.append(title);
    const date = new Date(job.created * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'});
    info.append(element('div', 'job-subtitle', `${job.page_count} 页 / ${sizeLabel(job.size)}${job.model ? ` / ${job.model.model}` : ''}${job.layout ? ` / ${layouts[job.layout]}` : ''}${job.pages ? ` / 页码 ${job.pages}` : ''} / ${date}`));
    row.append(info);
    const actions = element('div', 'job-actions');
    actions.append(jobAction('预览', () => openPreview(job)));
    if (job.status === 'completed') {
      for (const output of job.outputs) {
        const link = element('a', '', output.kind === 'dual' ? '下载双语 PDF' : '下载中文 PDF');
        link.href = fileUrl(job.id, output.kind, true);
        link.download = '';
        actions.append(link);
      }
    }
    if (job.status !== 'uploaded') actions.append(jobAction('打开文件夹', async () => {try {await api('/api/open-output', {id: job.id});} catch (e) {toast(e.message);}}));
    if (['running', 'queued'].includes(job.status)) {
      actions.append(jobAction('取消', async () => {
        try {await api('/api/cancel', {id: job.id}); await refresh();} catch (e) {toast(e.message);}
      }));
    } else {
      actions.append(jobAction(job.status === 'uploaded' ? '选择文献' : '重新翻译', () => {
        selectedId = job.id;
        $('page-range').value = job.pages || '';
        const radio = document.querySelector(`input[name="layout"][value="${job.layout || 'side'}"]`);
        if (radio) radio.checked = true;
        updateSelection();
        window.scrollTo({top: 0, behavior: 'smooth'});
      }));
    }
    row.append(actions);
    if (job.status === 'running') {
      const progress = element('div', 'job-progress');
      const track = element('div', 'progress-track');
      track.setAttribute('role', 'progressbar');
      track.setAttribute('aria-valuenow', job.progress);
      track.setAttribute('aria-valuemin', '0');track.setAttribute('aria-valuemax', '100');
      track.setAttribute('aria-label', `${job.name} 翻译进度`);
      const fill = element('div', 'progress-fill');
      fill.style.width = Math.max(0, Math.min(100, job.progress)) + '%';
      track.append(fill);
      progress.append(track, element('span', '', job.progress > 0 ? job.progress + '%' : '准备中'));
      row.append(progress);
    }
    if (['queued', 'running', 'cancelled'].includes(job.status)) row.append(element('div', 'job-stage', stageNames[job.stage] || job.stage));
    if (job.error) row.append(element('div', 'job-error', job.error));
    list.append(row);
  }
  $('job-list').replaceChildren(list);
}

function openPreview(job) {
  previewJob = job;
  $('preview-name').textContent = job.name;
  const tabs = [{kind: 'source', name: '英文原文'}, ...job.outputs.map(o => ({kind: o.kind, name: o.kind === 'dual' ? '中英双语' : '中文译文'}))];
  function select(kind) {
    $('pdf-preview').src = fileUrl(job.id, kind);
    for (const button of $('preview-tabs').children) button.classList.toggle('active', button.dataset.kind === kind);
  }
  $('preview-tabs').replaceChildren(...tabs.map(tab => {
    const button = element('button', '', tab.name);
    button.dataset.kind = tab.kind;
    button.addEventListener('click', () => select(tab.kind));
    return button;
  }));
  select(job.outputs.some(o => o.kind === 'dual') ? 'dual' : job.outputs.some(o => o.kind === 'mono') ? 'mono' : 'source');
  $('preview-dialog').showModal();
}

function draftIdentity() {
  const base = draftProvider === 'gemini' ? defaults.gemini.base_url : $('base-url').value.trim();
  return draftProvider + '|' + base.replace(/\/+$/, '');
}
function updateSavedKeyHint() {
  const saved = !!savedDraftIdentity && savedDraftIdentity === draftIdentity();
  $('api-key').required = draftProvider !== 'ollama' && !saved;
  $('api-key').placeholder = saved ? '已记住密钥；留空继续使用，输入新密钥可替换' : '粘贴你的 API Key';
  $('api-key-note').textContent = saved ? '已由此 Windows 账号加密保存' : $('remember-key').checked ? '保存后下次自动使用' : '仅本次使用';
}
function readDraft() {
  return {provider: draftProvider, model: $('model-name').value.trim(), base_url: draftProvider === 'gemini' ? defaults.gemini.base_url : $('base-url').value.trim(), api_key: $('api-key').value.trim(), remember_key: $('remember-key').checked, has_saved_key: !!savedDraftIdentity && savedDraftIdentity === draftIdentity()};
}
function setProvider(provider, values) {
  draftProvider = provider;
  const value = values || sessions[provider] || defaults[provider];
  $('model-name').value = value.model;
  $('base-url').value = value.base_url;
  $('api-key').value = value.api_key || '';
  $('remember-key').checked = provider !== 'ollama' && value.remember_key !== false;
  savedDraftIdentity = value.has_saved_key ? draftIdentity() : '';
  $('api-key-field').hidden = provider === 'ollama';
  updateSavedKeyHint();
  $('base-url-field').hidden = provider === 'gemini';
  $('base-url').required = provider !== 'gemini';
  $('load-models').hidden = provider !== 'ollama';
  $('provider-description').textContent = descriptions[provider];
  $('test-result').hidden = true;
  for (const tab of document.querySelectorAll('[data-provider]')) tab.classList.toggle('selected', tab.dataset.provider === provider);
}
function openModels() {
  setProvider(config.provider, config);
  $('model-dialog').showModal();
}
async function refresh() {
  const state = await api('/api/state');
  connected = true;
  $('startup-notice').hidden = true;
  jobs = state.jobs;
  const nextEngine = !!state.engine['pdf2zh-next'] && !!state.engine.babeldoc && !!state.engine.PyMuPDF;
  engineReady = nextEngine;
  $('engine-status').textContent = nextEngine ? '排版引擎就绪' : '需要安装排版引擎';
  document.querySelector('.status-dot').classList.toggle('ready', nextEngine);
  $('version-info').textContent = Object.entries(state.engine).map(([name, version]) => `${name} ${version || '未安装'}`).join(' / ');
  renderJobs();updateSelection();
  connected = true;
}

$('file-input').addEventListener('change', e => uploadFile(e.target.files[0]));
$('replace-file').addEventListener('click', () => $('file-input').click());
$('dropzone').addEventListener('keydown', e => {if (['Enter', ' '].includes(e.key)) {e.preventDefault();$('file-input').click();}});
for (const event of ['dragenter', 'dragover']) $('dropzone').addEventListener(event, e => {e.preventDefault();$('dropzone').classList.add('drag-over');});
for (const event of ['dragleave', 'drop']) $('dropzone').addEventListener(event, e => {e.preventDefault();$('dropzone').classList.remove('drag-over');});
$('dropzone').addEventListener('drop', e => {uploadFile(e.dataTransfer.files[0]);});
// Also accept a PDF dropped on the selected-file area.
$('selected-file').addEventListener('dragover', e => e.preventDefault());
$('selected-file').addEventListener('drop', e => {e.preventDefault();uploadFile(e.dataTransfer.files[0]);});
$('preview-source').addEventListener('click', () => {if (selectedJob()) openPreview(selectedJob());});
for (const id of ['change-model', 'nav-model']) $(id).addEventListener('click', openModels);
for (const id of ['engine-pill', 'about-button']) $(id).addEventListener('click', () => $('about-dialog').showModal());
$('nav-translate').addEventListener('click', () => window.scrollTo({top:0, behavior:'smooth'}));
$('nav-history').addEventListener('click', () => $('jobs-section').scrollIntoView({behavior:'smooth'}));
$('reconnect-button').addEventListener('click', () => location.reload());
$('base-url').addEventListener('input', updateSavedKeyHint);
$('remember-key').addEventListener('change', updateSavedKeyHint);
for (const button of document.querySelectorAll('.close-dialog')) button.addEventListener('click', () => button.closest('dialog').close());
$('preview-dialog').addEventListener('close', () => {$('pdf-preview').removeAttribute('src');previewJob = null;});
for (const button of document.querySelectorAll('[data-provider]')) button.addEventListener('click', () => {sessions[draftProvider] = readDraft();setProvider(button.dataset.provider);});
$('load-models').addEventListener('click', async () => {
  const button = $('load-models');button.disabled = true;button.textContent = '检测中…';
  try {
    const result = await api('/api/models', {base_url: $('base-url').value});
    $('local-models').replaceChildren(...result.models.map(name => {const option = document.createElement('option');option.value = name;return option;}));
    if (result.models.length && !result.models.includes($('model-name').value)) $('model-name').value = result.models[0];
    $('test-result').classList.remove('error');$('test-result').hidden = false;
    $('test-result').textContent = result.models.length ? `检测到 ${result.models.length} 个模型，可在模型名称框中选择。` : 'Ollama 已启动，但尚无模型。请先在终端运行 ollama pull qwen3:8b。';
  } catch (e) {$('test-result').hidden=false;$('test-result').classList.add('error');$('test-result').textContent=e.message;}
  finally {button.disabled=false;button.textContent='检测本地模型';}
});
$('test-model').addEventListener('click', async () => {
  const button = $('test-model');button.disabled = true;button.textContent = '正在测试…';
  $('test-result').hidden = false;$('test-result').classList.remove('error');$('test-result').textContent = '正在请模型翻译一句话。首次加载本地模型可能稍慢…';
  try {
    const result = await api('/api/test-model', readDraft());
    $('test-result').textContent = '模型返回：' + result.text;
  } catch (e) {$('test-result').classList.add('error');$('test-result').textContent=e.message;}
  finally {button.disabled=false;button.textContent='测试短句翻译';}
});
$('model-form').addEventListener('submit', async e => {
  e.preventDefault();
  const next = readDraft();
  try {
    const saved = await api('/api/settings', next);
    config = {...next, ...saved.settings};sessions[next.provider] = {...config};updateModelLabel();
    $('model-dialog').close();toast(config.has_saved_key ? '模型和密钥已记住，下次打开可直接使用。' : '已保存模型设置。API Key 仅在本次使用。');
  } catch (err) {toast(err.message);}
});
$('start-button').addEventListener('click', async () => {
  if (!selectedId) return;
  if (config.provider !== 'ollama' && !config.api_key && !config.has_saved_key) {openModels();return;}
  const button = $('start-button');button.disabled=true;
  try {
    await api('/api/start', {id:selectedId, model:config, layout:document.querySelector('input[name="layout"]:checked').value, pages:$('page-range').value});
    await refresh();toast('任务已加入队列，可在下方查看真实翻译进度。');
  } catch (e) {toast(e.message);updateSelection();}
});
$('refresh-jobs').addEventListener('click', async () => {try {await refresh();} catch (e) {toast(e.message);}});
$('quit').addEventListener('click', async () => {
  try {
    await api('/api/shutdown', {exit:true});
    clearInterval(pollTimer);
    $('quit').disabled = true;$('quit').textContent = '已退出';
    $('start-button').disabled = true;
    $('engine-status').textContent = '程序已退出';
    document.querySelector('.status-dot').classList.remove('ready');
    toast('译页已退出，可以关闭此窗口。');
    window.close();
  } catch (e) {toast(e.message);}
});

async function init() {
  if (!launched) {
    $('startup-notice').hidden = false;
    $('engine-status').textContent = '请启动译页.exe';
    $('start-note').textContent = '请在程序打开的窗口中使用翻译功能';
    $('file-input').disabled = true;
    $('quit').disabled = true;
    return;
  }
  try {
    const saved = await api('/api/settings');
    if (defaults[saved.provider]) config = {...defaults[saved.provider], ...saved, api_key:''};
    updateModelLabel();await refresh();
  } catch (e) {showDisconnected(e.message);}
}
function showDisconnected(message) {
  if (connected) toast(message);
  connected = false;
  engineReady = false;
  $('engine-status').textContent = '后台未连接';
  document.querySelector('.status-dot').classList.remove('ready');
  $('startup-notice-title').textContent = '译页后台未连接';
  $('startup-notice-description').textContent = '请双击文件夹中的“译页.exe”启动后台，再点击“重新连接”。当前版本的固定地址为 http://127.0.0.1:18976。';
  $('startup-notice').hidden = false;
  $('reconnect-button').hidden = false;
  updateSelection();
}
const pollTimer = launched ? setInterval(async () => {
  try {await refresh();}
  catch (e) {showDisconnected(e.message);}
}, 2000) : null;
init();
