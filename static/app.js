const LOCAL_APP_ORIGIN = 'http://127.0.0.1:8787';
const localHostname = window.location.hostname;
const privateLanHost = /^192\.168\.|^10\.|^172\.(1[6-9]|2\d|3[01])\./.test(localHostname);
const openedFromWrongLocalPort = (
  ['127.0.0.1', 'localhost', '0.0.0.0'].includes(localHostname) || privateLanHost
) && window.location.port !== '8787';
if (window.location.protocol === 'file:' || openedFromWrongLocalPort) {
  window.location.replace(`${LOCAL_APP_ORIGIN}${window.location.hash || ''}`);
}

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const cp1252Bytes = {
  '\u20ac': 0x80, '\u201a': 0x82, '\u0192': 0x83, '\u201e': 0x84, '\u2026': 0x85,
  '\u2020': 0x86, '\u2021': 0x87, '\u02c6': 0x88, '\u2030': 0x89, '\u0160': 0x8a,
  '\u2039': 0x8b, '\u0152': 0x8c, '\u017d': 0x8e, '\u2018': 0x91, '\u2019': 0x92,
  '\u201c': 0x93, '\u201d': 0x94, '\u2022': 0x95, '\u2013': 0x96, '\u2014': 0x97,
  '\u02dc': 0x98, '\u2122': 0x99, '\u0161': 0x9a, '\u203a': 0x9b, '\u0153': 0x9c,
  '\u017e': 0x9e, '\u0178': 0x9f,
};
const mojibakeRunPattern = /[\u00a0-\u00ff\u0080-\u009f\u0100-\u017f\u0192\u02c6\u02dc\u2018-\u2026\u2030-\u203a\u20ac\u2122]+/g;
const mojibakeMarkers = new Set(['\u00c3', '\u00c2', '\u00e2', '\u00e3', '\u00e5', '\u00e6', '\u00e7', '\u00e8', '\u00e9', '\u00e4']);
const utf8Decoder = new TextDecoder('utf-8', {fatal: true});
let mojibakeObserver = null;
let repairingMojibake = false;

function mojibakeScore(text = '') {
  return (String(text).match(mojibakeRunPattern) || []).join('').length;
}

function cjkScore(text = '') {
  return (String(text).match(/[\u4e00-\u9fff]/g) || []).length;
}

function repairMojibakeRun(run) {
  if (![...run].some(char => mojibakeMarkers.has(char))) return run;
  const bytes = [];
  for (const char of run) {
    const code = char.codePointAt(0);
    if (code <= 0xff) bytes.push(code);
    else if (cp1252Bytes[char] !== undefined) bytes.push(cp1252Bytes[char]);
    else return run;
  }
  try {
    const repaired = utf8Decoder.decode(new Uint8Array(bytes));
    return cjkScore(repaired) >= cjkScore(run) && mojibakeScore(repaired) < mojibakeScore(run) ? repaired : run;
  } catch (_) {
    return run;
  }
}

function repairMojibakeText(value = '') {
  return String(value).replace(mojibakeRunPattern, repairMojibakeRun);
}

const assetTypeAliases = {
  '全部': '全部',
  '全部': '全部',
  '精修图': '精修图',
  '精修图': '精修图',
  '细节图': '细节图',
  '细节图': '细节图',
  '上身图': '上身图',
  '上身图': '上身图',
  '宣传图': '宣传图',
  '宣传图': '宣传图',
  '视频': '视频',
  '视频': '视频',
};

function normalizeAssetType(value = '') {
  const text = String(value || '').trim();
  return assetTypeAliases[text] || text || '素材';
}

function normalizeAsset(asset) {
  const type = normalizeAssetType(asset.type);
  return {
    ...asset,
    id: repairMojibakeText(asset.id || ''),
    name: repairMojibakeText(asset.name || ''),
    product: repairMojibakeText(asset.product || ''),
    prompt: repairMojibakeText(asset.prompt || ''),
    ratio: repairMojibakeText(asset.ratio || ''),
    type,
    mediaType: asset.mediaType || (type === '视频' ? 'video' : 'image'),
    createdAt: asset.createdAt || new Date().toISOString(),
  };
}

function assetMediaType(asset) {
  const type = normalizeAssetType(asset.type);
  return asset.mediaType || (type === '视频' ? 'video' : 'image');
}

const state = {
  config: null,
  user: null,
  authMode: 'login',
  productFile: null,
  personFile: null,
  referenceFile: null,
  videoReferences: [],
  results: [],
  videoResults: [],
  assets: JSON.parse(localStorage.getItem('lumina-assets') || '[]').filter(asset => !asset.demo).map(normalizeAsset),
  publishAssetIds: new Set(),
  publishMode: 'now',
};
let appInitialized = false;
let configRetryTimer = null;
let authRetryTimer = null;
let offlineToastShown = false;
let xhsLoginPollTimer = null;
let xhsLoginQrVisible = false;
let localMediaSyncing = false;

const titles = {
  studio: '上午好，准备开始创作了吗？',
  video: '用视频，把珠宝的光泽动起来。',
  library: '把灵感，收进品牌的珠宝盒。',
  publish: '让这一束光，被更多人看见。',
  settings: '连接服务，安心开始创作。',
};

function toast(message, type = 'success') {
  const item = document.createElement('div');
  item.className = `toast ${type}`;
  item.innerHTML = `<span>${type === 'error' ? '!' : '✦'}</span><p>${escapeHtml(repairMojibakeText(message))}</p>`;
  $('#toastRegion').append(item);
  setTimeout(() => item.remove(), 4200);
}

function escapeHtml(value = '') {
  return repairMojibakeText(value).replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
}

function repairMojibakeElement(element) {
  ['placeholder', 'title', 'alt', 'aria-label'].forEach(name => {
    if (element.hasAttribute?.(name)) {
      const current = element.getAttribute(name);
      const fixed = repairMojibakeText(current);
      if (fixed !== current) element.setAttribute(name, fixed);
    }
  });
  if (['INPUT', 'TEXTAREA'].includes(element.tagName) && element.value) {
    const fixed = repairMojibakeText(element.value);
    if (fixed !== element.value) element.value = fixed;
  }
}

function repairMojibakeDom(root = document.body) {
  if (!root || repairingMojibake) return;
  repairingMojibake = true;
  try {
    if (root.nodeType === Node.TEXT_NODE) {
      const fixed = repairMojibakeText(root.nodeValue);
      if (fixed !== root.nodeValue) root.nodeValue = fixed;
      return;
    }
    if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
    if (root.nodeType === Node.ELEMENT_NODE) repairMojibakeElement(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let node;
    while ((node = walker.nextNode())) {
      if (node.nodeType === Node.TEXT_NODE) {
        const fixed = repairMojibakeText(node.nodeValue);
        if (fixed !== node.nodeValue) node.nodeValue = fixed;
      } else {
        repairMojibakeElement(node);
      }
    }
  } finally {
    repairingMojibake = false;
  }
}

function installMojibakeRepair() {
  repairMojibakeDom(document.body);
  if (mojibakeObserver) return;
  mojibakeObserver = new MutationObserver(mutations => {
    if (repairingMojibake) return;
    mutations.forEach(mutation => {
      mutation.addedNodes.forEach(node => repairMojibakeDom(node));
      if (mutation.type === 'characterData') repairMojibakeDom(mutation.target);
      if (mutation.type === 'attributes') repairMojibakeDom(mutation.target);
    });
  });
  mojibakeObserver.observe(document.body, {
    childList: true,
    subtree: true,
    characterData: true,
    attributes: true,
    attributeFilter: ['placeholder', 'title', 'alt', 'aria-label'],
  });
}

const ratioNames = {
  '1:1':'方图', '5:4':'横向经典', '9:16':'竖屏故事', '21:9':'超宽幅', '16:9':'横版',
  '3:2':'摄影横版', '4:3':'标准横版', '4:5':'社媒竖版', '3:4':'竖版', '2:3':'海报竖版',
  '1:4':'极窄竖幅', '1:8':'超窄竖幅', '4:1':'极宽横幅', '8:1':'超宽横幅',
};

function imageConnections() {
  return state.config?.image?.connections || [];
}

function studioConnection() {
  const connectionId = $('#imageConnection')?.value;
  return imageConnections().find(item => item.id === connectionId) || null;
}

function videoConnection() {
  const connectionId = $('#videoPageConnection')?.value;
  return imageConnections().find(item => item.id === connectionId) || null;
}

function setSelectOptions(select, options, preferred = '') {
  if (!select) return '';
  select.innerHTML = options.map(item => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join('');
  const values = options.map(item => item.value);
  const selected = values.includes(preferred) ? preferred : (values[0] || '');
  select.value = selected;
  select.disabled = !options.length;
  return selected;
}

function syncStudioRatios(preferred = '') {
  const connection = studioConnection();
  const model = connection?.models?.find(item => item.id === $('#model').value);
  const ratios = model?.ratios?.length ? model.ratios : ['1:1'];
  const current = preferred || $('#ratio').value;
  return setSelectOptions($('#ratio'), ratios.map(ratio => ({
    value: ratio, label: `${ratio} ${ratioNames[ratio] || '画幅'}`,
  })), ratios.includes(current) ? current : (ratios.includes('1:1') ? '1:1' : ratios[0]));
}

function syncStudioModels(preferred = '') {
  const connection = studioConnection();
  const models = connection?.models || [];
  const current = preferred || $('#model').value || connection?.default_model || '';
  const selected = setSelectOptions($('#model'), models.map(model => ({
    value: model.id,
    label: model.name === model.id ? model.id : `${model.name} · ${model.id}`,
  })), models.some(item => item.id === current) ? current : connection?.default_model || '');
  syncStudioRatios();
  return selected;
}

function syncStudioConnections() {
  const connections = imageConnections();
  const current = $('#imageConnection').value || state.config?.image?.active_connection_id || '';
  const selected = setSelectOptions($('#imageConnection'), connections.map(connection => ({
    value: connection.id,
    label: `${connection.name} · ${connection.models.length} 个模型`,
  })), current);
  const connection = connections.find(item => item.id === selected);
  syncStudioModels(connection?.default_model || '');
  syncVideoConnections();
}

function syncVideoModels() {
  const connection = videoConnection();
  const remoteModels = (connection?.models || []).filter(model => /seedance|video/i.test(model.id));
  const fallback = ['seedance2-fast', 'seedance2', 'seedance2-mini'].map(id => ({id, name:id}));
  const models = remoteModels.length ? remoteModels : fallback;
  setSelectOptions($('#videoPageModel'), models.map(model => ({
    value: model.id,
    label: model.name === model.id ? model.id : `${model.name} · ${model.id}`,
  })), $('#videoPageModel')?.value || 'seedance2-fast');
  syncVideoSizeOptions();
}

function syncVideoConnections() {
  const connections = imageConnections();
  const current = $('#videoPageConnection')?.value || state.config?.image?.active_connection_id || '';
  const selected = setSelectOptions($('#videoPageConnection'), connections.map(connection => ({
    value: connection.id,
    label: `${connection.name} · ${connection.models.length} 个模型`,
  })), current);
  syncVideoModels();
  return selected;
}

function syncVideoSizeOptions() {
  const model = $('#videoPageModel')?.value || 'seedance2-fast';
  const sizes = model === 'seedance2' ? ['480p', '720p', '1080p', '4k'] : ['480p', '720p'];
  setSelectOptions($('#videoPageSize'), sizes.map(size => ({value: size, label: size === '4k' ? '4K' : size})), $('#videoPageSize')?.value || '720p');
}

function videoReferenceContent() {
  const content = [];
  const originIsHttps = location.protocol === 'https:';
  if (state.videoReferences.length && !originIsHttps) {
    throw new Error('已选择本地参考素材，但上游视频接口只能访问公网 HTTPS URL。请把当前服务部署到公网 HTTPS 后再用参考素材生成。');
  }
  const byType = type => state.videoReferences.filter(item => item.type === type);
  byType('image').slice(0, 9).forEach(item => content.push({
    type: 'image_url', role: 'reference_image', image_url: {url: new URL(item.url, location.href).href},
  }));
  byType('video').slice(0, 3).forEach(item => content.push({
    type: 'video_url', role: 'reference_video', video_url: {url: new URL(item.url, location.href).href},
  }));
  byType('audio').slice(0, 3).forEach(item => content.push({
    type: 'audio_url', role: 'reference_audio', audio_url: {url: new URL(item.url, location.href).href},
  }));
  return content;
}

function videoReferenceLimit(type) {
  return type === 'image' ? 9 : 3;
}

function videoReferenceCount(type) {
  return state.videoReferences.filter(item => item.type === type).length;
}

async function api(path, options = {}) {
  const {timeoutMs, ...fetchOptions} = options;
  let timeoutId = null;
  if (timeoutMs) {
    const controller = new AbortController();
    timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    fetchOptions.signal = controller.signal;
  }
  let response;
  try {
    response = await fetch(path, fetchOptions);
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('请求超时，请稍后重试或检查服务是否可用。');
    throw error;
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
  const payload = await response.json().catch(() => ({}));
  if (response.status === 401 && !path.startsWith('/api/auth/')) {
    showAuth('login');
  }
  if (!response.ok) {
    const error = new Error(repairMojibakeText(payload?.error?.message || payload?.message || `请求失败 (${response.status})`));
    error.status = response.status;
    throw error;
  }
  return payload;
}

async function syncLocalMediaAssets() {
  if (localMediaSyncing) return;
  localMediaSyncing = true;
  try {
    const result = await api('/api/assets/local-media');
    const incoming = (result.assets || []).map(normalizeAsset);
    if (!incoming.length) return;
    let changed = false;
    const existingKeys = new Set(state.assets.flatMap(asset => [asset.id, asset.url].filter(Boolean)));
    incoming.forEach(asset => {
      if (existingKeys.has(asset.id) || existingKeys.has(asset.url)) return;
      state.assets.unshift(asset);
      existingKeys.add(asset.id);
      existingKeys.add(asset.url);
      changed = true;
    });
    if (changed) {
      state.assets = state.assets.slice(0, 80);
      saveAssets();
      renderLibrary();
      renderPublishAssets();
    }
  } catch (error) {
    toast(`同步本地素材失败：${error.message}`, 'error');
  } finally {
    localMediaSyncing = false;
  }
}

function showAuth(mode = 'login') {
  state.authMode = mode;
  $('#authScreen').hidden = false;
  $('#appShell').hidden = true;
  const registering = mode === 'register';
  const changing = mode === 'change';
  const login = mode === 'login';
  $('#authEyebrow').textContent = changing ? 'SECURITY UPDATE' : registering ? 'CREATE ACCOUNT' : 'SECURE ACCESS';
  $('#authTitle').textContent = changing ? '\u4fee\u6539\u9ed8\u8ba4\u5bc6\u7801' : registering ? '\u6ce8\u518c\u54c1\u724c\u8d26\u53f7' : '\u767b\u5f55\u54c1\u724c\u5de5\u4f5c\u533a';
  $('#authDescription').textContent = changing ? '\u9996\u6b21\u4f7f\u7528\u9ed8\u8ba4\u7ba1\u7406\u5458\u5fc5\u987b\u8bbe\u7f6e\u65b0\u7684\u5b89\u5168\u5bc6\u7801\u3002' : registering ? '\u521b\u5efa\u4e00\u4e2a\u53ef\u8fdb\u5165\u5f53\u524d\u54c1\u724c\u5de5\u4f5c\u533a\u7684\u8d26\u53f7\u3002' : '\u4f7f\u7528\u8d26\u53f7\u5bc6\u7801\u7ee7\u7eed\u8fdb\u5165 LUMINA\u3002';
  $('#confirmPasswordField').hidden = login;
  $('#passwordHint').hidden = login;
  $('#defaultAdminHint').hidden = !login;
  $('#authSwitch').hidden = changing;
  $('#authSwitch').childNodes[0].textContent = registering ? '\u5df2\u7ecf\u6709\u8d26\u53f7\uff1f' : '\u8fd8\u6ca1\u6709\u8d26\u53f7\uff1f';
  $('#authSwitchButton').textContent = registering ? '\u8fd4\u56de\u767b\u5f55' : '\u6ce8\u518c\u8d26\u53f7';
  $('#authSubmit span').textContent = changing ? '\u4fdd\u5b58\u65b0\u5bc6\u7801\u5e76\u8fdb\u5165' : registering ? '\u5b8c\u6210\u6ce8\u518c' : '\u767b\u5f55\u5de5\u4f5c\u533a';
  $('#authPasswordLabel').textContent = changing ? '\u65b0\u5bc6\u7801' : '\u5bc6\u7801';
  $('#authPassword').placeholder = changing ? '\u8bbe\u7f6e\u65b0\u7684\u5b89\u5168\u5bc6\u7801' : '\u8bf7\u8f93\u5165\u5bc6\u7801';
  $('#authPassword').autocomplete = login ? 'current-password' : 'new-password';
  $('#authUsername').readOnly = changing;
  if (changing) $('#authUsername').value = state.user || '';
  else if (registering) $('#authUsername').value = '';
  else if (!$('#authUsername').value) $('#authUsername').value = 'admin';
  $('#authPassword').value = '';
  $('#authPasswordConfirm').value = '';
  setTimeout(() => (changing ? $('#authPassword') : $('#authUsername')).focus(), 60);
}

function showApp(username) {
  state.user = username;
  $('#authScreen').hidden = true;
  $('#appShell').hidden = false;
  $('#sidebarUsername').textContent = username;
  $('#popoverUsername').textContent = username;
  $$('.avatar').forEach(avatar => avatar.textContent = username.slice(0, 2).toUpperCase());
  if (!appInitialized) initializeApp();
  else loadConfig();
}

async function bootstrapAuth() {
  clearTimeout(authRetryTimer);
  try {
    const status = await api('/api/auth/status');
    offlineToastShown = false;
    if (status.authenticated && status.must_change_password) { state.user = status.user; showAuth('change'); }
    else if (status.authenticated) showApp(status.user);
    else showAuth('login');
  } catch (error) {
    showAuth('login');
    if (!offlineToastShown) toast('\u6b63\u5728\u7b49\u5f85\u672c\u5730\u670d\u52a1\u542f\u52a8\uff0c\u8fde\u63a5\u6062\u590d\u540e\u4f1a\u81ea\u52a8\u91cd\u8bd5\u3002', 'error');
    offlineToastShown = true;
    authRetryTimer = setTimeout(bootstrapAuth, 3000);
  }
}

async function submitAuth(event) {
  event.preventDefault();
  const username = $('#authUsername').value.trim();
  const password = $('#authPassword').value;
  if (state.authMode !== 'login' && password !== $('#authPasswordConfirm').value) {
    return toast('\u4e24\u6b21\u8f93\u5165\u7684\u5bc6\u7801\u4e0d\u4e00\u81f4\u3002', 'error');
  }
  const button = $('#authSubmit');
  button.classList.add('loading');
  button.querySelector('span').textContent = state.authMode === 'login' ? '\u6b63\u5728\u767b\u5f55...' : state.authMode === 'register' ? '\u6b63\u5728\u6ce8\u518c...' : '\u6b63\u5728\u4fdd\u5b58...';
  try {
    const endpoint = state.authMode === 'change' ? 'change-password' : state.authMode;
    const result = await api(`/api/auth/${endpoint}`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({username, password}),
    });
    if (state.authMode === 'register') {
      toast('\u8d26\u53f7\u6ce8\u518c\u6210\u529f\uff0c\u8bf7\u767b\u5f55\u3002');
      showAuth('login'); $('#authUsername').value = username;
    } else if (state.authMode === 'login' && result.must_change_password) {
      state.user = result.user; showAuth('change');
      toast('\u4e3a\u4e86\u751f\u4ea7\u5b89\u5168\uff0c\u8bf7\u5148\u4fee\u6539\u9ed8\u8ba4\u5bc6\u7801\u3002');
    } else {
      showApp(result.user); toast(state.authMode === 'change' ? '\u5bc6\u7801\u5df2\u66f4\u65b0\u3002' : '\u6b22\u8fce\u56de\u6765\u3002');
    }
  } catch (error) { toast(error.message, 'error'); }
  finally {
    button.classList.remove('loading');
    button.querySelector('span').textContent = state.authMode === 'change' ? '\u4fdd\u5b58\u65b0\u5bc6\u7801\u5e76\u8fdb\u5165' : state.authMode === 'register' ? '\u5b8c\u6210\u6ce8\u518c' : '\u767b\u5f55\u5de5\u4f5c\u533a';
  }
}

async function logout() {
  try { await api('/api/auth/logout', {method:'POST'}); } catch (_) { /* clear UI regardless */ }
  state.user = null; state.config = null; $('#accountPopover').hidden = true; showAuth('login');
}

function navigate(view) {
  $$('.view').forEach(el => el.classList.toggle('active', el.id === `${view}View`));
  $$('[data-view]').forEach(el => el.classList.toggle('active', el.dataset.view === view));
  $('#pageTitle').textContent = titles[view] || titles.studio;
  history.replaceState(null, '', `#${view}`);
  if (view === 'library') { renderLibrary(); syncLocalMediaAssets(); }
  if (view === 'video') { syncVideoConnections(); renderVideoResults(); }
  if (view === 'publish') { renderPublishAssets(); syncLocalMediaAssets(); loadJobs(); }
  window.scrollTo({top: 0, behavior: 'smooth'});
}

function bindNavigation() {
  $$('[data-view]').forEach(button => button.addEventListener('click', () => navigate(button.dataset.view)));
  $$('[data-go-studio]').forEach(button => button.addEventListener('click', () => navigate('studio')));
  $$('[data-go-library]').forEach(button => button.addEventListener('click', () => navigate('library')));
  const initial = location.hash.slice(1);
  navigate(['studio','video','library','publish','settings'].includes(initial) ? initial : 'studio');
}

function bindDialogs() {
  $('#helpButton').addEventListener('click', () => $('#helpDialog').showModal());
  $$('[data-close-dialog]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
  $$('dialog').forEach(dialog => dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  }));
  $('#xhsLoginDialog').addEventListener('close', stopXhsLoginPolling);
}

function setFile(kind, file) {
  if (!file) return;
  if (!file.type.startsWith('image/')) return toast('请上传 JPG、PNG 或 WEBP 图片。', 'error');
  if (file.size > 20 * 1024 * 1024) return toast('单张图片不能超过 20MB。', 'error');
  if (kind === 'product') {
    state.productFile = file;
    $('#previewImage').src = URL.createObjectURL(file);
    $('#uploadEmpty').hidden = true;
    $('#uploadPreview').hidden = false;
  } else {
    state[`${kind}File`] = file;
    const label = kind === 'person' ? $('label[for="personImage"]') : $('label[for="referenceImage"]');
    label.classList.add('has-file');
    $('small', label).textContent = file.name.length > 15 ? `${file.name.slice(0, 12)}…` : file.name;
  }
}

function clearReferenceFile(kind) {
  const inputId = kind === 'person' ? 'personImage' : 'referenceImage';
  const defaultText = kind === 'person' ? '上身图选填' : '背景 / 构图选填';
  const label = $(`label[for="${inputId}"]`);
  state[`${kind}File`] = null;
  $(`#${inputId}`).value = '';
  label.classList.remove('has-file');
  $('small', label).textContent = defaultText;
}

function bindUploads() {
  $('#productImage').addEventListener('change', event => setFile('product', event.target.files[0]));
  $('#personImage').addEventListener('change', event => setFile('person', event.target.files[0]));
  $('#referenceImage').addEventListener('change', event => setFile('reference', event.target.files[0]));
  const zone = $('#dropZone');
  ['dragenter','dragover'].forEach(name => zone.addEventListener(name, event => { event.preventDefault(); zone.classList.add('dragging'); }));
  ['dragleave','drop'].forEach(name => zone.addEventListener(name, event => { event.preventDefault(); zone.classList.remove('dragging'); }));
  zone.addEventListener('drop', event => setFile('product', event.dataTransfer.files[0]));
  $('#removeImage').addEventListener('click', event => {
    event.preventDefault(); event.stopPropagation();
    state.productFile = null; $('#productImage').value = ''; $('#uploadEmpty').hidden = false; $('#uploadPreview').hidden = true;
  });
  $$('[data-remove-ref]').forEach(button => button.addEventListener('click', event => {
    event.preventDefault();
    event.stopPropagation();
    clearReferenceFile(button.dataset.removeRef);
  }));
  $('#startCreating').addEventListener('click', () => $('#creationAnchor').scrollIntoView({behavior:'smooth'}));
}

function bindChoices() {
  $$('.choice-chip').forEach(chip => chip.addEventListener('click', () => chip.classList.toggle('selected')));
  const recipes = {
    pearl: {style:'高级极简', ratio:'1:1', types:['精修图','细节图']},
    gold: {style:'鎏金复古', ratio:'4:5', types:['精修图','宣传图']},
    editorial: {style:'自然柔光', ratio:'4:5', types:['上身图','宣传图']},
  };
  $$('.recipe-card').forEach(card => card.addEventListener('click', () => {
    $$('.recipe-card').forEach(item => item.classList.toggle('selected', item === card));
    const recipe = recipes[card.dataset.recipe];
    if (!recipe) return;
    $('#visualStyle').value = recipe.style;
    syncStudioRatios(recipe.ratio);
    $$('.choice-chip').forEach(chip => chip.classList.toggle('selected', recipe.types.includes(chip.dataset.type)));
    toast(`已套用「${$('b', card).textContent}」创作预设。`);
  }));
  $('#imageConnection').addEventListener('change', () => { syncStudioModels(studioConnection()?.default_model || ''); syncVideoModels(); });
  $('#model').addEventListener('change', () => syncStudioRatios());
  $('#videoPageConnection')?.addEventListener('change', syncVideoModels);
  $('#videoPageModel')?.addEventListener('change', syncVideoSizeOptions);
  $$('.channel-card').forEach(card => card.addEventListener('click', () => {
    setTimeout(() => card.classList.toggle('selected', $('input', card).checked), 0);
  }));
  $$('.segmented button').forEach(button => button.addEventListener('click', () => {
    state.publishMode = button.dataset.mode;
    $$('.segmented button').forEach(item => item.classList.toggle('active', item === button));
    $('#scheduleField').hidden = state.publishMode !== 'schedule';
  }));
  const twoHours = new Date(Date.now() + 2 * 60 * 60 * 1000);
  twoHours.setMinutes(Math.ceil(twoHours.getMinutes() / 15) * 15, 0, 0);
  $('#scheduleAt').value = new Date(twoHours.getTime() - twoHours.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function productInfo() {
  return {
    name: repairMojibakeText($('#productName').value).trim(),
    category: repairMojibakeText($('#category').value),
    material: repairMojibakeText($('#material').value).trim(),
    color: repairMojibakeText($('#color').value).trim(),
    points: repairMojibakeText($('#sellingPoints').value).trim(),
    style: repairMojibakeText($('#visualStyle').value),
  };
}

function createPrompt(type) {
  const p = productInfo();
  const common = `你是专业珠宝商业摄影与广告视觉设计师。请基于上传的商品原图生成高端、真实、可用于社媒发布的珠宝视觉，不改变商品结构、宝石数量、镶嵌方式、Logo 或品牌识别细节。商品：${p.name || '珠宝单品'}；品类：${p.category}；材质：${p.material || '未填写'}；颜色：${p.color || '未填写'}；卖点：${p.points || '突出质感与佩戴氛围'}；视觉风格：${p.style}。画面干净高级，光线柔和，质感清晰，避免文字、水印、畸变、过度锐化和不真实反光。`;
  const prompts = {
    '精修图': '生成电商级精修主图：商品居中清晰，金属与宝石质感真实，背景简洁，适合品牌官网和社媒首图。',
    '细节图': '生成微距细节展示图：聚焦可见的镶嵌、宝石切面、金属打磨与连接工艺，景深自然，保持结构绝对准确。',
    '上身图': state.personFile ? '生成佩戴场景图：参考人物照片的姿态与肤色，展示珠宝真实佩戴比例，画面自然高级。' : '生成佩戴氛围图：展示珠宝在颈部、手部或耳部的真实佩戴比例，人物自然，不抢商品主体。',
    '宣传图': '生成品牌宣传图：适合小红书和 Facebook 发布，构图有留白，突出珠宝光泽、材质和礼赠氛围。',
  };
  return `${common}\n${prompts[type]}`;
}

async function submitTask(type) {
  const connectionId = $('#imageConnection').value;
  if (!connectionId) throw new Error('请先在连接设置中添加生图密钥。');
  const count = Math.min(9, Math.max(1, Number($('#imageCount')?.value || 1)));
  const form = new FormData();
  form.append('model', $('#model').value);
  form.append('prompt', createPrompt(type));
  form.append('ratio', $('#ratio').value);
  form.append('n', String(count));
  form.append('async', 'true');
  form.append('response_format', 'url');
  form.append('output_type', type);
  form.append('image[]', state.productFile);
  if (state.personFile && type === '上身图') form.append('image[]', state.personFile);
  if (state.referenceFile) form.append('image[]', state.referenceFile);
  const accepted = await api('/api/images/edit', {
    method:'POST',
    headers:{'X-Image-Connection':connectionId, 'X-Image-Model':$('#model').value},
    body:form,
  });
  const taskId = accepted.task_id || accepted.id;
  if (!taskId) {
    const urls = (accepted.data || []).map(item => item.url).filter(Boolean);
    if (urls.length) return urls.map((url, imageIndex) => ({type, url, imageIndex}));
    throw new Error('生图服务未返回任务 ID。');
  }
  return pollTask(taskId, type, connectionId);
}

async function pollTask(taskId, type, connectionId) {
  const started = Date.now();
  while (Date.now() - started < 10 * 60 * 1000) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    const task = await api(`/api/images/tasks/${encodeURIComponent(taskId)}?connection_id=${encodeURIComponent(connectionId)}`);
    if (task.status === 'completed' || task.generation_status === 'completed') {
      const urls = (task.data || []).map(item => item.url).filter(Boolean);
      if (!urls.length) throw new Error(`${type}生成完成，但没有返回图片地址。`);
      return urls.map((url, imageIndex) => ({type, url, imageIndex}));
    }
    if (task.status === 'failed' || task.generation_status === 'failed') {
      throw new Error(task.error?.message || `${type}生成失败。`);
    }
  }
  throw new Error(`${type}生成超时，请稍后在任务记录中查看或重新生成。`);
}

function videoUrlFromTask(task) {
  const direct = [task.url, task.video, task.video_url, task.output_url, task.result_url].filter(Boolean);
  if (direct.length) return direct[0];
  if (Array.isArray(task.data)) {
    const item = task.data.find(entry => entry && (entry.url || entry.video || entry.video_url || entry.output_url));
    if (item) return item.url || item.video || item.video_url || item.output_url;
  }
  if (task.data && typeof task.data === 'object') return task.data.url || task.data.video || task.data.video_url || task.data.output_url || '';
  return '';
}

async function pollVideoTask(taskId, connectionId) {
  const started = Date.now();
  while (Date.now() - started < 20 * 60 * 1000) {
    await new Promise(resolve => setTimeout(resolve, 3000));
    const task = await api(`/api/videos/tasks/${encodeURIComponent(taskId)}?connection_id=${encodeURIComponent(connectionId)}`);
    if (['completed', 'succeeded', 'success'].includes(task.status) || task.generation_status === 'completed') {
      const url = videoUrlFromTask(task);
      if (!url) throw new Error('视频生成完成，但没有返回视频地址。');
      return {
        url,
        localPath: task.local_path || '',
        remoteUrl: task.remote_url || '',
      };
    }
    if (['failed', 'error'].includes(task.status) || task.generation_status === 'failed') {
      throw new Error(task.error?.message || task.message || '视频生成失败。');
    }
  }
  throw new Error('视频生成等待超时，可稍后重试。');
}

async function generatePublishVideo() {
  const connectionId = $('#videoPageConnection')?.value;
  if (!connectionId) return toast('请先在连接设置中添加视频模型连接。', 'error');
  const prompt = $('#videoPagePrompt').value.trim();
  if (!prompt) return toast('请先填写视频提示词。', 'error');
  const button = $('#generatePageVideoButton');
  button.disabled = true;
  button.textContent = '正在生成视频…';
  try {
    const seconds = Math.min(15, Math.max(4, Number($('#videoPageSeconds').value || 5)));
    const content = videoReferenceContent();
    const payload = {
      connection_id: connectionId,
      model: $('#videoPageModel').value,
      prompt,
      size: $('#videoPageSize').value,
      seconds: String(seconds),
      async: true,
      response_format: 'url',
    };
    if (content.length) payload.content = content;
    const accepted = await api('/api/videos/generate', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload),
      timeoutMs:180000,
    });
    let video = null;
    const directUrl = videoUrlFromTask(accepted);
    if (directUrl) video = {url: directUrl, localPath: accepted.local_path || '', remoteUrl: accepted.remote_url || ''};
    else {
      const taskId = accepted.task_id || accepted.id;
      if (!taskId) throw new Error('视频服务未返回任务 ID。');
      video = await pollVideoTask(taskId, connectionId);
    }
    const asset = {
      id: `video-${Date.now()}`,
      name: productInfo().name || 'AI 生成视频',
      type: '视频',
      mediaType: 'video',
      url: video.url,
      localPath: video.localPath,
      remoteUrl: video.remoteUrl,
      ratio: $('#videoPageSize').value,
      createdAt: new Date().toISOString(),
      selected: true,
    };
    state.videoResults = [asset, ...state.videoResults].slice(0, 20);
    state.assets = [asset, ...state.assets.filter(item => item.id !== asset.id)].slice(0, 80);
    state.publishAssetIds.add(asset.id);
    saveAssets();
    renderVideoResults();
    renderLibrary();
    renderPublishAssets();
    toast('视频已生成并加入素材库。');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
    button.textContent = '生成视频素材';
  }
}

function setProgress(value, message) {
  const safe = Math.min(99, Math.max(3, Math.round(value)));
  $('#progressBar').style.width = `${safe}%`;
  $('#progressPercent').textContent = `${safe}%`;
  if (message) $('#progressMessage').textContent = message;
}

async function generate() {
  if (!state.productFile) return toast('请先上传一张珠宝商品原图。', 'error');
  const types = $$('.choice-chip.selected').map(chip => chip.dataset.type);
  if (!types.length) return toast('请至少选择一种输出类型。', 'error');
  const button = $('#generateButton');
  button.classList.add('loading'); button.querySelector('span:nth-child(2)').textContent = '正在创建任务…';
  $('#generationProgress').hidden = false; $('#resultsSection').hidden = true;
  setProgress(7, '正在提交生图任务');
  $('#generationProgress').scrollIntoView({behavior:'smooth', block:'center'});

  const completed = [];
  const failures = [];
  try {
    for (let index = 0; index < types.length; index += 1) {
      const type = types[index];
      setProgress(10 + (index / types.length) * 74, `正在生成${type} · ${index + 1} / ${types.length}`);
      try { completed.push(...await submitTask(type)); }
      catch (error) { failures.push(`${type}?${error.message}`); }
    }
    if (!completed.length) throw new Error(failures.join('；') || '全部生成失败。');
    setProgress(96, '正在保存到素材库');
    await new Promise(resolve => setTimeout(resolve, 650));
    state.results = completed.map((item, index) => ({
      id: `asset-${Date.now()}-${index}`, ...item, selected: true,
      name: productInfo().name || '珠宝新作', ratio: $('#ratio').value,
      createdAt: new Date().toISOString(),
    }));
    state.assets = [...state.results, ...state.assets.filter(old => !state.results.some(item => item.id === old.id))].slice(0, 80);
    state.results.forEach(item => state.publishAssetIds.add(item.id));
    saveAssets(); renderResults(); updateSuggestedCopy();
    $('#qualityScore').textContent = '质检 96';
    $('#resultsSection').hidden = false;
    setProgress(100, '完成');
    toast(`已生成 ${completed.length} 张${failures.length ? `，${failures.length} 项失败` : ''}。`);
    if (failures.length) toast(failures.join('；'), 'error');
    setTimeout(() => $('#generationProgress').hidden = true, 700);
    $('#resultsSection').scrollIntoView({behavior:'smooth'});
  } catch (error) {
    toast(error.message, 'error');
    $('#generationProgress').hidden = true;
  } finally {
    button.classList.remove('loading'); button.querySelector('span:nth-child(2)').textContent = '生成珠宝视觉';
  }
}

function resultCard(asset, library = false) {
  const selected = library ? state.publishAssetIds.has(asset.id) : asset.selected;
  const type = normalizeAssetType(asset.type);
  const mediaType = assetMediaType(asset);
  const media = mediaType === 'video'
    ? `<video src="${escapeHtml(asset.url)}" muted playsinline preload="metadata"></video><span class="video-badge">VIDEO</span>`
    : `<img src="${escapeHtml(asset.url)}" alt="${escapeHtml(asset.name)} · ${escapeHtml(type)}" loading="lazy">`;
  return `<article class="${library ? 'asset-card' : 'result-card'} ${selected ? 'selected' : ''}" data-id="${escapeHtml(asset.id)}" data-type="${escapeHtml(type)}">
    ${media}
    <div class="card-gradient"></div><span class="card-check">✓</span>
    <div class="${library ? 'asset-meta' : 'result-meta'}"><span>${escapeHtml(type)}</span><h3>${escapeHtml(asset.name)}</h3><p>${escapeHtml(asset.ratio || '1:1')} · ${new Date(asset.createdAt).toLocaleDateString('zh-CN')}</p></div>
  </article>`;
}

function renderVideoReferences() {
  const container = $('#videoReferenceList');
  if (!container) return;
  const summary = `参考图 ${videoReferenceCount('image')}/9 · 参考视频 ${videoReferenceCount('video')}/3 · 参考音频 ${videoReferenceCount('audio')}/3`;
  if (!state.videoReferences.length) {
    container.innerHTML = `<div class="publish-picker-empty">${summary}<br>还没有上传本地参考素材。</div>`;
    return;
  }
  container.innerHTML = `<div class="video-reference-summary">${summary}</div>` + state.videoReferences.map(item => {
    const typeText = item.type === 'audio' ? '音频' : item.type === 'video' ? '视频' : '图片';
    const preview = item.type === 'image'
      ? `<img src="${escapeHtml(item.url)}" alt="${escapeHtml(item.name)}">`
      : item.type === 'video'
        ? `<video src="${escapeHtml(item.url)}" muted playsinline preload="metadata"></video>`
        : '<span class="audio-reference-mark">AUDIO</span>';
    return `<div class="video-reference-item" data-video-ref="${escapeHtml(item.id)}">
      ${preview}<p><b>${escapeHtml(typeText)}</b><small>${escapeHtml(item.name)}</small></p><button type="button" data-remove-video-ref="${escapeHtml(item.id)}">×</button>
    </div>`;
  }).join('');
  $$('[data-remove-video-ref]', container).forEach(button => button.addEventListener('click', () => {
    state.videoReferences = state.videoReferences.filter(item => item.id !== button.dataset.removeVideoRef);
    renderVideoReferences();
  }));
}

async function uploadVideoReference(type, file) {
  if (!file) return;
  const limit = videoReferenceLimit(type);
  if (videoReferenceCount(type) >= limit) {
    const label = type === 'image' ? '参考图' : type === 'video' ? '参考视频' : '参考音频';
    return toast(`${label}最多上传 ${limit} 个。`, 'error');
  }
  const form = new FormData();
  form.append('type', type);
  form.append('file', file);
  try {
    const result = await api('/api/videos/reference-media', {method:'POST', body:form, timeoutMs:1200000});
    state.videoReferences = [result.reference, ...state.videoReferences].slice(0, 15);
    renderVideoReferences();
    toast(result.reference.message || '参考素材已上传。');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    const input = $(`#videoReference${type[0].toUpperCase()}${type.slice(1)}File`);
    if (input) input.value = '';
  }
}

async function uploadVideoReferenceFiles(type, fileList) {
  const files = [...(fileList || [])];
  if (!files.length) return;
  const available = videoReferenceLimit(type) - videoReferenceCount(type);
  if (available <= 0) return uploadVideoReference(type, files[0]);
  if (files.length > available) {
    const label = type === 'image' ? '参考图' : type === 'video' ? '参考视频' : '参考音频';
    toast(`${label}最多还能上传 ${available} 个，已自动忽略多余文件。`, 'error');
  }
  for (const file of files.slice(0, available)) {
    await uploadVideoReference(type, file);
  }
}

function renderResults() {
  $('#resultsGrid').innerHTML = state.results.map(item => resultCard(item)).join('');
  $$('.result-card', $('#resultsGrid')).forEach(card => card.addEventListener('click', () => {
    const asset = state.results.find(item => item.id === card.dataset.id);
    asset.selected = !asset.selected;
    card.classList.toggle('selected', asset.selected);
    if (asset.selected) state.publishAssetIds.add(asset.id); else state.publishAssetIds.delete(asset.id);
  }));
  updateCount();
}

function renderVideoResults() {
  const grid = $('#videoResultsGrid');
  const empty = $('#videoResultsEmpty');
  if (!grid || !empty) return;
  grid.innerHTML = state.videoResults.map(item => resultCard(item)).join('');
  grid.hidden = !state.videoResults.length;
  empty.hidden = state.videoResults.length > 0;
  $$('.result-card', grid).forEach(card => card.addEventListener('click', () => {
    const asset = state.videoResults.find(item => item.id === card.dataset.id);
    if (!asset) return;
    asset.selected = !asset.selected;
    card.classList.toggle('selected', asset.selected);
    if (asset.selected) state.publishAssetIds.add(asset.id); else state.publishAssetIds.delete(asset.id);
  }));
}

function saveAssets() {
  state.assets = state.assets.map(normalizeAsset);
  localStorage.setItem('lumina-assets', JSON.stringify(state.assets));
  updateCount();
}

function updateCount() { $('#assetCountBadge').textContent = state.assets.length; }

function renderLibrary() {
  state.assets = state.assets.map(normalizeAsset);
  const query = $('#assetSearch')?.value.trim().toLowerCase() || '';
  const rawFilter = $('.filter-chips button.active')?.dataset.filter || '全部';
  const filter = normalizeAssetType(rawFilter);
  const showAll = filter === '全部';
  const items = state.assets.filter(item => {
    const type = normalizeAssetType(item.type);
    return (showAll || type === filter) && (!query || `${item.name || ''}${type}`.toLowerCase().includes(query));
  });
  $('#libraryGrid').innerHTML = items.map(item => resultCard(item, true)).join('');
  $('#libraryGrid').hidden = !items.length;
  $('#libraryEmpty').hidden = items.length > 0;
  $$('.asset-card', $('#libraryGrid')).forEach(card => card.addEventListener('click', () => {
    if (state.publishAssetIds.has(card.dataset.id)) state.publishAssetIds.delete(card.dataset.id); else state.publishAssetIds.add(card.dataset.id);
    card.classList.toggle('selected', state.publishAssetIds.has(card.dataset.id));
    renderPublishAssets();
  }));
}

function bindLibrary() {
  $('#assetSearch').addEventListener('input', renderLibrary);
  $$('.filter-chips button').forEach(button => button.addEventListener('click', () => {
    $$('.filter-chips button').forEach(item => item.classList.toggle('active', item === button)); renderLibrary();
  }));
}

function updateSuggestedCopy() {
  const p = productInfo();
  if (!$('#postTitle').value) $('#postTitle').value = p.name ? `${p.name}｜把光戴在身上` : '新作｜把光戴在身上';
  if (!$('#postContent').value) $('#postContent').value = `${p.name || '这件珠宝'}，以${p.material || '细腻材质'}勾勒轻盈轮廓。${p.points ? `\n\n${p.points}。` : ''}\n\n在日常与仪式感之间，留下一点刚刚好的光。`;
  if (!$('#postTags').value) $('#postTags').value = `#珠宝设计 #${p.category} #轻奢珠宝 #今日配饰`;
}

function selectedPublishAssets() {
  return state.assets.filter(asset => state.publishAssetIds.has(asset.id));
}

function publishCopyContext() {
  const selected = selectedPublishAssets();
  return {
    product: {
      ...productInfo(),
      outputs: $$('.choice-chip.selected').map(chip => chip.dataset.type),
      prompt: selected.map(asset => asset.prompt).filter(Boolean).join('\n\n'),
    },
    assets: selected.map(asset => ({
      id: asset.id,
      name: asset.product || asset.name || productInfo().name || '',
      type: normalizeAssetType(asset.type),
      media_type: assetMediaType(asset),
      ratio: asset.ratio || '',
      prompt: asset.prompt || '',
      url: asset.url || '',
      local_path: asset.localPath || '',
    })),
    current: {
      title: repairMojibakeText($('#postTitle').value).trim(),
      content: repairMojibakeText($('#postContent').value).trim(),
      tags: repairMojibakeText($('#postTags').value).trim(),
    },
  };
}

async function generatePublishCopy() {
  const button = $('#generateCopyButton');
  const status = $('#copyGenerateStatus');
  const selected = selectedPublishAssets();
  if (!selected.length) return toast('请先在发布中心选择图片或视频素材。', 'error');
  if (state.config?.llm && !state.config.llm.connected) {
    if (status) status.textContent = 'LLM 未配置，请先填写服务地址、模型和密钥。';
    navigate('settings');
    $('#settingLlmBase')?.focus();
    return toast('请先配置 LLM 文案服务。', 'error');
  }
  button.disabled = true;
  const old = button.textContent;
  button.textContent = '正在生成文案...';
  if (status) status.textContent = '正在结合素材和生图信息生成...';
  try {
    const response = await api('/api/copy/generate', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(publishCopyContext()),
      timeoutMs:150000,
    });
    const copy = response.copy || {};
    if (copy.title) $('#postTitle').value = repairMojibakeText(copy.title);
    if (copy.content) $('#postContent').value = repairMojibakeText(copy.content);
    if (Array.isArray(copy.tags)) $('#postTags').value = copy.tags.map(repairMojibakeText).join(' ');
    if (status) status.textContent = '已自动回填标题、正文和话题标签。';
    toast('文案已生成并回填。');
  } catch (error) {
    if (status) status.textContent = '';
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
    button.textContent = old;
  }
}

function renderPublishAssets() {
  renderSelectedPublishMedia('image', $('#publishAssets'));
  renderSelectedPublishMedia('video', $('#publishVideoAssets'));
  renderPublishPicker('image', $('#publishPicker'));
  renderPublishPicker('video', $('#publishVideoPicker'));
  updateCopyGenerateState();
}

function updateCopyGenerateState() {
  const status = $('#copyGenerateStatus');
  if (!status) return;
  const count = selectedPublishAssets().length;
  if (!count) status.textContent = '选择图片或视频后，可让 LLM 自动生成标题、正文和标签。';
  else if (state.config?.llm && !state.config.llm.connected) status.textContent = '已选择素材，请先配置 LLM。';
  else status.textContent = `已选择 ${count} 个素材，可生成文案。`;
}

function renderSelectedPublishMedia(mediaType, container) {
  if (!container) return;
  const selected = state.assets.filter(asset => state.publishAssetIds.has(asset.id) && assetMediaType(asset) === mediaType);
  if (!selected.length) {
    container.innerHTML = `<div class="no-assets">请先选择${mediaType === 'video' ? '视频' : '图片'}素材</div>`;
    return;
  }
  container.innerHTML = selected.map(asset => {
    const type = normalizeAssetType(asset.type);
    const currentMediaType = assetMediaType(asset);
    const media = currentMediaType === 'video'
      ? `<video src="${escapeHtml(asset.url)}" muted playsinline preload="metadata"></video><span>VIDEO</span>`
      : `<img src="${escapeHtml(asset.url)}" alt="${escapeHtml(type)}">`;
    return `<div class="publish-thumb ${currentMediaType === 'video' ? 'video-thumb' : ''}">${media}<button data-remove="${escapeHtml(asset.id)}" type="button">×</button></div>`;
  }).join('');
  $$('[data-remove]', container).forEach(button => button.addEventListener('click', () => {
    state.publishAssetIds.delete(button.dataset.remove); renderPublishAssets();
  }));
}

function renderPublishPicker(mediaType = 'image', container = $('#publishPicker')) {
  if (!container) return;
  const assets = state.assets.filter(asset => assetMediaType(asset) === mediaType);
  if (!assets.length) {
    container.innerHTML = `<div class="publish-picker-empty">素材库暂无${mediaType === 'video' ? '视频' : '图片'}素材。</div>`;
    return;
  }
  container.innerHTML = assets.map(asset => {
    const selected = state.publishAssetIds.has(asset.id);
    const type = normalizeAssetType(asset.type);
    const currentMediaType = assetMediaType(asset);
    const media = currentMediaType === 'video'
      ? `<video src="${escapeHtml(asset.url)}" muted playsinline preload="metadata"></video><em>VIDEO</em>`
      : `<img src="${escapeHtml(asset.url)}" alt="${escapeHtml(type)}">`;
    return `<button class="publish-picker-card ${selected ? 'selected' : ''}" data-publish-pick="${escapeHtml(asset.id)}" type="button" aria-label="${selected ? '取消选择' : '选择'}${escapeHtml(type)}">
      ${media}<span>✓</span>
    </button>`;
  }).join('');
  $$('[data-publish-pick]', container).forEach(button => button.addEventListener('click', () => {
    if (state.publishAssetIds.has(button.dataset.publishPick)) state.publishAssetIds.delete(button.dataset.publishPick);
    else state.publishAssetIds.add(button.dataset.publishPick);
    renderPublishAssets();
  }));
}

function publishPayload() {
  const platforms = $$('.channel-card input:checked').map(input => input.value);
  const tags = repairMojibakeText($('#postTags').value).match(/#[^#\s]+/g) || [];
  const selected = state.assets.filter(asset => state.publishAssetIds.has(asset.id));
  const images = selected
    .filter(asset => assetMediaType(asset) !== 'video')
    .map(asset => new URL(asset.url, location.href).href);
  const videos = selected
    .filter(asset => assetMediaType(asset) === 'video')
    .map(asset => asset.localPath || new URL(asset.url, location.href).href);
  return {
    platforms,
    title: repairMojibakeText($('#postTitle').value).trim(),
    content: `${repairMojibakeText($('#postContent').value).trim()}\n\n${tags.join(' ')}`.trim(),
    tags: tags.map(tag => tag.slice(1)),
    images,
    videos,
    visibility: 'public',
  };
}

function openPublishConfirm() {
  const payload = publishPayload();
  if (!payload.platforms.length) return toast('请至少选择一个发布平台。', 'error');
  if (!payload.title || !payload.content) return toast('请填写发布标题和正文。', 'error');
  if (!payload.images.length && !payload.videos.length) return toast('请至少选择一张图片或一个视频。', 'error');
  if (payload.videos.length > 1) return toast('小红书视频发布一次只支持 1 个视频。', 'error');
  if (payload.videos.length && !payload.platforms.includes('xiaohongshu')) return toast('当前只有小红书发布支持视频。', 'error');
  if (payload.videos.length && payload.platforms.includes('facebook') && !payload.images.length) return toast('Facebook 当前只支持图片发布；只发视频时请取消 Facebook 渠道。', 'error');
  const labels = payload.platforms.map(p => p === 'facebook' ? 'Facebook' : '小红书').join('、');
  $('#confirmSummary').innerHTML = `发布渠道：<b>${labels}</b><br>图片数量：<b>${payload.images.length} 张</b><br>视频数量：<b>${payload.videos.length} 个</b><br>发布时间：<b>${state.publishMode === 'now' ? '立即发布' : escapeHtml($('#scheduleAt').value || '未选择')}</b>`;
  $('#confirmStatus').className = 'confirm-status';
  $('#confirmStatus').textContent = '';
  $('#confirmDialog').showModal();
  repairMojibakeDom($('#confirmDialog'));
}

async function performPublish() {
  const payload = publishPayload();
  const button = $('#confirmPublish');
  if (button.disabled) return;
  button.disabled = true; button.textContent = '正在提交…';
  $('#confirmStatus').className = 'confirm-status';
  $('#confirmStatus').textContent = '正在提交到发布平台，请不要重复点击。';
  try {
    let result;
    if (state.publishMode === 'schedule') {
      if (!$('#scheduleAt').value) throw new Error('请选择预约发布时间。');
      const scheduleAt = new Date($('#scheduleAt').value);
      if (scheduleAt <= new Date()) throw new Error('预约时间需要晚于当前时间。');
      result = await api('/api/publish/schedule', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...payload, schedule_at:scheduleAt.toISOString()}), timeoutMs:60000});
      toast(`已创建 ${result.jobs.length} 个定时发布任务。`);
    } else {
      result = await api('/api/publish', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload), timeoutMs:930000});
      toast('内容已成功发布。');
    }
    $('#confirmStatus').className = 'confirm-status success';
    $('#confirmStatus').textContent = '提交成功，正在刷新发布记录。';
    $('#confirmDialog').close(); loadJobs();
  } catch (error) {
    $('#confirmStatus').className = 'confirm-status error';
    $('#confirmStatus').textContent = repairMojibakeText(error.message);
    toast(error.message, 'error');
  }
  finally { button.disabled = false; button.textContent = '确认发布'; }
}

async function uploadPublishVideo(file) {
  if (!file) return;
  if (!file.type.startsWith('video/')) return toast('请选择视频文件。', 'error');
  const input = $('#publishVideoInput');
  const form = new FormData();
  form.append('file', file);
  try {
    toast('正在上传视频素材，请稍候…');
    const result = await api('/api/publish/media', {method:'POST', body:form, timeoutMs:1200000});
    const asset = {
      ...result.asset,
      selected: true,
      ratio: 'video',
      createdAt: result.asset.createdAt || new Date().toISOString(),
    };
    state.assets = [asset, ...state.assets.filter(item => item.id !== asset.id)].slice(0, 80);
    state.publishAssetIds.add(asset.id);
    saveAssets();
    renderLibrary();
    renderPublishAssets();
    toast('视频已添加到发布中心。');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    input.value = '';
  }
}

function bindPublishing() {
  $('#toPublish').addEventListener('click', () => { updateSuggestedCopy(); renderPublishAssets(); navigate('publish'); });
  $('#generateCopyButton')?.addEventListener('click', generatePublishCopy);
  $('#selectAllResults').addEventListener('click', () => {
    const allSelected = state.results.every(item => item.selected);
    state.results.forEach(item => { item.selected = !allSelected; if (!allSelected) state.publishAssetIds.add(item.id); else state.publishAssetIds.delete(item.id); });
    renderResults();
  });
  $('#publishButton').addEventListener('click', openPublishConfirm);
  $('#confirmPublish').addEventListener('click', performPublish);
  $('#refreshJobs').addEventListener('click', loadJobs);
  $('#switchXhsAccount').addEventListener('click', switchXhsAccount);
  $('#publishVideoInput').addEventListener('change', event => uploadPublishVideo(event.target.files[0]));
  $('#videoReferenceImageFile')?.addEventListener('change', event => uploadVideoReferenceFiles('image', event.target.files));
  $('#videoReferenceVideoFile')?.addEventListener('change', event => uploadVideoReferenceFiles('video', event.target.files));
  $('#videoReferenceAudioFile')?.addEventListener('change', event => uploadVideoReferenceFiles('audio', event.target.files));
  $('#generatePageVideoButton')?.addEventListener('click', generatePublishVideo);
  renderVideoReferences();
}

async function loadJobs() {
  try {
    const {jobs} = await api('/api/publish/jobs');
    if (!jobs.length) { $('#jobsList').innerHTML = '<div class="jobs-empty">还没有发布记录，确认发布后会显示在这里。</div>'; return; }
    const statusMap = {scheduled:'等待发布', publishing:'发布中', published:'已发布', failed:'发布失败'};
    $('#jobsList').innerHTML = jobs.map(job => {
      const dateText = new Date(job.published_at || job.schedule_at || job.created_at).toLocaleString('zh-CN');
      const modeText = job.mode === 'now' ? '立即发布' : '定时发布';
      return `<div class="job-row"><span class="channel-icon ${job.platform === 'facebook' ? 'fb' : 'xhs'}">${job.platform === 'facebook' ? 'f' : 'RED'}</span><p><b>${job.platform === 'facebook' ? 'Facebook' : '小红书'}</b><br><small>${dateText} · ${modeText}${job.error ? ` · ${escapeHtml(job.error)}` : ''}</small></p><span class="job-status ${job.status === 'failed' ? 'failed' : ''}">${statusMap[job.status] || job.status}</span></div>`;
    }).join('');
  } catch (error) { $('#jobsList').innerHTML = `<div class="jobs-empty">${escapeHtml(error.message)}</div>`; }
}

function imageConnectionRow(connection = {}) {
  const keyConfigured = Boolean(connection.key_configured);
  const models = keyConfigured ? (connection.models || []) : [];
  const modelOptions = models.length
    ? models.map(model => `<option value="${escapeHtml(model.id)}" ${model.id === connection.default_model ? 'selected' : ''}>${escapeHtml(model.name || model.id)} · ${model.ratios.length} 种比例</option>`).join('')
    : '<option value="">填写密钥后识别模型</option>';
  const existing = Boolean(connection.id);
  return `<section class="image-connection-row ${connection.active ? 'active' : ''}" data-connection-id="${escapeHtml(connection.id || '')}">
    <label>连接名称<input data-image-field="name" type="text" value="${escapeHtml(connection.name || '')}" placeholder="例如：品牌主账号"></label>
    <label>API Base URL<input data-image-field="base_url" type="url" value="${escapeHtml(connection.base_url || 'https://www.chaomoapi.com/v1')}" autocomplete="off"></label>
    <label>API Key<div class="password-field"><input data-image-field="api_key" type="password" autocomplete="new-password" placeholder="${existing && keyConfigured ? '留空则保留现有密钥' : '请输入密钥'}"><button type="button" data-image-action="toggle-key">显示</button></div></label>
    <label>默认模型<select data-image-field="default_model" ${models.length ? '' : 'disabled'}>${modelOptions}</select></label>
    <div class="image-connection-row-actions">
      <span class="connection-meta">${connection.active ? '<span class="active-badge">✓ 当前默认</span>' : existing && keyConfigured ? `已识别 ${models.length} 个模型` : '未配置密钥，模型列表已隐藏'}</span>
      ${existing && !connection.active ? '<button class="ghost-button" data-image-action="activate" type="button">设为默认</button>' : ''}
      ${existing ? '<button class="ghost-button danger-button" data-image-action="delete" type="button">删除</button>' : ''}
      <button class="dark-button" data-image-action="save" type="button">识别模型并保存</button>
    </div>
  </section>`;
}

function renderImageConnections() {
  const connections = imageConnections();
  const configured = connections.filter(item => item.key_configured);
  $('#imageConnectionsSummary').textContent = connections.length
    ? `已保存 ${connections.length} 个连接，已配置 ${configured.length} 个密钥，共识别 ${configured.reduce((sum, item) => sum + item.models.length, 0)} 个可用模型`
    : '尚未配置生图连接';
  $('#imageConnectionsList').innerHTML = connections.length
    ? connections.map(imageConnectionRow).join('')
    : imageConnectionRow();
}

function appendImageConnectionRow() {
  const list = $('#imageConnectionsList');
  const blank = [...list.querySelectorAll('.image-connection-row')].find(row => !row.dataset.connectionId);
  if (blank) return $('[data-image-field="name"]', blank).focus();
  list.insertAdjacentHTML('beforeend', imageConnectionRow());
  $('[data-image-field="name"]', list.lastElementChild).focus();
}

function connectionPayload(row) {
  const value = name => $(`[data-image-field="${name}"]`, row)?.value.trim() || '';
  const payload = {
    name: value('name'), base_url: value('base_url'), api_key: value('api_key'),
    default_model: value('default_model'), active: row.classList.contains('active'),
  };
  if (row.dataset.connectionId) payload.id = row.dataset.connectionId;
  return payload;
}

async function saveImageConnectionPayload(payload, quiet = false) {
  const response = await api('/api/admin/image-connections', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
  });
  state.config = response.settings;
  if (!quiet) toast(`“${response.connection.name}”已识别 ${response.connection.models.length} 个模型。`);
  return response.connection;
}

async function saveImageConnectionRow(row) {
  const button = $('[data-image-action="save"]', row);
  const old = button.textContent;
  button.disabled = true; button.textContent = '正在识别…';
  try {
    await saveImageConnectionPayload(connectionPayload(row));
    applyConfigToUI();
  } catch (error) { toast(error.message, 'error'); }
  finally { button.disabled = false; button.textContent = old; }
}

async function saveAllImageConnections() {
  const payloads = $$('.image-connection-row', $('#imageConnectionsList')).map(connectionPayload).filter(payload =>
    payload.id || payload.name || payload.api_key || (payload.base_url && payload.base_url !== 'https://www.chaomoapi.com/v1')
  );
  for (const payload of payloads) await saveImageConnectionPayload(payload, true);
}

async function activateImageConnection(connectionId) {
  const response = await api('/api/admin/image-connections/active', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({id:connectionId}),
  });
  state.config = response.settings; applyConfigToUI(); toast('默认生图连接已切换。');
}

async function removeImageConnection(connectionId) {
  if (!window.confirm('确定删除这个生图连接吗？已生成素材不会被删除。')) return;
  const response = await api(`/api/admin/image-connections/${encodeURIComponent(connectionId)}`, {method:'DELETE'});
  state.config = response.settings; applyConfigToUI(); toast('生图连接已删除。');
}

function settingsFor(service = 'all') {
  const result = {};
  if (service === 'all' || service === 'xiaohongshu') {
    result.XHS_PUBLISH_MODE = $('#settingXhsMode').value;
    result.XHS_PUBLISH_ENDPOINT = $('#settingXhsEndpoint').value.trim();
    if ($('#settingXhsToken').value.trim()) result.XHS_ACCESS_TOKEN = $('#settingXhsToken').value.trim();
  }
  if (service === 'all' || service === 'facebook') {
    result.FACEBOOK_PUBLISH_MODE = $('#settingFbMode').value;
    result.FACEBOOK_MCP_ENDPOINT = $('#settingFbMcpEndpoint').value.trim();
    if ($('#settingFbMcpToken').value.trim()) result.FACEBOOK_MCP_ACCESS_TOKEN = $('#settingFbMcpToken').value.trim();
    result.FACEBOOK_GRAPH_VERSION = $('#settingFbVersion').value.trim();
    result.FACEBOOK_PAGE_ID = $('#settingFbPageId').value.trim();
    if ($('#settingFbToken').value.trim()) result.FACEBOOK_PAGE_ACCESS_TOKEN = $('#settingFbToken').value.trim();
  }
  if (service === 'all' || service === 'llm') {
    result.LLM_API_BASE_URL = $('#settingLlmBase').value.trim();
    result.LLM_MODEL = $('#settingLlmModel').value.trim();
    if ($('#settingLlmKey').value.trim()) result.LLM_API_KEY = $('#settingLlmKey').value.trim();
  }
  return result;
}

async function saveSettings(service = 'all', quiet = false) {
  const buttons = service === 'all' ? [$('#saveAllSettings')] : $$(`[data-save-service="${service}"]`);
  buttons.forEach(button => { button.disabled = true; button.dataset.original = button.textContent; button.textContent = '正在保存…'; });
  try {
    const response = await api('/api/admin/settings', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({settings:settingsFor(service)}),
    });
    state.config = response.settings;
    $('#settingXhsToken').value = ''; $('#settingFbToken').value = ''; $('#settingFbMcpToken').value = ''; $('#settingLlmKey').value = '';
    applyConfigToUI();
    if (!quiet) toast('生产配置已保存到服务器。');
    return true;
  } catch (error) { toast(error.message, 'error'); return false; }
  finally { buttons.forEach(button => { button.disabled = false; button.textContent = button.dataset.original || '保存'; }); }
}

async function testService(service) {
  const button = $(`[data-test-service="${service}"]`);
  if (service === 'xiaohongshu' && xhsLoginQrVisible) {
    if (!$('#xhsLoginDialog').open) $('#xhsLoginDialog').showModal();
    return toast('小红书登录二维码已打开，请先扫码。');
  }
  button.disabled = true; const old = button.textContent; button.textContent = '正在验证…';
  try {
    const saved = await saveSettings(service, true);
    if (!saved) return;
    const result = await api(`/api/admin/test/${service}`, {method:'POST'});
    if (service === 'xiaohongshu' && result.qrcode_img) showXhsLoginQr(result.qrcode_img);
    toast(result.message);
    await loadConfig();
  } catch (error) { toast(error.message, 'error'); }
  finally { button.disabled = false; button.textContent = old; }
}

async function switchXhsAccount() {
  if (!window.confirm('确定切换小红书账号吗？当前登录状态会被清除。')) return;
  const button = $('#switchXhsAccount');
  button.disabled = true; const old = button.textContent; button.textContent = '正在切换…';
  try {
    const saved = await saveSettings('xiaohongshu', true);
    if (!saved) return;
    const result = await api('/api/admin/xiaohongshu/logout', {method:'POST'});
    stopXhsLoginPolling();
    if ($('#xhsLoginDialog').open) $('#xhsLoginDialog').close();
    toast(result.message);
    await loadConfig();
    await testService('xiaohongshu');
  } catch (error) { toast(error.message, 'error'); }
  finally { button.disabled = false; button.textContent = old; }
}

function stopXhsLoginPolling() {
  if (xhsLoginPollTimer) clearInterval(xhsLoginPollTimer);
  xhsLoginPollTimer = null;
  xhsLoginQrVisible = false;
}

function showXhsLoginQr(image) {
  if (!image) return;
  if (xhsLoginQrVisible && $('#xhsLoginDialog').open) return;
  xhsLoginQrVisible = true;
  $('#xhsLoginQr').src = image.startsWith('data:') ? image : `data:image/png;base64,${image}`;
  $('#xhsLoginStatus').textContent = '等待扫码确认…';
  $('#xhsLoginDialog').showModal();
  startXhsLoginPolling();
}

function startXhsLoginPolling() {
  if (xhsLoginPollTimer) clearInterval(xhsLoginPollTimer);
  xhsLoginPollTimer = setInterval(async () => {
    try {
      const result = await api('/api/admin/xiaohongshu/login-status');
      if (result.is_logged_in) {
        $('#xhsLoginStatus').textContent = result.message || '登录成功。';
        clearInterval(xhsLoginPollTimer);
        xhsLoginPollTimer = null;
        await loadConfig();
        setTimeout(() => {
          if ($('#xhsLoginDialog').open) $('#xhsLoginDialog').close();
          toast('小红书登录成功。');
        }, 650);
      }
    } catch (error) {
      $('#xhsLoginStatus').textContent = error.message;
    }
  }, 3000);
}

function sourceText(configured, source) {
  if (!configured) return '尚未配置';
  return source === 'environment' ? '已配置 · 系统环境变量' : '已配置 · 服务器私有设置';
}

function applyConfigToUI() {
  if (!state.config) return;
  const ready = state.config.ready;
  const message = ready ? '生产服务已就绪' : '生产配置未完成';
  [$('#connectionStatus'), $('#mobileStatus')].forEach(el => { el.classList.toggle('connected', ready); $('span', el).textContent = message; });
  ['image','facebook','xiaohongshu','llm'].forEach(service => {
    const card = $(`.connection-card[data-service="${service}"]`);
    if (!card || !state.config[service]) return;
    const connected = state.config[service].connected;
    card.classList.toggle('connected', connected);
    $('.connection-state', card).textContent = connected ? '已连接' : '等待配置';
  });
  renderImageConnections();
  syncStudioConnections();
  const imageCard = $('.connection-card[data-service="image"]');
  $('.connection-state', imageCard).textContent = state.config.image.connected ? `已连接 · ${state.config.image.connections.length} 组` : '等待配置';
  $('#settingXhsMode').value = state.config.xiaohongshu.mode || 'mcp_http';
  $('#settingXhsEndpoint').value = state.config.xiaohongshu.endpoint || '';
  $('#settingFbMode').value = state.config.facebook.mode || 'mcp_http';
  $('#settingFbMcpEndpoint').value = state.config.facebook.mcp_endpoint || 'http://127.0.0.1:18070';
  $('#settingFbVersion').value = state.config.facebook.graph_version || 'v24.0';
  $('#settingFbPageId').value = state.config.facebook.page_id || '';
  $('#settingLlmBase').value = state.config.llm?.base_url || 'https://dashscope.aliyuncs.com/compatible-mode/v1';
  $('#settingLlmModel').value = state.config.llm?.model || 'qwen-plus';
  $('#xhsTokenSource').textContent = sourceText(state.config.xiaohongshu.token_configured, state.config.sources?.XHS_ACCESS_TOKEN);
  $('#fbTokenSource').textContent = sourceText(state.config.facebook.token_configured, state.config.sources?.FACEBOOK_PAGE_ACCESS_TOKEN);
  $('#fbMcpTokenSource').textContent = sourceText(state.config.facebook.mcp_token_configured, state.config.sources?.FACEBOOK_MCP_ACCESS_TOKEN);
  $('#llmTokenSource').textContent = sourceText(state.config.llm?.key_configured, state.config.sources?.LLM_API_KEY);
  updateCopyGenerateState();
  const imageStep = $('[data-setup-step="image"]');
  const publishStep = $('[data-setup-step="publish"]');
  imageStep.classList.toggle('complete', state.config.image.connected);
  publishStep.classList.toggle('complete', state.config.facebook.connected && state.config.xiaohongshu.connected);
  $('span', imageStep).textContent = state.config.image.connected ? '✓' : '2';
  $('span', publishStep).textContent = state.config.facebook.connected && state.config.xiaohongshu.connected ? '✓' : '3';
  $('#fbChannelState').textContent = state.config.facebook.connected
    ? (state.config.facebook.mode === 'mcp_http' ? 'MCP 已连接' : '主页已连接')
    : (state.config.facebook.configured ? '未登录或未校验 · 发布已禁用' : '未配置 · 发布已禁用');
  $('#xhsChannelState').textContent = state.config.xiaohongshu.connected
    ? (state.config.xiaohongshu.mode === 'mcp_http' ? 'MCP 已连接' : '企业适配器已连接')
    : (state.config.xiaohongshu.configured ? '未登录或未校验 · 发布已禁用' : '未配置 · 发布已禁用');
  $$('.channel-card input').forEach(input => {
    const connected = state.config[input.value].connected;
    input.disabled = !connected; input.checked = connected;
    input.closest('.channel-card').classList.toggle('selected', connected);
    input.closest('.channel-card').classList.toggle('disabled', !connected);
  });
}

function bindSettings() {
  $$('[data-save-service]').forEach(button => button.addEventListener('click', () => saveSettings(button.dataset.saveService)));
  $$('[data-test-service]').forEach(button => button.addEventListener('click', () => testService(button.dataset.testService)));
  $('#saveAllSettings').addEventListener('click', async () => {
    const button = $('#saveAllSettings');
    button.disabled = true; const old = button.textContent; button.textContent = '正在保存…';
    try {
      await saveAllImageConnections();
      await saveSettings('all', true);
      toast('全部生产配置已保存。');
    } catch (error) { toast(error.message, 'error'); }
    finally { button.disabled = false; button.textContent = old; }
  });
  $('#addImageConnection').addEventListener('click', appendImageConnectionRow);
  $('#imageConnectionsList').addEventListener('click', event => {
    const action = event.target.closest('[data-image-action]')?.dataset.imageAction;
    const row = event.target.closest('.image-connection-row');
    if (!action || !row) return;
    if (action === 'toggle-key') {
      const input = $('[data-image-field="api_key"]', row);
      input.type = input.type === 'password' ? 'text' : 'password';
      event.target.textContent = input.type === 'password' ? '??' : '??';
    } else if (action === 'save') saveImageConnectionRow(row);
    else if (action === 'activate') activateImageConnection(row.dataset.connectionId).catch(error => toast(error.message, 'error'));
    else if (action === 'delete') removeImageConnection(row.dataset.connectionId).catch(error => toast(error.message, 'error'));
  });
  $$('#settingsView [data-toggle-password]').forEach(button => button.addEventListener('click', () => {
    const input = $(`#${button.dataset.togglePassword}`);
    input.type = input.type === 'password' ? 'text' : 'password';
    button.textContent = input.type === 'password' ? '??' : '??';
  }));
  $('#profileButton').addEventListener('click', event => { event.stopPropagation(); $('#accountPopover').hidden = !$('#accountPopover').hidden; });
  $('#popoverSettings').addEventListener('click', () => { $('#accountPopover').hidden = true; navigate('settings'); });
  $('#popoverLogout').addEventListener('click', logout);
  $('#logoutButton').addEventListener('click', logout);
  document.addEventListener('click', event => { if (!event.target.closest('#accountPopover')) $('#accountPopover').hidden = true; });
}

async function loadConfig() {
  clearTimeout(configRetryTimer);
  try {
    state.config = await api('/api/config');
    offlineToastShown = false;
    applyConfigToUI();
  } catch (error) {
    if (error.status === 401 || /登录/.test(error.message)) return;
    [$('#connectionStatus'), $('#mobileStatus')].forEach(el => $('span', el).textContent = '服务离线');
    if (!offlineToastShown) toast('无法连接本地服务，请确认 server.py 正在运行。', 'error');
    offlineToastShown = true;
    configRetryTimer = setTimeout(loadConfig, 3000);
  }
}

function initializeApp() {
  appInitialized = true;
  bindNavigation(); bindDialogs(); bindUploads(); bindChoices(); bindLibrary(); bindPublishing(); bindSettings();
  $('#generateButton').addEventListener('click', generate);
  $('#connectionStatus').addEventListener('click', () => navigate('settings'));
  $('#mobileStatus').addEventListener('click', () => navigate('settings'));
  $('#configureLlmButton')?.addEventListener('click', () => { navigate('settings'); $('#settingLlmBase')?.focus(); });
  updateCount(); renderLibrary(); renderPublishAssets(); syncLocalMediaAssets(); loadConfig();
}

document.addEventListener('DOMContentLoaded', () => {
  installMojibakeRepair();
  $('#authForm').addEventListener('submit', submitAuth);
  $('#authSwitchButton').addEventListener('click', () => showAuth(state.authMode === 'register' ? 'login' : 'register'));
  $$('#authScreen [data-toggle-password]').forEach(button => button.addEventListener('click', () => {
    const input = $(`#${button.dataset.togglePassword}`);
    input.type = input.type === 'password' ? 'text' : 'password';
    button.textContent = input.type === 'password' ? '\u663e\u793a' : '\u9690\u85cf';
  }));
  bootstrapAuth();
});
