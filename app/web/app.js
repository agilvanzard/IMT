// 前端逻辑
const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
let REGION = [];
let curMobile = null;

// ---------- API ----------
// 单设备登录限制错误标记：检测到后自动触发重新登录
function isKickoffError(r) {
  if (!r) return false;
  const msg = r.message || "";
  const remoteCode = r.remote && r.remote.code;
  return msg.indexOf("同一账号仅限") >= 0 || msg.indexOf("已在其他设备登录") >= 0 || remoteCode === 4013;
}
function extractMobileFromPath(path) {
  const m = path.match(/\/api\/account\/(1\d{10})\//);
  return m ? m[1] : "";
}
let kickoffHandled = {};  // 防止同一账号重复弹窗
async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  try {
    const r = await fetch(path, opt);
    let data;
    try { data = await r.json(); }
    catch (e) { return { ok: false, message: "服务响应异常（非 JSON）" }; }
    // 平台维护/更新公告：强制退出到登录页
    if (r.status === 503 || (data && data.maintenance === true)) {
      window.location.href = '/login.html?maintenance=1';
      return { ok: false, message: (data && (data.msg || data.message)) || "平台更新中" };
    }
    // 未登录：自动跳转登录页面
    if (r.status === 401 || (data && (data.need_login || (data.ok === false && (data.msg === "未登录" || data.message === "未登录"))))) {
      // 已在登录页就不再跳转（避免与首页的登录守卫形成无限刷新循环）
      if (!/\/login\.html/.test(location.pathname)) {
        window.location.href = '/login.html';
      }
      return { ok: false, message: "未登录" };
    }
    // 单设备登录限制：只提示，不弹重登框
    if (isKickoffError(data)) {
      toast("该账号已在其他设备登录", "err");
    }
    // 错误类型识别
    const errMsg = (data && (data.message || data.msg)) || "";
    if (!data.ok) {
      // token expired：登录过期，不标记为已注销
      if (errMsg.indexOf("token expired") >= 0) {
        toast("登录已过期，请重新登录该账号", "err");
      }
      // invalid userId：账号已注销（明确的注销信号）
      if (errMsg.indexOf("invalid userId") >= 0) {
        const mobile = extractMobileFromPath(path);
        if (mobile) {
          // 标记账号为已注销
          const acc = allAccounts.find(a => a.mobile === mobile);
          if (acc) {
            acc.cancelled = true;
            acc.cancelledReason = errMsg;
          }
          // 异步保存到后端并刷新列表
          (async () => {
            try {
              await post("/api/accounts/mark-cancelled", { mobile: mobile, reason: errMsg });
            } catch (e) {}
            loadAccounts();
          })();
          toast("该账号已注销，需重新登录", "err");
        }
      }
      // retrieve token failed：token验证失败，可能是过期或临时问题，不标记为已注销
      if (errMsg.indexOf("retrieve token failed") >= 0) {
        toast("登录验证失败，请重新登录该账号", "err");
      }
    }
    return data;
  } catch (e) {
    return { ok: false, message: "网络请求失败：" + (e.message || e) };
  }
}
const get = (p) => api("GET", p);
const post = (p, b) => api("POST", p, b || {});
const del = (p) => api("DELETE", p);

// ---------- toast / modal ----------
let toastTimer;
function toast(msg, type = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show " + type;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 2600);
}
function openModal(id) { $("#" + id).classList.add("show"); }
function closeModal(el) { el.classList.remove("show"); }
// 事件委托：所有[data-close]按钮（包括动态创建的）都能关闭弹窗
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-close]");
  if (btn) {
    const mask = btn.closest(".modal-mask");
    if (mask) {
      mask.classList.remove("show");
      // 批量操作弹框关闭时刷新账号列表
      if (mask.id === "batchOpsModal") {
        loadAccounts();
      }
    }
  }
});

// ---------- 账号列表 ----------
function esc(s) { return (s == null ? "" : String(s)).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function fmtTime(ts) {
  if (!ts) return "-";
  const d = new Date(ts);
  const p = (n) => (n < 10 ? "0" + n : n);
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function verifyBadge(a) {
  if (a.verifyStatus === 1) {
    var nm = a.userName ? '<span class="badge name">' + esc(a.userName) + '</span>' : '';
    return '<span class="badge-group"><span class="badge ok">已实名</span>' + nm + '</span>';
  }
  if (a.verifyStatus === 0) return '<span class="badge-group"><span class="badge no">未实名</span></span>';
  return '<span class="badge-group"><span class="badge">未知</span></span>';
}
function tokenBadge(a) {
  if (!a.tokenAlive) return '<span class="badge off">登录已过期</span>';
  const d = a.tokenDaysLeft;
  const cls = d < 7 ? "off" : (d < 30 ? "no" : "ok");
  return `<span class="badge ${cls}">Token 剩 ${d}天</span>`;
}
function kickedBadge(a) {
  if (a.kicked || a.kickedOut) return '<span class="badge kicked" title="已在其他设备登录">已被顶号</span>';
  return '';
}
function cancelledBadge(a) {
  if (a.cancelled) return '<span class="badge cancelled" title="账号已注销，需重新登录">已注销</span>';
  return '';
}
let allAccounts = [];
let currentGroup = '__all__'; // 当前选中的分组：__all__=全部，__ungrouped__=未分组，其他=分组名
let currentStatus = ''; // 当前状态过滤：''=全部，valid=在线，expired=已过期，cancelled=已注销
let allGroups = []; // 所有用户创建的分组
let selectedExportPhones = new Set(); // 主页勾选的账号（用于导出）

// ========== 账号分组管理 ==========
async function loadGroups() {
  try {
    const r = await get('/api/groups');
    if (r.ok) {
      allGroups = r.data.groups || [];
      // 更新计数
      const countAll = document.getElementById('countAll');
      const countUngrouped = document.getElementById('countUngrouped');
      if (countAll) countAll.textContent = r.data.total || 0;
      if (countUngrouped) countUngrouped.textContent = r.data.ungrouped || 0;
      renderGroups();
      // 分组加载完成后重新渲染卡片，确保分组下拉框显示分组列表
      if (allAccounts.length > 0) {
        const raw = ($("#searchInput").value || "").trim();
        if (raw) {
          filterAccounts();
        } else {
          renderAccounts(applyStatusFilter(applyGroupFilter(allAccounts)));
        }
      }
    }
  } catch(e) {}
}

function renderGroups() {
  const list = document.getElementById('groupsList');
  if (!list) return;
  // 保留默认的两个分组按钮
  const defaultBtns = list.querySelectorAll('.group-item[data-group="__all__"], .group-item[data-group="__ungrouped__"]');
  // 清除用户分组按钮
  list.querySelectorAll('.group-item.user-group').forEach(el => el.remove());
  // 添加用户分组，支持拖拽排序
  let dragSrcEl = null;
  allGroups.forEach(grp => {
    const btn = document.createElement('button');
    btn.className = 'group-item user-group' + (currentGroup === grp.name ? ' active' : '');
    btn.dataset.group = grp.name;
    btn.draggable = true;
    btn.title = '拖拽可调整分组顺序';
    btn.innerHTML = '📂 ' + esc(grp.name) + ' <span class="group-count">' + (grp.count || 0) + '</span>' +
      '<span class="group-edit" title="重命名分组" onclick="event.stopPropagation();renameGroup(\'' + grp.name.replace(/'/g, "\\'") + '\')">✏️</span>' +
      '<span class="group-del" title="删除分组" onclick="event.stopPropagation();deleteGroup(\'' + grp.name.replace(/'/g, "\\'") + '\')">✕</span>';
    btn.onclick = () => selectGroup(grp.name);
    // 拖拽排序事件
    btn.ondragstart = (e) => {
      dragSrcEl = btn;
      e.dataTransfer.effectAllowed = 'move';
      btn.style.opacity = '0.4';
    };
    btn.ondragend = () => {
      btn.style.opacity = '1';
      // 拖完自动保存新顺序到后端，同时更新本地allGroups数组顺序
      const newOrder = Array.from(list.querySelectorAll('.user-group')).map(el => el.dataset.group);
      // 先把allGroups按新顺序重排
      const newGroupsArr = [];
      newOrder.forEach(gname => {
        const old = allGroups.find(g => g.name === gname);
        if (old) newGroupsArr.push(old);
      });
      allGroups = newGroupsArr;
      post('/api/groups/sort', { order: newOrder });
    };
    btn.ondragover = (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      if (dragSrcEl !== btn) {
        const rect = btn.getBoundingClientRect();
        const midY = rect.top + rect.height / 2;
        if (e.clientY < midY) {
          list.insertBefore(dragSrcEl, btn);
        } else {
          list.insertBefore(dragSrcEl, btn.nextSibling);
        }
      }
    };
    list.appendChild(btn);
  });
  // 更新默认按钮的active状态
  defaultBtns.forEach(btn => {
    btn.classList.toggle('active', currentGroup === btn.dataset.group);
  });
}

function selectGroup(group) {
  currentGroup = group;
  renderGroups();
  // 重新渲染账号列表（应用分组+状态筛选）
  const raw = ($("#searchInput").value || "").trim();
  if (raw) {
    filterAccounts();
  } else {
    renderAccounts(applyStatusFilter(applyGroupFilter(allAccounts)));
  }
}

async function createGroup() {
  const name = prompt('请输入分组名称：');
  if (!name || !name.trim()) return;
  const r = await post('/api/groups', { name: name.trim() });
  if (r.ok) {
    toast('分组创建成功', 'ok');
    await loadGroups();
  } else {
    toast(r.message || '创建失败', 'err');
  }
}

async function renameGroup(oldName) {
  const newName = prompt('请输入新的分组名称：', oldName);
  if (!newName || !newName.trim() || newName.trim() === oldName) return;
  const r = await post('/api/groups/rename', { oldName: oldName, newName: newName.trim() });
  if (r.ok) {
    toast('分组重命名成功', 'ok');
    if (currentGroup === oldName) currentGroup = newName.trim();
    await loadGroups();
    await loadAccounts();
  } else {
    toast(r.message || '重命名失败', 'err');
  }
}

async function deleteGroup(name) {
  if (!confirm('确定删除分组"' + name + '"吗？\n（分组下的账号不会被删除，会移到未分组）')) return;
  const r = await fetch('/api/groups/' + encodeURIComponent(name), { method: 'DELETE' });
  const data = await r.json();
  if (data.ok) {
    toast('分组已删除', 'ok');
    if (currentGroup === name) currentGroup = '__all__';
    await loadGroups();
    await loadAccounts();
  } else {
    toast(data.message || '删除失败', 'err');
  }
}

async function setAccountGroup(mobile, group) {
  const r = await post('/api/account/' + mobile + '/group', { group: group || '' });
  if (r.ok) {
    toast('分组设置成功', 'ok');
    await loadGroups();
    await loadAccounts();
  } else {
    toast(r.message || '设置失败', 'err');
  }
}

async function loadAccounts() {
  const r = await get("/api/accounts");
  allAccounts = r.data || [];
  // 新账号排最前面，然后按登录时间降序
  allAccounts.sort((a, b) => {
    // 没有登录时间的新账号排最前面
    const aNew = !a.lastLoginTime ? 1 : 0;
    const bNew = !b.lastLoginTime ? 1 : 0;
    if (aNew !== bNew) return bNew - aNew;
    return (b.lastLoginTime || 0) - (a.lastLoginTime || 0);
  });
  // 如果搜索框有内容，加载后自动过滤，保留搜索结果
  const raw = ($("#searchInput").value || "").trim();
  if (raw) {
    filterAccounts();
  } else {
    renderAccounts(applyStatusFilter(applyGroupFilter(allAccounts)));
  }
  updateStats();
  // 刷新后保持统计标签高亮
  document.querySelectorAll('.sidebar-stat').forEach(el => {
    el.classList.toggle('status-active', el.getAttribute('data-status') === currentStatus);
  });
}
function updateStats() {
  const total = allAccounts.length;
  const cancelled = allAccounts.filter(a => a.cancelled).length;
  // 在线 = tokenAlive 且 未注销（和之前逻辑完全一致）
  const valid = allAccounts.filter(a => a.tokenAlive && !a.cancelled).length;
  // 顶号数：单独统计，不占用在线口径
  const kicked = allAccounts.filter(a => a.kicked).length;
  // 未实名：verifyStatus 不等于1的都算（和卡片显示一致）
  const noRealname = allAccounts.filter(a => a.verifyStatus !== 1).length;
  // 过期 = 总账号 - 注销 - 在线（和之前逻辑完全一致）
  const expired = total - cancelled - valid;
  const t = document.getElementById("statTotal");
  const v = document.getElementById("statValid");
  const e = document.getElementById("statExpired");
  const c = document.getElementById("statCancelled");
  const k = document.getElementById("statKicked");
  const nr = document.getElementById("statNoRealname");
  if (t) t.textContent = total;
  if (v) v.textContent = valid;
  if (e) e.textContent = expired;
  if (c) c.textContent = cancelled;
  if (k) k.textContent = kicked;
  if (nr) nr.textContent = noRealname;
}
// ========== 批量操作通用解析（支持多种分隔符） ==========
// 字段分隔符：半角减号-、全角减号－、各种破折号/连字符(U+2010~U+2015)、逗号,、中文逗号，、制表符、空格
const BATCH_FIELD_SEP = /[-\u2010\u2011\u2012\u2013\u2014\u2015\uff0d,\uff0c\t]+|\s+/g;
// 行分隔符：换行、回车
const BATCH_LINE_SEP = /[\n\r]+/g;

// 解析批量地址行：手机号-收货人-收货手机-详细地址（地址可包含分隔符）
function parseBatchAddrLine(line) {
  const parts = line.split(BATCH_FIELD_SEP).map(s => s.trim()).filter(s => s);
  if (parts.length < 4) return null;
  return { mobile: parts[0], name: parts[1], addrMobile: parts[2], address: parts.slice(3).join(' ') };
}
// 解析批量实名/找回行：手机号-姓名-身份证号
function parseBatchIdLine(line) {
  const parts = line.split(BATCH_FIELD_SEP).map(s => s.trim()).filter(s => s);
  if (parts.length < 3) return null;
  return { mobile: parts[0], name: parts[1], idcode: parts[2] };
}
// 拆分成多行（支持换行分隔）
function splitBatchLines(text) {
  return text.split(BATCH_LINE_SEP).map(l => l.trim()).filter(l => l);
}
// ====================================================================
let renderCount = 50; // 初始只渲染50个，滚动到底部自动加载后面的
function renderAccounts(list) {
  const grid = $("#cardGrid");
  const raw = ($("#searchInput").value || "").trim();

  const kwCount = raw ? raw.split(/[\n,，\s]+/).filter((k) => k.trim()).length : 0;
  if (list.length) {
    $("#emptyTip").style.display = "none";
  } else {
    $("#emptyTip").style.display = "block";
    $("#emptyTip").textContent = raw
      ? `未找到匹配的账号（搜索了 ${kwCount} 个关键词）`
      : "暂无账号，点击右上角「添加账号」登录，或「导入账号」粘贴账号串。";
  }
  // 只渲染前renderCount个，避免1800个账号一次性渲染卡浏览器
  const renderList = list.slice(0, renderCount);
  currentAccounts = list;
  // 列表模式
  if (viewMode === 'list') {
    renderListMode(list);
    updateSelectAllButtonState();
    return;
  }
  // 卡片模式：恢复自动多列
  grid.style.gridTemplateColumns = "";
  grid.innerHTML = renderList.map((a) => `
    <div class="acc-card ${selectedExportPhones.has(a.mobile) ? 'acc-card-selected' : ''}" data-mobile="${a.mobile}">
      <div class="acc-head">
        <div style="display:flex;align-items:center;gap:8px">
          <input type="checkbox" class="acc-select-cb" data-mobile="${a.mobile}" ${selectedExportPhones.has(a.mobile) ? 'checked' : ''} title="勾选用于批量导出">
          <span class="acc-phone">${a.mobile}</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          ${verifyBadge(a)}
          ${kickedBadge(a)}
          ${cancelledBadge(a)}
          <span class="register-time" data-mobile="${a.mobile}" style="font-size:12px;color:var(--muted)">${a.registerTime ? '注册:'+a.registerTime : ''}</span>
        </div>
      </div>
      <div class="acc-meta">
        ${tokenBadge(a)}　
        <span style="margin-left:8px">分组：
          <select class="acc-group-select" data-mobile="${a.mobile}" style="font-size:12px;padding:2px 4px;border:1px solid var(--border);border-radius:4px;background:var(--panel);color:var(--text)">
            <option value="">未分组</option>
            ${allGroups.map(g => '<option value="' + esc(g.name) + '"' + (a.group === g.name ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('')}
          </select>
        </span>
        <span style="margin-left:8px">备注：
          <input type="text" class="acc-remark-input" data-mobile="${a.mobile}" value="${esc(a.remark || '')}" placeholder="点此填备注" style="font-size:12px;padding:2px 4px;border:1px solid var(--border);border-radius:4px;background:var(--panel);color:var(--text);width:120px;">
        </span>
      </div>
      ${(a.defaultAddress || a.shippingAddress) ? (() => {
        const addr = a.defaultAddress || a.shippingAddress;
        // 优先从addr.fullAddress获取，然后是a.address，最后是addr.address
        const fullAddr = addr.fullAddress || a.address || addr.address || '';
        const isDefault = addr.dft || addr.isDefault || false;
        // 兼容 name/mobile 为对象的情况
        const nameText = (typeof addr.name === 'object' && addr.name !== null) ? (addr.name.name || addr.name.fullName || '') : (addr.name || '');
        const mobileText = (typeof addr.mobile === 'object' && addr.mobile !== null) ? (addr.mobile.mobile || addr.mobile.phone || '') : (addr.mobile || '');
        return `
        <div class="acc-addr-name">
          <span class="addr-tag ${isDefault ? 'addr-tag-default' : 'addr-tag-nodefault'}">${isDefault ? '默认' : '非默认'}</span>
          收货人：${esc(nameText)} <span class="acc-addr-phone">${esc(mobileText)}</span>
        </div>
        <div class="acc-addr">${esc(fullAddr)}</div>
      `;})() : `<div class="acc-addr" style="color:var(--muted)">暂无默认收货地址</div>`}
      <div class="acc-btns">
        <button class="btn sm" data-act="orders">订单</button>
        <button class="btn sm" data-act="address">地址</button>
        <button class="btn sm" data-act="verify">实名</button>
        <button class="btn sm" data-act="findid">找回身份</button>
        <button class="btn sm" data-act="proxy">IP代理</button>
        <button class="btn sm" data-act="export">提取token</button>
        <button class="btn sm danger" data-act="logout">注销账号</button>
        <button class="btn sm danger" data-act="delete">删除账号</button>
      </div>
    </div>`).join("");
  // 如果还有更多账号，显示加载提示
  if (list.length > renderCount) {
    grid.innerHTML += `<div id="loadMoreTip" style="grid-column:1/-1;text-align:center;padding:20px;color:var(--muted);cursor:pointer;" onclick="loadMore()">点击加载更多（已显示${renderCount}/${list.length}个）</div>`;
  }
  bindCardEvents();
  // 异步获取注册时间并显示
  renderList.forEach(a => loadRegisterTime(a.mobile));
  updateSelectAllButtonState();
}

// 视图模式：卡片/列表
let viewMode = localStorage.getItem('imt_view_mode') || 'card';
let listColWidths = null;  // 列表模式列宽，用户拖动后保存
let addrFilter = localStorage.getItem('imt_addr_filter') || 'all';  // 地址筛选：all/has/no
let statusFilter = localStorage.getItem('imt_status_filter') || 'all';  // 状态筛选
let regDateFilter = localStorage.getItem('imt_reg_date_filter') || '';  // 注册日期筛选
let regDateEndFilter = localStorage.getItem('imt_reg_date_end_filter') || '';  // 注册日期结束
let loginDateFilter = localStorage.getItem('imt_login_date_filter') || '';  // 登录日期筛选
let loginDateEndFilter = localStorage.getItem('imt_login_date_end_filter') || '';  // 登录日期结束
let verifyFilter = localStorage.getItem('imt_verify_filter') || 'all';  // 实名筛选
function changeAddrFilter(v) {
  addrFilter = v;
  localStorage.setItem('imt_addr_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeStatusFilter(v) {
  statusFilter = v;
  localStorage.setItem('imt_status_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeRegDateFilter(v) {
  regDateFilter = v;
  localStorage.setItem('imt_reg_date_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeRegDateEndFilter(v) {
  regDateEndFilter = v;
  localStorage.setItem('imt_reg_date_end_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeLoginDateFilter(v) {
  loginDateFilter = v;
  localStorage.setItem('imt_login_date_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeLoginDateEndFilter(v) {
  loginDateEndFilter = v;
  localStorage.setItem('imt_login_date_end_filter', v);
  renderCount = 50;
  filterAccounts();
}
function changeVerifyFilter(v) {
  verifyFilter = v;
  localStorage.setItem('imt_verify_filter', v);
  renderCount = 50;
  filterAccounts();
}
function toggleViewMode() {
  viewMode = viewMode === 'card' ? 'list' : 'card';
  localStorage.setItem('imt_view_mode', viewMode);
  document.getElementById('btnViewMode').textContent = viewMode === 'card' ? '🔄 列表模式' : '🔄 卡片模式';
  renderAccounts(currentAccounts || []);
}
function renderListMode(list) {
  const grid = $("#cardGrid");
  grid.style.gridTemplateColumns = "1fr";
  const renderList = list.slice(0, renderCount);
  const colWidths = listColWidths || [28, 90, 104, 96, 88, '1fr', 150, 108, 150, 300];
  const cols = colWidths.map(w => typeof w === 'number' ? w + 'px' : w).join(' ');
  const head = `<div class="acc-list-head" style="display:grid;grid-template-columns:${cols};gap:6px;padding:6px 4px;font-size:12px;color:var(--text);border-bottom:2px solid var(--border);background:var(--panel);user-select:none;align-items:end;position:sticky;top:0;z-index:100;">
    <span style="position:relative;padding-right:4px;text-align:center">勾选<span class="col-resize" data-col="0" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px">分组<span class="col-resize" data-col="1" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap">状态 <select style="font-size:11px;padding:1px 2px;cursor:pointer;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeStatusFilter(this.value)"><option value="all" ${statusFilter==='all'?'selected':''}>全部</option><option value="kicked" ${statusFilter==='kicked'?'selected':''}>顶号</option><option value="cancelled" ${statusFilter==='cancelled'?'selected':''}>注销</option><option value="expired" ${statusFilter==='expired'?'selected':''}>过期</option></select><span class="col-resize" data-col="2" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap;text-align:center">手机号<span class="col-resize" data-col="3" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap">实名 <select style="font-size:11px;padding:1px 2px;cursor:pointer;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeVerifyFilter(this.value)"><option value="all" ${verifyFilter==='all'?'selected':''}>全部</option><option value="verified" ${verifyFilter==='verified'?'selected':''}>已实名</option><option value="unverified" ${verifyFilter==='unverified'?'selected':''}>未实名</option></select><span class="col-resize" data-col="4" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap;text-align:center">地址 <select style="font-size:11px;padding:1px 2px;cursor:pointer;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeAddrFilter(this.value)"><option value="all" ${addrFilter==='all'?'selected':''}>全部</option><option value="has" ${addrFilter==='has'?'selected':''}>有地址</option><option value="no" ${addrFilter==='no'?'selected':''}>无地址</option></select><span class="col-resize" data-col="5" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px">注册日期<br><input type="date" value="${regDateFilter}" style="font-size:11px;padding:1px 2px;margin-top:2px;cursor:pointer;width:100%;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeRegDateFilter(this.value)"><input type="date" value="${regDateEndFilter}" style="font-size:11px;padding:1px 2px;margin-top:2px;cursor:pointer;width:100%;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeRegDateEndFilter(this.value)"><span class="col-resize" data-col="6" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px">登录时间<br><input type="date" value="${loginDateFilter}" style="font-size:11px;padding:1px 2px;margin-top:2px;cursor:pointer;width:100%;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeLoginDateFilter(this.value)"><input type="date" value="${loginDateEndFilter}" style="font-size:11px;padding:1px 2px;margin-top:2px;cursor:pointer;width:100%;border:1px solid var(--border);border-radius:3px;background:var(--panel)" onchange="changeLoginDateEndFilter(this.value)"><span class="col-resize" data-col="7" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap;text-align:center">备注<span class="col-resize" data-col="8" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
    <span style="position:relative;padding-right:4px;white-space:nowrap;text-align:center">操作<span class="col-resize" data-col="8" style="position:absolute;right:0;top:0;width:6px;height:100%;cursor:col-resize;z-index:10"></span></span>
  </div>`;
  const rows = renderList.map(a => {
    const addr = a.defaultAddress || a.shippingAddress || {};
    const fullAddr = addr.fullAddress || addr.address || (typeof a.address === 'string' ? a.address : '') || '';
    const nameText = (typeof addr.name === 'object' && addr.name !== null) ? (addr.name.name || '') : (addr.name || '');
    const mobText = (typeof addr.mobile === 'object' && addr.mobile !== null) ? (addr.mobile.mobile || '') : (addr.mobile || '');
    const addrShort = fullAddr ? `${nameText} ${mobText} ${fullAddr}` : '暂无';
    const online = a.cancelled ? '<span style="color:#dc2626">已注销</span>' : (a.kicked ? '<span style="color:#f59e0b">在线(顶)</span>' : (a.tokenAlive ? '<span style="color:#16a34a">在线</span>' : '<span style="color:#dc2626">离线</span>'));
    return `<div class="acc-list-row ${selectedExportPhones.has(a.mobile) ? 'acc-card-selected' : ''}" data-mobile="${a.mobile}" style="display:grid;grid-template-columns:${cols};gap:8px;padding:3px 4px;font-size:14px;line-height:1.3;border-bottom:1px solid var(--border);align-items:center;">
      <input type="checkbox" class="acc-select-cb" data-mobile="${a.mobile}" ${selectedExportPhones.has(a.mobile) ? 'checked' : ''}>
      <select class="acc-group-select" data-mobile="${a.mobile}" style="font-size:12px;padding:2px 4px;border:1px solid #e0e7ff;border-radius:6px;background:#fff;width:100%;box-sizing:border-box;">
        <option value="">未分组</option>
        ${allGroups.map(g => '<option value="' + esc(g.name) + '"' + ((a.group || '') === g.name ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('')}
      </select>
      <span>${online}</span>
      <span style="font-weight:600">${a.mobile}</span>
      <span>${a.verifyStatus === 1 ? '<span style="color:#16a34a">已实名</span>' : '<span style="color:#dc2626">未实名</span>'}</span>
      <span style="color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;line-height:1.2;max-height:18px;display:block;overflow:hidden">${esc(addrShort)}</span>
      <span class="register-time" data-mobile="${a.mobile}" style="color:var(--text);font-size:13px">${a.registerTime || ''}</span>
      <span style="color:var(--text);font-size:13px">${a.lastLoginTime ? new Date(a.lastLoginTime).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}) : ''}</span>
      <input type="text" class="acc-remark-input" data-mobile="${a.mobile}" value="${esc(a.remark || '')}" placeholder="点此填备注" style="font-size:12px;padding:2px 6px;border:1px solid #e0e7ff;border-radius:6px;background:#fff;width:100%;box-sizing:border-box;">
      <span style="display:flex;gap:2px;flex-wrap:nowrap;line-height:1.3;justify-content:center">
        <button class="btn sm" data-act="orders" style="padding:1px 4px;font-size:12px;background:#3b82f6;color:#fff">订单</button>
        <button class="btn sm" data-act="address" style="padding:1px 4px;font-size:12px;background:#10b981;color:#fff">地址</button>
        <button class="btn sm" data-act="verify" style="padding:1px 4px;font-size:12px;background:#f59e0b;color:#fff">实名</button>
        <button class="btn sm" data-act="findid" style="padding:1px 4px;font-size:12px;background:#8b5cf6;color:#fff">找回</button>
        <button class="btn sm" data-act="logout" style="padding:1px 4px;font-size:12px;background:#64748b;color:#fff">注销</button>
        <button class="btn sm danger" data-act="delete" style="padding:1px 4px;font-size:12px;background:#ef4444;color:#fff">删除</button>
      </span>
    </div>`;
  }).join("");
  grid.innerHTML = head + rows;
  // 绑定列宽拖拽
  grid.querySelectorAll(".col-resize").forEach(handle => {
    handle.onmousedown = (e) => {
      e.preventDefault();
      e.stopPropagation();
      const colIdx = parseInt(handle.dataset.col);
      const startX = e.clientX;
      const startW = typeof colWidths[colIdx] === 'number' ? colWidths[colIdx] : 250;
      const onMove = (ev) => {
        const diff = ev.clientX - startX;
        const newW = Math.max(30, startW + diff);
        colWidths[colIdx] = newW;
        listColWidths = [...colWidths];
        const newCols = colWidths.map(w => typeof w === 'number' ? w + 'px' : w).join(' ');
        grid.querySelectorAll(".acc-list-head, .acc-list-row").forEach(el => {
          el.style.gridTemplateColumns = newCols;
        });
      };
      const onUp = () => {
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
      };
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
    };
  });
  if (list.length > renderCount) {
    grid.innerHTML += `<div style="text-align:center;padding:16px;color:var(--muted);cursor:pointer;" onclick="loadMore()">点击加载更多（已显示${renderCount}/${list.length}个）</div>`;
  }
  bindCardEvents();
  renderList.forEach(a => loadRegisterTime(a.mobile));
}

// 加载更多账号
function loadMore() {
  renderCount += 50;
  filterAccounts();
}
function applyGroupFilter(list) {
  // 根据当前分组筛选账号
  if (currentGroup === '__all__') return list;
  if (currentGroup === '__ungrouped__') {
    return list.filter(a => !a.group || a.group === '');
  }
  return list.filter(a => a.group === currentGroup);
}

function filterAccounts() {
  const raw = ($("#searchInput").value || "").trim();
  let filtered = allAccounts;
  // 先应用分组筛选
  filtered = applyGroupFilter(filtered);
  // 再应用状态筛选（点击统计标签）
  filtered = applyStatusFilter(filtered);
  // 再应用地址筛选
  if (addrFilter === 'has') {
    filtered = filtered.filter(a => {
      const addr = a.defaultAddress || a.shippingAddress || {};
      const full = addr.fullAddress || addr.address || (typeof a.address === 'string' ? a.address : '');
      return !!full;
    });
  } else if (addrFilter === 'no') {
    filtered = filtered.filter(a => {
      const addr = a.defaultAddress || a.shippingAddress || {};
      const full = addr.fullAddress || addr.address || (typeof a.address === 'string' ? a.address : '');
      return !full;
    });
  }
  // 再应用状态筛选
  if (statusFilter === 'kicked') {
    filtered = filtered.filter(a => a.kicked);
  } else if (statusFilter === 'cancelled') {
    filtered = filtered.filter(a => a.cancelled);
  } else if (statusFilter === 'expired') {
    filtered = filtered.filter(a => a.tokenDaysLeft === 0 || a.tokenDaysLeft === undefined || !a.tokenAlive);
  }
  // 再应用注册日期筛选（区间）
  if (regDateFilter || regDateEndFilter) {
    filtered = filtered.filter(a => {
      if (!a.registerTime) return false;
      if (regDateFilter && a.registerTime < regDateFilter) return false;
      if (regDateEndFilter && a.registerTime > regDateEndFilter + ' 23:59:59') return false;
      return true;
    });
  }
  // 再应用登录日期筛选（区间）
  if (loginDateFilter || loginDateEndFilter) {
    filtered = filtered.filter(a => {
      if (!a.lastLoginTime) return false;
      const d = new Date(a.lastLoginTime).toISOString().slice(0,10);
      if (loginDateFilter && d < loginDateFilter) return false;
      if (loginDateEndFilter && d > loginDateEndFilter) return false;
      return true;
    });
  }
  // 再应用实名筛选
  if (verifyFilter === 'verified') {
    filtered = filtered.filter(a => a.verifyStatus === 1);
  } else if (verifyFilter === 'unverified') {
    filtered = filtered.filter(a => a.verifyStatus !== 1);
  }
  // 再应用搜索筛选
  if (raw) {
    const keywords = raw.split(/[\n,，\s]+/).map((k) => k.trim()).filter((k) => k);
    if (keywords.length) {
      filtered = filtered.filter((a) => {
        const mobile = (a.mobile || "").toString();
        const userId = (a.userId || "").toString();
        const addrName = ((a.defaultAddress && a.defaultAddress.name) || "").toString();
        return keywords.some((kw) =>
          mobile.includes(kw) || userId.includes(kw) || addrName.includes(kw)
        );
      });
    }
  }
  renderAccounts(filtered);
}
// 状态过滤（与 updateStats 统计口径一致）
function applyStatusFilter(list) {
  if (!currentStatus) return list;
  if (currentStatus === 'valid') return list.filter(a => a.tokenAlive && !a.cancelled);
  if (currentStatus === 'expired') return list.filter(a => !a.tokenAlive && !a.cancelled);
  if (currentStatus === 'cancelled') return list.filter(a => a.cancelled);
  if (currentStatus === 'kicked') return list.filter(a => a.kicked);
  if (currentStatus === 'no_realname') return list.filter(a => a.verifyStatus !== 1);
  return list;
}
// 点击统计标签：切换状态过滤（再点一次取消）
function selectStatus(s) {
  currentStatus = (currentStatus === s ? '' : s);
  document.querySelectorAll('.sidebar-stat').forEach(el => {
    el.classList.toggle('status-active', el.getAttribute('data-status') === currentStatus);
  });
  filterAccounts();
  updateStats();
}
function bindCardEvents() {
  // 拖动勾选：列表模式按住鼠标拖动自动勾选，经过行即可
  let dragSelecting = false;
  let dragChecked = true;
  document.querySelectorAll(".acc-select-cb").forEach(cb => {
    cb.onmousedown = (e) => {
      dragSelecting = true;
      // 记录初始状态，不阻止默认点击
      dragChecked = !cb.checked;
    };
  });
  // 拖动经过行时自动勾选
  document.querySelectorAll(".acc-list-row").forEach(row => {
    row.onmouseover = (e) => {
      if (!dragSelecting) return;
      const cb = row.querySelector(".acc-select-cb");
      if (!cb) return;
      cb.checked = dragChecked;
      const mobile = cb.dataset.mobile;
      if (dragChecked) selectedExportPhones.add(mobile);
      else selectedExportPhones.delete(mobile);
      row.classList.toggle("acc-card-selected", dragChecked);
      updateExportSelectedInfo();
    };
  });
  document.addEventListener("mouseup", () => { dragSelecting = false; });
  // 勾选框事件（用于批量导出）
  document.querySelectorAll(".acc-select-cb").forEach(cb => {
    cb.onclick = (e) => {
      e.stopPropagation();
      const mobile = cb.dataset.mobile;
      if (cb.checked) selectedExportPhones.add(mobile);
      else selectedExportPhones.delete(mobile);
      // 更新卡片样式
      const card = cb.closest(".acc-card");
      if (card) card.classList.toggle("acc-card-selected", cb.checked);
      updateExportSelectedInfo();
      updateSelectAllButtonState();
    };
  });
  $$(".acc-card").forEach((card) => {
    // 分组选择change事件
    const groupSelect = card.querySelector(".acc-group-select");
    if (groupSelect) {
      groupSelect.addEventListener("change", async (e) => {
        const mobile = e.target.dataset.mobile;
        const group = e.target.value;
        await setAccountGroup(mobile, group);
      });
    }
    // 备注输入框失焦自动保存
    const remarkInput = card.querySelector(".acc-remark-input");
    if (remarkInput) {
      remarkInput.addEventListener("blur", async (e) => {
        const mobile = e.target.dataset.mobile;
        const remark = e.target.value.trim();
        await post(`/api/account/${mobile}/remark`, { remark: remark });
        // 同步到本地账号数据
        const acc = allAccounts.find(a => a.mobile === mobile);
        if (acc) acc.remark = remark;
        toast("备注已保存", "ok");
      });
    }
    card.querySelector(".acc-btns").addEventListener("click", async (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const mobile = card.dataset.mobile;
      const act = btn.dataset.act;
      if (act === "orders") return openOrders(mobile);
      if (act === "address") {
        // 先打开地址弹窗并查询地址（不阻塞），然后异步检测顶号状态
        openAddr(mobile);
        // 异步检测顶号，不阻塞地址查询
        (async () => {
          try {
            const r = await post("/api/accounts/check-kicked", {mobile: mobile});
            if (r.ok && r.data && r.data.kicked) {
              toast("该账号已在其他设备登录，可以查看但禁止保存地址", "err");
              loadAccounts(); // 刷新卡片显示被顶号标签
            }
          } catch (e) {
            // 检测失败不影响地址查看
          }
        })();
        return;
      }
      if (act === "verify") return verifyFlow(mobile, card);
      if (act === "findid") return findIdentity(mobile);
      if (act === "proxy") return openAccProxy(mobile, card);
      if (act === "export") return exportToken(mobile);
      if (act === "logout") {
        if (!confirm(`确定注销账号 ${mobile}？\n仅向服务器发起注销申请，不影响本地登录状态。\n如需清除本地数据，请使用"删除账号"。`)) return;
        const r = await post(`/api/account/${mobile}/logout`);
        if (r.ok) {
          toast(r.message || "服务器注销成功", "ok");
        } else {
          toast(r.message || "注销失败", "err");
        }
      }
      if (act === "delete") {
        if (!mobile) { toast("该账号缺少手机号，无法删除，请手动清理数据文件", "err"); return; }
        if (!confirm(`确定删除账号 ${mobile}？仅删除本地存档。`)) return;
        await del(`/api/account/${mobile}`);
        toast("已删除", "ok"); loadAccounts();
      }
    });
  });
  // 列表模式：绑定行内按钮
  $$(".acc-list-row").forEach((row) => {
    row.querySelectorAll("button").forEach(btn => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const mobile = row.dataset.mobile;
        const act = btn.dataset.act;
        if (act === "orders") return openOrders(mobile);
        if (act === "address") return openAddr(mobile);
        if (act === "verify") return verifyFlow(mobile, row);
        if (act === "findid") return findIdentity(mobile);
        if (act === "export") return exportToken(mobile);
        if (act === "logout") {
          if (!confirm(`确定注销账号 ${mobile}？\n仅向服务器发起注销申请，不影响本地登录状态。\n如需清除本地数据，请使用"删除账号"。`)) return;
          const r = await post(`/api/account/${mobile}/logout`);
          if (r.ok) toast(r.message || "服务器注销成功", "ok");
          else toast(r.message || "注销失败", "err");
        }
        if (act === "delete") {
          if (!mobile) { toast("该账号缺少手机号，无法删除，请手动清理数据文件", "err"); return; }
          if (!confirm(`确定删除账号 ${mobile}？仅删除本地存档。`)) return;
          await del(`/api/account/${mobile}`);
          toast("已删除", "ok"); loadAccounts();
        }
      };
    });
  });
}
// 仅刷新实名状态，不弹认证框
async function refreshOnly(mobile) {
  toast("正在刷新…");
  const r = await post(`/api/account/${mobile}/refresh`);
  if (r.ok) { toast("已刷新", "ok"); loadAccounts(); }
  else toast(r.message || "刷新失败", "err");
}
// 点“实名”：立刻打开弹框，后台异步查询实名状态，状态回来后自动控制提交按钮可点/不可点
let rnMobile = null;
async function verifyFlow(mobile) {
  rnMobile = mobile;
  // 立刻打开弹框，不等查询
  $("#rnSub").textContent = mobile;
  $("#rnName").value = ""; $("#rnIdCode").value = "";
  const submitBtn = $("#btnRnSubmit");
  submitBtn.disabled = true;
  submitBtn.textContent = "正在查询实名状态…";
  $("#rnCur").textContent = "正在查询实名状态，请稍候…";
  openModal("realnameModal");

  // 后台异步并行查询状态和失败原因，两个请求同时发，谁先回来用谁的，第二个强制新IP
  const p1 = post(`/api/account/${mobile}/refresh`);
  const p2 = post(`/api/account/${mobile}/refresh?force_new_ip=1`);
  const refreshPromise = Promise.race([p1, p2]);
  const realnamePromise = get(`/api/account/${mobile}/realname-info`);

  try {
    const r = await refreshPromise;
    if (!r.ok) {
      $("#rnCur").textContent = r.message || "获取实名状态失败，请手动确认";
      submitBtn.disabled = false;
      submitBtn.textContent = "提交认证";
      return;
    }
    const vs = (r.data || {}).verifyStatus;
    if (vs === 1) {
      $("#rnCur").textContent = "该账号已完成实名认证，无需重复提交";
      submitBtn.disabled = true;
      submitBtn.textContent = "已实名无需提交";
    } else if (vs === 2) {
      $("#rnCur").textContent = "实名认证审核中，请勿重复提交";
      submitBtn.disabled = true;
      submitBtn.textContent = "审核中无需提交";
    } else {
      submitBtn.disabled = false;
      submitBtn.textContent = "提交认证";
    }
    realnamePromise.then(ri => {
      let failMsg = "";
      if (ri.ok && ri.data) {
        if (ri.data.authStatus === 3 && ri.data.failMsg) failMsg = ri.data.failMsg;
      }
      if (vs === 3) {
        $("#rnCur").textContent = failMsg
          ? `该账号上次实名失败：${failMsg}\n请核对本人真实姓名与身份证号后重新提交`
          : "该账号上次实名失败，请核对本人真实姓名与身份证号后重新提交";
      } else if (vs === 0) {
        $("#rnCur").textContent = "该账号尚未实名认证，请填写本人真实姓名与身份证号";
      }
    }).catch(() => {
      if (vs === 3) $("#rnCur").textContent = "该账号上次实名失败，请核对本人真实姓名与身份证号后重新提交";
      else if (vs === 0) $("#rnCur").textContent = "该账号尚未实名认证，请填写本人真实姓名与身份证号";
    });
    loadAccounts();
  } catch (e) {
    $("#rnCur").textContent = "获取实名状态异常，请稍后再试";
    submitBtn.disabled = false;
    submitBtn.textContent = "提交认证";
  }
}
$("#btnRnSubmit").onclick = async () => {
  const userName = $("#rnName").value.trim();
  const idCode = $("#rnIdCode").value.trim();
  if (!userName) return toast("请填写真实姓名", "err");
  if (!/^\d{17}[\dXx]$/.test(idCode)) return toast("身份证号应为 18 位（末位可为 X）", "err");
  if (!confirm(`确认为账号 ${rnMobile} 提交实名认证？\n姓名：${userName}`)) return;
  const btn = $("#btnRnSubmit"); btn.disabled = true; btn.textContent = "提交中…";
  const r = await post(`/api/account/${rnMobile}/identity/submit`, { userName, idCode });
  btn.disabled = false; btn.textContent = "提交认证";
  if (r.ok) { toast(r.message || "实名资料已提交", "ok"); closeModal($("#realnameModal")); loadAccounts(); }
  else {
    // 显示服务器返回的具体错误信息
    const errMsg = r.message || "提交失败";
    toast(errMsg, "err");
    // 如果是认证失败相关的错误，更新弹框提示
    if (errMsg.includes("失败") || errMsg.includes("不一致") || errMsg.includes("重复")) {
      $("#rnCur").textContent = `提交失败：${errMsg}`;
    }
  }
};

// ---------- 登录 ----------
$("#btnAdd").onclick = () => {
  $("#loginPhone").value = ""; $("#loginCode").value = "";
  $("#loginProxy").value = "__pool__";
  // 填充分组下拉
  const sel = $("#loginGroup");
  sel.innerHTML = '<option value="">未分组</option>' + allGroups.map(g => `<option value="${g.name}">${g.name}</option>`).join('');
  openModal("loginModal");
};
let cdTimer;
function getLoginMode() { return "app"; }  // 固定APP登录
$("#btnSendCode").onclick = async () => {
  const phone = $("#loginPhone").value.trim();
  if (!/^1\d{10}$/.test(phone)) return toast("手机号格式不正确", "err");
  const btn = $("#btnSendCode");
  btn.disabled = true; btn.textContent = "发送中…";
  try {
    const mode = getLoginMode();
    const api = mode === "h5" ? "/api/send_code_h5" : "/api/send_code";
    const proxyUrl = $("#loginProxy").value;
    const r = await post(api, { phone, proxyUrl });
    if (r.ok) {
      toast("验证码已发送，注意查收短信", "ok");
      let n = 10;
      btn.textContent = `${n}s 后重发`;
      cdTimer = setInterval(() => {
        n--; if (n <= 0) { clearInterval(cdTimer); btn.disabled = false; btn.textContent = "发送验证码"; }
        else btn.textContent = `${n}s 后重发`;
      }, 1000);
    } else {
      toast(r.message || "发送失败", "err"); btn.disabled = false; btn.textContent = "发送验证码";
    }
  } catch (e) { toast(e.message, "err"); btn.disabled = false; btn.textContent = "发送验证码"; }
};
$("#btnDoLogin").onclick = async () => {
  const phone = $("#loginPhone").value.trim();
  const code = $("#loginCode").value.trim();
  if (!/^1\d{10}$/.test(phone)) return toast("手机号格式不正确", "err");
  if (!code) return toast("请输入验证码", "err");
  const btn = $("#btnDoLogin"); btn.disabled = true; btn.textContent = "登录中…";
  try {
    const group = $("#loginGroup").value;
    const r = await post("/api/login", { phone, code, group });
    if (r.ok) {
      toast("登录成功", "ok");
      // 登录成功后清除已注销标记
      const loggedAcc = allAccounts.find(a => a.mobile === phone);
      if (loggedAcc) { loggedAcc.cancelled = false; loggedAcc.cancelledReason = ""; }
      closeModal($("#loginModal")); loadAccounts();
    } else toast(r.message || "登录失败", "err");
  } catch (e) { toast(e.message, "err"); }
  btn.disabled = false; btn.textContent = "登录";
};

// ---------- 导入 ----------
$("#btnImport").onclick = () => {
  $("#importText").value = "";
  // 填充分组下拉列表
  const sel = $("#importGroup");
  sel.innerHTML = '<option value="">未分组</option>' + allGroups.map(g => `<option value="${g.name}">${g.name}</option>`).join('');
  openModal("importModal");
};
$("#btnDoImport").onclick = async () => {
  const text = $("#importText").value.trim();
  if (!text) return toast("请粘贴账号串", "err");
  const importGroup = $("#importGroup").value;
  const useProxy = true; // 导入后固定自动分配代理（开关已移除）
  // 记录导入前的手机号集合
  const beforeMobiles = new Set(allAccounts.map(a => a.mobile));
  const r = await post("/api/import", { text, group: importGroup });
  if (r.ok) {
    toast(r.message || "导入成功，正在刷新账号信息...", "ok");
    closeModal($("#importModal"));
    await loadAccounts();
    // 找出新导入的账号，静默后台30并发处理，不弹任何提示
    const newAccounts = allAccounts.filter(a => !beforeMobiles.has(a.mobile));
    // 把新导入的账号全部设到选中的分组
    if (importGroup && newAccounts.length > 0) {
      for (const acc of newAccounts) {
        try {
          await setAccountGroup(acc.mobile, importGroup);
        } catch(e) {}
      }
      renderGroups();
    }
    if (newAccounts.length > 0) {
      (async () => {
        let refreshed = 0;
        const concurrency = 30;
        let idx = 0;
        async function worker() {
          while (idx < newAccounts.length) {
            const acc = newAccounts[idx++];
            const mobile = acc.mobile;
            if (useProxy) {
              try {
                await post(`/api/account/${mobile}/set_proxy_auto`);
              } catch(e) {}
            }
            try {
              await post(`/api/account/${mobile}/refresh`);
            } catch(e) {}
            try {
              await get(`/api/account/${mobile}/address`);
            } catch(e) {}
            refreshed++;
            // 不逐账号刷新列表：账号多时（如1700个）会高频读盘渲染拖垮页面，
            // 改为全部处理完后统一刷新一次
          }
        }
        const workers = [];
        for (let i = 0; i < Math.min(concurrency, newAccounts.length); i++) {
          workers.push(worker());
        }
        await Promise.all(workers);
        // 导入完成后回到全部账号视图，确保新导入的号立即可见
        currentGroup = '__all__';
        $("#searchInput").value = "";
        renderGroups();
        await loadAccounts();
      })();
    }
  }
  else toast(r.message || "导入失败", "err");
};

// ---------- 全选/取消全选 当前显示账号 ----------
function getCurrentDisplayedAccounts() {
  // 获取当前搜索关键词
  const raw = ($("#searchInput").value || "").trim();
  // 先应用分组筛选
  let filtered = applyStatusFilter(applyGroupFilter(allAccounts));
  // 再应用搜索筛选
  if (raw) {
    const keywords = raw.split(/[\n,，\s]+/).map((k) => k.trim()).filter((k) => k);
    if (keywords.length) {
      filtered = filtered.filter((a) => {
        const mobile = (a.mobile || "").toString();
        const userId = (a.userId || "").toString();
        const addrName = ((a.defaultAddress && a.defaultAddress.name) || "").toString();
        return keywords.some((kw) =>
          mobile.includes(kw) || userId.includes(kw) || addrName.includes(kw)
        );
      });
    }
  }
  return filtered;
}

function updateSelectAllButtonState() {
  const btn = document.getElementById("btnSelectAll");
  if (!btn) return;
  const filtered = getCurrentDisplayedAccounts();
  if (filtered.length === 0) {
    btn.textContent = "✅ 全选当前账号";
    return;
  }
  // 检查当前显示的账号是否全部已勾选
  const allSelected = filtered.every(a => selectedExportPhones.has((a.mobile || "").toString()));
  btn.textContent = allSelected ? "❌ 取消全选" : "✅ 全选当前账号";
}

const btnSelectAll = document.getElementById("btnSelectAll");
if (btnSelectAll) {
  btnSelectAll.onclick = () => {
    const filtered = getCurrentDisplayedAccounts();
    if (filtered.length === 0) {
      toast("当前没有显示的账号", "err");
      return;
    }
  // 检查当前显示的账号是否全部已勾选
  const allSelected = filtered.every(a => selectedExportPhones.has((a.mobile || "").toString()));

  if (allSelected) {
    // 取消全选
    filtered.forEach(a => {
      const mobile = (a.mobile || "").toString();
      selectedExportPhones.delete(mobile);
    });
    // 更新所有勾选框状态
    document.querySelectorAll(".acc-select-cb").forEach(cb => {
      const mobile = cb.dataset.mobile;
      if (!selectedExportPhones.has(mobile)) {
        cb.checked = false;
        const card = cb.closest(".acc-card");
        if (card) card.classList.remove("acc-card-selected");
      }
    });
    updateExportSelectedInfo();
    updateSelectAllButtonState();
    toast(`已取消勾选当前显示的 ${filtered.length} 个账号`, "ok");
  } else {
    // 全选
    let added = 0;
    filtered.forEach(a => {
      const mobile = (a.mobile || "").toString();
      if (mobile && !selectedExportPhones.has(mobile)) {
        selectedExportPhones.add(mobile);
        added++;
      }
    });
    // 更新所有勾选框状态
    document.querySelectorAll(".acc-select-cb").forEach(cb => {
      const mobile = cb.dataset.mobile;
      if (selectedExportPhones.has(mobile)) {
        cb.checked = true;
        const card = cb.closest(".acc-card");
        if (card) card.classList.add("acc-card-selected");
      }
    });
    updateExportSelectedInfo();
    updateSelectAllButtonState();
    toast(`已勾选当前显示的 ${filtered.length} 个账号（新增 ${added} 个）`, "ok");
  }
  };
}

// ---------- 导出数据 ----------
// 导出范围切换
function toggleExportScope() {
  const scope = document.querySelector('input[name="exportScope"]:checked').value;
  document.getElementById("exportGroupSelect").style.display = scope === "group" ? "block" : "none";
}
// 文件格式切换：外部JSON时显示自定义字段
function toggleExternalJson() {
  const ff = document.querySelector('input[name="fileFormat"]:checked')?.value || "";
  document.getElementById("exportExternalJsonBox").style.display = ff === "external_json" ? "block" : "none";
}
// 绑定文件格式切换事件（页面加载时执行一次）
document.querySelectorAll('input[name="fileFormat"]').forEach(el => {
  el.addEventListener("change", toggleExternalJson);
});
// 更新导出已选数量显示
function updateExportSelectedInfo() {
  const badge = document.getElementById("exportSelectedBadge");
  if (badge) badge.textContent = selectedExportPhones.size + "个";
  // 动态显示批量操作按钮，不用硬改html
  const sidebar = document.querySelector(".sidebar-shanghao");
  let btnRefresh = document.getElementById("btnBatchRefreshSelected");
  let btnMove = document.getElementById("btnBatchMoveGroup");
  let btnDel = document.getElementById("btnBatchDeleteSelected");
  let btnClear = document.getElementById("btnBatchClearAddress");
  const show = true; // 始终显示，不隐藏
  if (!btnRefresh) {
    btnRefresh = document.createElement("button");
    btnRefresh.id = "btnBatchRefreshSelected";
    btnRefresh.className = "nav-btn shanghao-nav-btn";
    btnRefresh.style.cssText = "background:rgba(255,255,255,0.15);backdrop-filter:blur(10px);color:#333;border:1px solid rgba(102,126,234,0.5);box-shadow:0 0 12px rgba(102,126,234,0.3);margin:4px 0;";
    btnRefresh.dataset.mode = "status";
    btnRefresh.onclick = async () => {
      if (selectedExportPhones.size === 0) return toast("请先勾选账号", "err");
      const mode = btnRefresh.dataset.mode === "address" ? "address" : "status";
      btnRefresh.disabled = true;
      btnRefresh.textContent = mode === "address" ? "🌐 正在刷新地址..." : "🔄 正在刷新状态...";
      const count = selectedExportPhones.size;
      const needMask = count > 2;
      const mask = document.getElementById("refreshProgressMask");
      const bar = document.getElementById("refreshProgressBar");
      const txt = document.getElementById("refreshProgressText");
      if (needMask) {
        mask.style.display = "flex";
        bar.style.width = "0%";
        txt.textContent = `已刷新 0 / ${count} 个账号`;
      }
      try {
        // 按当前模式调不同接口
        const apiPath = mode === "address" ? "/api/address_refresh_selected" : "/api/refresh_selected";
        await post(apiPath, { mobiles: Array.from(selectedExportPhones) });
        // 不管几个号，都轮询等后端真正全部执行完（包括保存文件），再加载账号列表
        await new Promise((resolve) => {
          let pollTimer = setInterval(async () => {
            try {
              const p = await get("/api/refresh_status_progress");
              if (p.ok && p.data) {
                const done = p.data.done || 0;
                const total = p.data.total || count;
                const running = p.data.running !== false;
                if (needMask) {
                  bar.style.width = Math.round(done/total*100) + "%";
                  txt.textContent = `已刷新 ${done} / ${total} 个账号`;
                }
                // 所有号刷完，而且文件也保存完了，才真正结束
                if (!running && done >= total) {
                  clearInterval(pollTimer);
                  resolve();
                }
              }
            } catch(e) {}
          }, 500);
        });
        toast(mode === "address" ? `已刷新${count}个账号地址` : `已刷新${count}个账号状态`, "ok");
        await loadAccounts();
        btnRefresh.dataset.mode = mode === "address" ? "status" : "address";
      } catch(e) { toast("刷新失败", "err"); }
      finally {
        if (needMask) {
          bar.style.width = "100%";
          txt.textContent = `已刷新 ${count} / ${count} 个账号`;
          setTimeout(() => { mask.style.display = "none"; }, 800);
        }
        btnRefresh.disabled = false;
        btnRefresh.textContent = (btnRefresh.dataset.mode === "address")
          ? `🌐 刷新地址(${count}个)`
          : `🔄 刷新状态(${count}个)`;
      }
    };
    sidebar.insertBefore(btnRefresh, document.getElementById("btnRemote"));
  }

  if (!btnMove) {
    btnMove = document.createElement("button");
    btnMove.id = "btnBatchMoveGroup";
    btnMove.className = "nav-btn shanghao-nav-btn";
    btnMove.style.cssText = "background:rgba(255,255,255,0.15);backdrop-filter:blur(10px);color:#333;border:1px solid rgba(255,152,0,0.5);box-shadow:0 0 12px rgba(255,152,0,0.3);margin:4px 0;";
    btnMove.onclick = async () => {
      if (selectedExportPhones.size === 0) return toast("请先勾选账号", "err");
      const groupNames = allGroups.map(g => g.name);
      const targetGroup = prompt(`要把选中的${selectedExportPhones.size}个账号转移到哪个分组？\n现有分组：\n` + groupNames.join("\n") + "\n输入新分组名直接创建新分组：");
      if (!targetGroup || !targetGroup.trim()) return;
      btnMove.disabled = true; btnMove.textContent = `📦 正在转移(${selectedExportPhones.size}个)...`;
      const mobiles = Array.from(selectedExportPhones);
      let ok = 0;
      const batchSize = 10;
      for (let i = 0; i < mobiles.length; i += batchSize) {
        const batch = mobiles.slice(i, i + batchSize);
        const results = await Promise.all(batch.map(async (mobile) => {
          try { await setAccountGroup(mobile, targetGroup.trim()); return true; } catch(e) { return false; }
        }));
        ok += results.filter(Boolean).length;
      }
      toast(`已成功转移${ok}个账号到分组「${targetGroup.trim()}」`, "ok");
      selectedExportPhones.clear();
      await loadAccounts(); await loadGroups();
      btnMove.disabled = false;
    };
    sidebar.insertBefore(btnMove, document.getElementById("btnRemote"));
  }
  if (!btnClear) {
    btnClear = document.createElement("button");
    btnClear.id = "btnBatchClearAddress";
    btnClear.className = "nav-btn shanghao-nav-btn";
    btnClear.style.cssText = "background:rgba(255,255,255,0.15);backdrop-filter:blur(10px);color:#e67e22;border:1px solid rgba(230,126,34,0.5);box-shadow:0 0 12px rgba(230,126,34,0.3);margin:4px 0;";
    btnClear.onclick = async () => {
      if (selectedExportPhones.size === 0) return toast("请先勾选账号", "err");
      const count = selectedExportPhones.size;
      if (!confirm(`确定要清空选中的${count}个账号的全部收货地址吗？\n平台侧地址将被删除且不可恢复，删除后下单需重新填写地址。`)) return;
      btnClear.disabled = true;
      btnClear.textContent = "🧹 正在清空地址...";
      try {
        const r = await post("/api/accounts/batch-clear-address", { mobiles: Array.from(selectedExportPhones) });
        if (!r.ok) {
          toast(r.message || "清空失败", "err");
        } else {
          const data = r.data || {};
          const failed = (data.results || []).filter(x => !x.ok);
          toast(r.message || `已清空${count}个账号地址`, failed.length ? "warn" : "ok");
          if (failed.length) {
            const lines = failed.map(x => `${x.mobile}：${x.message || "失败"}`).join("\n");
            alert(`以下 ${failed.length} 个账号清空失败：\n\n${lines}`);
          }
        }
        selectedExportPhones.clear();
        await loadAccounts();
      } catch (e) {
        toast("清空失败：网络请求异常", "err");
      } finally {
        btnClear.disabled = false;
        btnClear.textContent = `🧹 清空地址(${count}个)`;
      }
    };
    sidebar.insertBefore(btnClear, document.getElementById("btnRemote"));
  }
  if (!btnDel) {
    btnDel = document.createElement("button");
    btnDel.id = "btnBatchDeleteSelected";
    btnDel.className = "nav-btn shanghao-nav-btn";
    btnDel.style.cssText = "background:rgba(255,255,255,0.15);backdrop-filter:blur(10px);color:#c62828;border:1px solid rgba(198,40,40,0.5);box-shadow:0 0 12px rgba(198,40,40,0.3);margin:4px 0;";
    btnDel.onclick = async () => {
      if (selectedExportPhones.size === 0) return toast("请先勾选账号", "err");
      if (!confirm(`确定要删除选中的${selectedExportPhones.size}个账号吗？此操作不可恢复！`)) return;
      btnDel.disabled = true; btnDel.textContent = `🗑️ 正在删除(${selectedExportPhones.size}个)...`;
      // 并行删除，最多同时10个
      const mobiles = Array.from(selectedExportPhones);
      let ok = 0;
      const batchSize = 10;
      for (let i = 0; i < mobiles.length; i += batchSize) {
        const batch = mobiles.slice(i, i + batchSize);
        const results = await Promise.all(batch.map(async (mobile) => {
          try { await fetch(`/api/account/${mobile}`, {method:'DELETE'}); return true; } catch(e) { return false; }
        }));
        ok += results.filter(Boolean).length;
      }
      toast(`已成功删除${ok}个账号`, "ok");
      selectedExportPhones.clear();
      await loadAccounts();
      btnDel.disabled = false;
    };
    sidebar.insertBefore(btnDel, document.getElementById("btnRemote"));
  }
  btnRefresh.style.display = show ? "block" : "none";
  btnMove.style.display = show ? "block" : "none";
  btnClear.style.display = show ? "block" : "none";
  btnDel.style.display = show ? "block" : "none";
  if (show) {
    btnRefresh.textContent = `🔄 刷新状态(${selectedExportPhones.size}个)`;
    btnMove.textContent = `📦 转移分组(${selectedExportPhones.size}个)`;
    btnClear.textContent = `🧹 清空地址(${selectedExportPhones.size}个)`;
    btnDel.textContent = `🗑️ 删除账号(${selectedExportPhones.size}个)`;
  }
}
// 加载导出用的分组列表
function loadExportOptions() {
  // 加载分组（多选复选框）
  const groupList = document.getElementById("exportGroupList");
  groupList.innerHTML = "";
  allGroups.forEach(g => {
    const item = document.createElement("label");
    item.style.cssText = "display:flex;align-items:center;gap:8px;font-size:13px;color:#333;cursor:pointer;padding:4px 0;text-align:left;width:100%;";
    item.innerHTML = '<input type="checkbox" class="export-group-cb" value="' + g.name + '" style="width:16px;height:16px;flex-shrink:0;"> <span>' + g.name + ' (' + (g.count||0) + '个)</span>';
    groupList.appendChild(item);
  });
  updateExportSelectedInfo();
}
$("#btnExport").onclick = () => {
  loadExportOptions();
  document.getElementById("exportModal").classList.add("show");
};

// 恢复备份
$("#btnRestoreBak").onclick = async () => {
  openModal("restoreBakModal");
  $("#bakList").innerHTML = '<div style="color:var(--muted);padding:20px;text-align:center">加载中...</div>';
  const r = await get("/api/list_backups");
  if (!r.ok) { $("#bakList").innerHTML = `<div style="color:var(--red)">${esc(r.message)}</div>`; return; }
  const list = r.data.list || [];
  if (!list.length) { $("#bakList").innerHTML = '<div style="color:var(--muted);padding:20px;text-align:center">没有找到备份文件</div>'; return; }
  $("#bakList").innerHTML = list.map(f => {
    const t = new Date(f.time*1000).toLocaleString();
    const sizeKb = (f.size/1024).toFixed(1) + 'KB';
    return `<div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;border-bottom:1px solid var(--border);border-radius:8px;margin:4px 0;background:#fff;">
      <div>
        <div style="font-weight:500">${esc(f.name)}</div>
        <div style="font-size:12px;color:var(--muted)">备份时间 ${t} · 文件大小 ${sizeKb}</div>
      </div>
      <div style="display:flex;gap:6px;">
        <button class="btn sm" style="background:#eff6ff;color:#2563eb;border:1px solid #bfdbfe;border-radius:6px;padding:3px 9px;" onclick="doRestore('${encodeURIComponent(f.path)}')">恢复</button>
        <button class="btn sm" style="background:#ecfdf5;color:#059669;border:1px solid #a7f3d0;border-radius:6px;padding:3px 9px;" onclick="window.open('/api/backup/download?name=${encodeURIComponent(f.name)}','_blank')">下载</button>
        <button class="btn sm" style="background:#fef2f2;color:#dc2626;border:1px solid #fecaca;border-radius:6px;padding:3px 9px;" onclick="doDeleteBak('${encodeURIComponent(f.name)}')">删除</button>
      </div>
    </div>`;
  }).join("");
};
async function doDeleteBak(nameEncoded) {
  const name = decodeURIComponent(nameEncoded);
  if (!confirm("确定删除备份 " + name + " 吗？")) return;
  const r = await post("/api/backup/delete", {name});
  toast(r.ok ? "备份已删除" : (r.message || "删除失败"), r.ok ? "ok" : "err");
  if (r.ok) {
    const rr = await get("/api/list_backups");
    const list = (rr.data && rr.data.list) || [];
    renderBakList(list);
  }
}

function renderBakList(list) {
  if (!list.length) { $("#bakList").innerHTML = '<div style="color:var(--muted);padding:20px;text-align:center">暂无备份，点右上角「立即备份」创建</div>'; return; }
  $("#bakList").innerHTML = list.map(f => {
    const t = new Date(f.time * 1000).toLocaleString();
    const sizeKb = (f.size / 1024).toFixed(1) + "KB";
    return `<div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;border-bottom:1px solid var(--border);border-radius:8px;margin:4px 0;background:#fff;">
      <div>
        <div style="font-weight:500">${esc(f.name)}</div>
        <div style="font-size:12px;color:var(--muted)">备份时间 ${t} · 文件大小 ${sizeKb}</div>
      </div>
      <div style="display:flex;gap:6px;">
        <button class="btn sm" style="background:#eff6ff;color:#2563eb;border:1px solid #bfdbfe;border-radius:6px;padding:3px 9px;" onclick="doRestore('${encodeURIComponent(f.path)}')">恢复</button>
        <button class="btn sm" style="background:#ecfdf5;color:#059669;border:1px solid #a7f3d0;border-radius:6px;padding:3px 9px;" onclick="window.open('/api/backup/download?name=${encodeURIComponent(f.name)}','_blank')">下载</button>
        <button class="btn sm" style="background:#fef2f2;color:#dc2626;border:1px solid #fecaca;border-radius:6px;padding:3px 9px;" onclick="doDeleteBak('${encodeURIComponent(f.name)}')">删除</button>
      </div>
    </div>`;
  }).join("");
}

document.addEventListener("click", async (e) => {
  if (e.target && e.target.id === "btnBakCreate") {
    const r = await post("/api/backup/create", {});
    toast(r.ok ? "备份已创建" : (r.message || "创建失败"), r.ok ? "ok" : "err");
    if (r.ok) {
      const rr = await get("/api/list_backups");
      renderBakList((rr.data && rr.data.list) || []);
    }
  }
});

async function doRestore(pathEncoded) {
  if (!confirm("确定要恢复这个备份吗？当前账号数据会被备份后覆盖")) return;
  const path = decodeURIComponent(pathEncoded);
  const r = await post("/api/restore_backup", {path});
  toast(r.ok ? "恢复成功，正在刷新列表" : (r.message || "恢复失败"), r.ok ? "ok" : "err");
  if (r.ok) {
    closeModal($("#restoreBakModal"));
    loadAccounts();
  }
}

// ========== 强改地址功能 ==========



$("#btnDoExport").onclick = async () => {
  const fmt = document.querySelector('input[name="exportFormat"]:checked').value;
  const scope = document.querySelector('input[name="exportScope"]:checked').value;
  let phones = null;
  let scopeName = "全部账号";
  let exportAccounts = allAccounts || [];
  if (scope === "group") {
    // 获取所有勾选的分组
    const checkedGroups = Array.from(document.querySelectorAll(".export-group-cb:checked")).map(cb => cb.value);
    if (!checkedGroups.length) return toast("请至少勾选一个分组", "err");
    // 找出所有勾选分组下的账号
    const groupAccounts = (allAccounts || []).filter(a => checkedGroups.includes(a.group));
    phones = groupAccounts.map(a => a.mobile);
    exportAccounts = groupAccounts;
    scopeName = "分组:" + checkedGroups.join("、");
    if (!phones.length) return toast("选中分组下没有账号", "err");
  } else if (scope === "selected") {
    phones = Array.from(selectedExportPhones);
    exportAccounts = (allAccounts || []).filter(a => phones.includes(a.mobile));
    scopeName = "已勾选账号";
    if (!phones.length) return toast("请先在主页卡片上勾选账号", "err");
  }
  document.getElementById("exportModal").classList.remove("show");
  
  // 仅手机号格式：前端直接处理，不需要调用后端
  if (fmt === "mobileonly") {
    const mobileList = exportAccounts.map(a => a.mobile).filter(m => m);
    const text = mobileList.join('\n');
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const downloadUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const ts = new Date().toISOString().slice(0, 10);
    a.href = downloadUrl; a.download = "accounts_mobile_" + ts + ".txt";
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    URL.revokeObjectURL(downloadUrl);
    toast("已导出 " + mobileList.length + " 个手机号（" + scopeName + "，仅手机号）", "ok");
    return;
  }
  
  toast("正在导出…");
  const fileFormat = document.querySelector('input[name="fileFormat"]:checked')?.value || "csv";

  // 原JSON（导出格式里选）：全字段备份
  const exportFmtSel = document.querySelector('input[name="exportFormat"]:checked')?.value || "simple";
  if (exportFmtSel === "json") {
    let jsonUrl = "/api/export?fileFormat=json";
    if (phones) jsonUrl += "&phones=" + encodeURIComponent(phones.join(","));
    let rj = await get(jsonUrl);
    // 大额导出二次确认：后端返回 need_confirm 时弹窗确认后带 confirm=1 重发
    if (rj && rj.need_confirm && confirm("导出 " + (rj.count || "") + " 条账号数据（含 Token/Cookie 凭证），确认导出？")) {
      jsonUrl += (jsonUrl.indexOf("?") >= 0 ? "&" : "?") + "confirm=1";
      rj = await get(jsonUrl);
    }
    if (!rj.ok || !rj.data) return toast(rj.message || "导出失败", "err");
    const tsj = new Date().toISOString().slice(0, 10);
    const blobj = new Blob([JSON.stringify(rj.data.json, null, 2)], { type: "application/json;charset=utf-8" });
    const downloadUrlj = URL.createObjectURL(blobj);
    const aj = document.createElement("a");
    aj.href = downloadUrlj; aj.download = "accounts_backup_" + tsj + ".json";
    document.body.appendChild(aj); aj.click(); document.body.removeChild(aj);
    URL.revokeObjectURL(downloadUrlj);
    toast("已导出 " + rj.data.count + " 个账号（" + scopeName + "，JSON 全字段备份）", "ok");
    return;
  }

  // 简化/完整/手机号+收货：前端本地生成（原有实现格式）
  if (fileFormat === "simple" || fileFormat === "full" || fileFormat === "phoneonly") {
    const suffixMap = {simple: "simple", full: "full", phoneonly: "phones"};
    const nameMap = {simple: "简化格式", full: "完整格式", phoneonly: "手机号+收货信息"};
    const lines = [];
    for (const a of exportAccounts) {
      const m = a.mobile || "";
      if (!m) continue;
      const dh = a.deviceHeaders || {};
      if (fileFormat === "full") {
        lines.push(`${m}----${a.userId || ""}----${a.token || ""}----${dh.mtDeviceId || a.mt_device_id || ""}----${dh.simpleUserAgent || ""}----${dh.userAgent || ""}----${a.cookie || ""}----${dh.mtRs || ""}----1----@@@`);
      } else if (fileFormat === "phoneonly") {
        const da = a.defaultAddress || a.shippingAddress || {};
        lines.push(`${m}----${da.name || ""}----${da.mobile || ""}----${da.fullAddress || a.address || ""}`);
      } else {
        lines.push(`${m}----${a.token || ""}----${a.cookie || ""}----@@@`);
      }
    }
    const text = lines.join("\n");
    const ts = new Date().toISOString().slice(0, 10);
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const dl = URL.createObjectURL(blob);
    const a2 = document.createElement("a");
    a2.href = dl;
    a2.download = "accounts_" + (suffixMap[fileFormat] || "full") + "_" + ts + ".txt";
    document.body.appendChild(a2); a2.click(); document.body.removeChild(a2);
    URL.revokeObjectURL(dl);
    toast("已导出 " + lines.length + " 个账号（" + scopeName + "，" + nameMap[fileFormat] + "）", "ok");
    return;
  }

  // 外部JSON格式：对接其他系统用
  if (fileFormat === "external_json") {
    const extGroup = document.getElementById("extGroup")?.value.trim() || "";
    const extSubGroup = document.getElementById("extSubGroup")?.value.trim() || "";
    const extRemark = document.getElementById("extRemark")?.value.trim() || "";
    const extTags = document.getElementById("extTags")?.value.trim() || "";
    let extUrl = "/api/export?fileFormat=external_json";
    if (phones) extUrl += "&phones=" + encodeURIComponent(phones.join(","));
    if (extGroup) extUrl += "&group=" + encodeURIComponent(extGroup);
    if (extSubGroup) extUrl += "&sub_group=" + encodeURIComponent(extSubGroup);
    if (extRemark) extUrl += "&remark=" + encodeURIComponent(extRemark);
    if (extTags) extUrl += "&tags=" + encodeURIComponent(extTags);
    let re = await get(extUrl);
    if (re && re.need_confirm && confirm("导出 " + (re.count || "") + " 条账号数据（含 Token/Cookie 凭证），确认导出？")) {
      extUrl += (extUrl.indexOf("?") >= 0 ? "&" : "?") + "confirm=1";
      re = await get(extUrl);
    }
    if (!re.ok || !re.data) return toast(re.message || "导出失败", "err");
    const tse = new Date().toISOString().slice(0, 10);
    const ble = new Blob([re.data.text || ""], { type: "application/json;charset=utf-8" });
    const downloadUrle = URL.createObjectURL(ble);
    const ae = document.createElement("a");
    ae.href = downloadUrle; ae.download = "imt-operator-accounts-selected-" + tse + ".json";
    document.body.appendChild(ae); ae.click(); document.body.removeChild(ae);
    URL.revokeObjectURL(downloadUrle);
    toast("已导出 " + re.data.count + " 个账号（" + scopeName + "，外部JSON格式）", "ok");
    return;
  }

  let url = "/api/export?format=" + fmt;
  if (phones) url += "&phones=" + encodeURIComponent(phones.join(","));
  let r = await get(url);
  // 大额导出二次确认：后端返回 need_confirm 时弹窗确认后带 confirm=1 重发
  if (r && r.need_confirm && confirm("导出 " + (r.count || "") + " 条账号数据（含 Token/Cookie 凭证），确认导出？")) {
    url += (url.indexOf("?") >= 0 ? "&" : "?") + "confirm=1";
    r = await get(url);
  }
  if (!r.ok || !r.data) return toast(r.message || "导出失败", "err");
  const ts = new Date().toISOString().slice(0, 10);
  const suffixMap = {simple: "simple", full: "full", phoneonly: "phones"};
  const nameMap = {simple: "简化格式", full: "完整格式", phoneonly: "手机号+收货信息", mobileonly: "仅手机号"};
  const suffix = suffixMap[fmt] || "full";
  let blob, filename;
  if (fileFormat === "xlsx") {
    const xr = await get("/api/export?fileFormat=xlsx&format=" + encodeURIComponent(exportFmtSel));
    if (!xr.ok || !xr.data || !xr.data.xlsx) return toast(xr.message || "导出失败", "err");
    const bin = atob(xr.data.xlsx);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const xb = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
    const xurl = URL.createObjectURL(xb);
    const xa = document.createElement("a");
    xa.href = xurl; xa.download = "accounts_" + (suffixMap[fmt] || "full") + "_" + ts + ".xlsx";
    document.body.appendChild(xa); xa.click(); document.body.removeChild(xa);
    URL.revokeObjectURL(xurl);
    toast("已导出 " + (xr.data.count || 0) + " 个账号（xlsx 表格）", "ok");
    return;
  }
  if (fileFormat === "csv") {
    // CSV格式：加BOM，替换----为逗号，加表头
    const csvContent = (r.data.text || "").replace(/----@@@/g, "").replace(/----/g, ",");
    const csvHeader = "手机号,Token,Cookie\n";
    blob = new Blob(["\ufeff" + csvHeader + csvContent], { type: "text/csv;charset=utf-8" });
    filename = "accounts_" + suffix + "_" + ts + ".csv";
  } else {
    // TXT格式：原样输出，----分隔
    blob = new Blob([r.data.text || ""], { type: "text/plain;charset=utf-8" });
    filename = "accounts_" + suffix + "_" + ts + ".txt";
  }
  const downloadUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = downloadUrl; a.download = filename;
  document.body.appendChild(a); a.click(); document.body.removeChild(a);
  URL.revokeObjectURL(downloadUrl);
  toast("已导出 " + r.data.count + " 个账号（" + scopeName + "，" + (nameMap[fmt] || "完整格式") + "）", "ok");
};

// ---------- 批量登录 ----------
$("#btnBatchClear").onclick = () => {
  $("#batchPhones").value = ""; $("#batchList").innerHTML = ""; $("#batchCodes").value = ""; $("#batchTip").textContent = "";
};
let batchState = {};  // phone -> {code, status}
$("#btnBatchSend").onclick = async () => {
  const raw = $("#batchPhones").value.trim();
  if (!raw) return toast("请输入手机号", "err");
  const phones = [...new Set(raw.split(/\s+/).map((p) => p.trim()).filter((p) => /^1\d{10}$/.test(p)))];
  if (!phones.length) return toast("没有有效的 11 位手机号", "err");
  batchState = {};
  const proxyUrl = $("#batchProxy").value;
  $("#batchTip").textContent = `共 ${phones.length} 个手机号，正在逐个发验证码…`;
  renderBatchList(phones);
  for (const phone of phones) {
    batchState[phone] = { code: "", status: "sending" };
    updateBatchRow(phone);
    const r = await post("/api/send_code", { phone, proxyUrl });
    batchState[phone].status = r.ok ? "sent" : "sendFail";
    batchState[phone].sendMsg = r.message || (r.ok ? "已发送" : "发送失败");
    updateBatchRow(phone);
  }
  $("#batchTip").textContent = `发码完成：${phones.length} 个，请逐个填写收到的验证码后点登录`;
};
function renderBatchList(phones) {
  $("#batchList").innerHTML = phones.map((p) => `
    <div class="batch-row" data-phone="${p}">
      <span class="batch-phone">${p}</span>
      <span class="batch-status" data-role="status">待发码</span>
      <input class="batch-code" maxlength="8" placeholder="验证码" data-role="code">
      <button class="btn sm" data-role="login" disabled>登录</button>
      <button class="btn sm" data-role="resend" disabled>重发</button>
      <span class="batch-result" data-role="result"></span>
    </div>`).join("");
  $("#batchList").querySelectorAll(".batch-row").forEach((row) => {
    const phone = row.dataset.phone;
    row.querySelector('[data-role=code]').oninput = (e) => {
      if (batchState[phone]) batchState[phone].code = e.target.value;
    };
    row.querySelector('[data-role=login]').onclick = () => batchLoginOne(phone);
    row.querySelector(`[data-role=resend]`).onclick = () => batchResendOne(phone);
  });
}
function updateBatchRow(phone) {
  const row = document.querySelector(`.batch-row[data-phone="${phone}"]`);
  if (!row || !batchState[phone]) return;
  const st = batchState[phone];
  const statusEl = row.querySelector('[data-role=status]');
  const loginBtn = row.querySelector('[data-role=login]');
  const resendBtn = row.querySelector(`[data-role=resend]`);
  const resultEl = row.querySelector('[data-role=result]');
  if (st.status === "sending") { statusEl.textContent = "发码中…"; statusEl.className = "batch-status"; loginBtn.disabled = true; resendBtn.disabled = true; }
  else if (st.status === "sent") { statusEl.textContent = st.sendMsg || "已发送"; statusEl.className = "batch-status ok"; loginBtn.disabled = false; resendBtn.disabled = false; }
  else if (st.status === "sendFail") { statusEl.textContent = st.sendMsg || "发码失败"; statusEl.className = "batch-status err"; loginBtn.disabled = true; resendBtn.disabled = false; }
  else if (st.status === "logging") { statusEl.textContent = "登录中…"; loginBtn.disabled = true; resendBtn.disabled = true; }
  else if (st.status === "success") { statusEl.textContent = "登录成功"; statusEl.className = "batch-status ok"; loginBtn.disabled = true; resendBtn.disabled = true; resultEl.textContent = ""; resultEl.className = "batch-result ok"; }
  else if (st.status === "fail") { statusEl.textContent = "登录失败"; statusEl.className = "batch-status err"; resultEl.textContent = st.failMsg || ""; resultEl.className = "batch-result err"; loginBtn.disabled = false; loginBtn.textContent = "重新登录"; resendBtn.disabled = false; }
}
async function batchResendOne(phone) {
  const st = batchState[phone];
  if (!st) return;
  const proxyUrl = $("#batchProxy").value;
  st.status = "sending"; st.sendMsg = ""; updateBatchRow(phone);
  const r = await post("/api/send_code", { phone, proxyUrl });
  st.status = r.ok ? "sent" : "sendFail";
  st.sendMsg = r.message || (r.ok ? "已发送" : "发送失败");
  // 重发后清空验证码输入框
  const codeInput = document.querySelector(`.batch-row[data-phone="${phone}"] [data-role=code]`);
  if (codeInput) { codeInput.value = ""; }
  updateBatchRow(phone);
  if (r.ok) toast(`${phone} 验证码已重发`, "ok"); else toast(`${phone} 重发失败：${r.message || "未知错误"}`, "err");
}
async function batchLoginOne(phone) {
  const st = batchState[phone];
  if (!st) return;
  const code = (document.querySelector(`.batch-row[data-phone="${phone}"] [data-role=code]`).value || "").trim();
  if (!code) return toast("请输入验证码", "err");
  st.status = "logging"; updateBatchRow(phone);
  const group = $("#batchGroup").value;
  const r = await post("/api/login", { phone, code, group });
  if (r.ok) {
    st.status = "success";
    updateBatchRow(phone);
    toast(`${phone} 登录成功`, "ok");
    // 登录成功后清除已注销标记
    const batchLoggedAcc = allAccounts.find(a => a.mobile === phone);
    if (batchLoggedAcc) { batchLoggedAcc.cancelled = false; batchLoggedAcc.cancelledReason = ""; }
    // 批量登录过程中不刷新账号列表，避免弹窗被意外关闭；关闭弹窗时统一刷新
  } else {
    st.status = "fail"; st.failMsg = r.message || "登录失败";
    // 登录失败后清空验证码框，允许用户重新输入并点击"重新登录"
    const codeInput = document.querySelector(`.batch-row[data-phone="${phone}"] [data-role=code]`);
    if (codeInput) { codeInput.value = ""; codeInput.focus(); }
    updateBatchRow(phone);
  }
}
// 关闭批量登录弹窗时统一刷新账号列表（由data-close事件委托处理）
function closeBatchAndRefresh() {
  closeModal($("#batchOpsModal"));
  loadAccounts();
}

// ---------- 批量操作账号 ----------
$("#btnBatchOps").onclick = () => {
  // 初始化批量登录内容
  $("#batchPhones").value = "";
  $("#batchList").innerHTML = "";
  $("#batchCodes").value = "";
  $("#batchTip").textContent = "";
  $("#batchProxy").value = "__pool__";
  openModal("batchOpsModal");
  setTimeout(function() { initBatchOpsRegion(); }, 100);
};

// 批量填充验证码并自动登录
$("#btnBatchFillCodes").onclick = async () => {
  const raw = $("#batchCodes").value.trim();
  if (!raw) { alert("请先粘贴手机号-验证码列表"); return; }
  // 解析每行：手机号-验证码 / 手机号 验证码 / 手机号，验证码 / 手机号:验证码
  const codeMap = {};
  for (const line of raw.split("\n")) {
    const l = line.trim();
    if (!l) continue;
    const m = l.split(/[- ，,\t:]/).map(s => s.trim()).filter(s => s);
    if (m.length >= 2 && m[0].length === 11 && /^\d+$/.test(m[0])) {
      codeMap[m[0]] = m[1];
    }
  }
  if (Object.keys(codeMap).length === 0) { alert("没解析到有效数据，格式：手机号-验证码"); return; }
  // 填充到对应的行
  let filled = 0;
  for (const phone in codeMap) {
    const row = document.querySelector(`.batch-row[data-phone="${phone}"]`);
    if (row) {
      const input = row.querySelector('[data-role=code]');
      if (input) {
        input.value = codeMap[phone];
        if (batchState[phone]) batchState[phone].code = codeMap[phone];
        filled++;
      }
    }
  }
  $("#batchTip").textContent = `已填充 ${filled} 个验证码，开始自动登录...`;
  // 自动登录所有填充了验证码的号
  for (const phone in codeMap) {
    if (batchState[phone] && batchState[phone].status === "sent") {
      await batchLoginOne(phone);
      await new Promise(r => setTimeout(r, 500));
    }
  }
};
// 批量地址：加载上次选择的省市区街道
function baLoadLastRegion() {
  try {
    const saved = localStorage.getItem('last_addr_region');
    if (!saved) return;
    const r = JSON.parse(saved);
    if (!r.provinceName) return;
    const pi = matchIndex(REGION, r.provinceName);
    if (pi >= 0) {
      $("#baProv").value = pi;
      baFillCities();
      const ci = matchIndex(REGION[pi].s, r.cityName);
      if (ci >= 0) {
        $("#baCity").value = ci;
        baFillDistricts();
        const di = matchIndex(REGION[pi].s[ci].s, r.districtName);
        if (di >= 0) {
          $("#baDistrict").value = di;
          baFillTowns();
          if (r.townName) {
            const el = $("#baTown");
            [...el.options].forEach((o, i) => {
              if (o.textContent === r.townName || o.textContent.includes(r.townName))
                el.selectedIndex = i;
            });
          }
        }
      }
    }
  } catch(e) {}
}
// 批量地址：保存当前选择的省市区街道
function baSaveLastRegion() {
  try {
    const p = REGION[+$("#baProv").value];
    const c = p && p.s[+$("#baCity").value];
    const d = c && c.s[+$("#baDistrict").value];
    const tv = $("#baTown").value;
    const t = d && tv !== "" ? d.s[+tv] : null;
    if (p && c && d) {
      localStorage.setItem('last_addr_region', JSON.stringify({
        provinceName: p.n, cityName: c.n, districtName: d.n,
        townName: t ? t.n : ''
      }));
    }
  } catch(e) {}
}
$("#btnBaNext").onclick = () => {
  const p = REGION[+$("#baProv").value];
  const c = p && p.s[+$("#baCity").value];
  const d = c && c.s[+$("#baDistrict").value];
  if (!p || !c || !d) return toast("请选择省、市、区/县", "err");
  $("#baStep1").style.display = "none";
  $("#baStep2").style.display = "block";
  $("#baStepTitle").textContent = "第二步：粘贴地址列表";
};
$("#btnBaPrev").onclick = () => {
  $("#baStep1").style.display = "block";
  $("#baStep2").style.display = "none";
  $("#baStepTitle").textContent = "第一步：选择区域";
};
$("#baAddrList").addEventListener("input", () => {
  const lines = splitBatchLines($("#baAddrList").value);
  const valid = lines.filter((l) => parseBatchAddrLine(l) !== null).length;
  $("#baParseTip").textContent = `共 ${lines.length} 行，有效格式 ${valid} 行`;
  $("#baParseTip").style.color = valid === lines.length ? "var(--green)" : "var(--orange)";
});
function baFillProvinces() {
  const prov = $("#baProv");
  prov.innerHTML = '<option value="">请选择省份</option>' +
    REGION.map((p, i) => `<option value="${i}">${p.n}</option>`).join("");
  $("#baCity").innerHTML = '<option value="">请先选省</option>';
  $("#baDistrict").innerHTML = '<option value="">请先选市</option>';
  $("#baTown").innerHTML = '<option value="">请先选区/县</option>';
  prov.onchange = baFillCities;
  $("#baCity").onchange = baFillDistricts;
  $("#baDistrict").onchange = baFillTowns;
}
function baFillCities() {
  const p = REGION[+$("#baProv").value];
  $("#baCity").innerHTML = '<option value="">请选择城市</option>' +
    (p ? p.s.map((c, i) => `<option value="${i}">${c.n}</option>`).join("") : "");
  $("#baDistrict").innerHTML = '<option value="">请先选市</option>';
  $("#baTown").innerHTML = '<option value="">请先选区/县</option>';
  baFillDistricts();
}
function baFillDistricts() {
  const p = REGION[+$("#baProv").value];
  const c = p && p.s[+$("#baCity").value];
  $("#baDistrict").innerHTML = '<option value="">请选择区/县</option>' +
    (c ? c.s.map((d, i) => `<option value="${i}">${d.n}</option>`).join("") : "");
  $("#baTown").innerHTML = '<option value="">请先选区/县</option>';
  baFillTowns();
}
function baFillTowns() {
  const p = REGION[+$("#baProv").value];
  const c = p && p.s[+$("#baCity").value];
  const d = c && c.s[+$("#baDistrict").value];
  $("#baTown").innerHTML = '<option value="">不选街道（可选）</option>' +
    (d ? d.s.map((t, i) => `<option value="${i}">${t.n}</option>`).join("") : "");
}
$("#btnBatchAddrSubmit").onclick = async () => {
  const raw = $("#baAddrList").value.trim();
  if (!raw) return toast("请粘贴地址列表", "err");
  const lines = splitBatchLines(raw);
  const p = REGION[+$("#baProv").value];
  const c = p && p.s[+$("#baCity").value];
  const d = c && c.s[+$("#baDistrict").value];
  const tv = $("#baTown").value;
  const t = d && tv !== "" ? d.s[+tv] : null;
  if (!p || !c || !d) return toast("请选择省、市、区/县", "err");

  // 解析每行：账号-收货人-手机号-详细地址
  const items = [];
  const errors = [];
  for (let i = 0; i < lines.length; i++) {
    const parsed = parseBatchAddrLine(lines[i]);
    if (!parsed) {
      errors.push(`第${i + 1}行格式错误`);
      continue;
    }
    const { mobile, name, addrMobile, address } = parsed;
    if (!/^1\d{10}$/.test(mobile)) {
      errors.push(`第${i + 1}行账号格式错误`);
      continue;
    }
    if (!name || !addrMobile || !address) {
      errors.push(`第${i + 1}行信息不完整`);
      continue;
    }
    items.push({ mobile, name, addrMobile, address });
  }
  if (!items.length) return toast("没有有效的地址数据", "err");
  if (errors.length) toast(`有 ${errors.length} 行格式错误，已跳过`, "err");

  const btn = $("#btnBatchAddrSubmit");
  btn.disabled = true; btn.textContent = "添加中…";
  const r = await post("/api/accounts/batch-address", {
    region: {
      provinceName: p.n, provinceId: p.c,
      cityName: c.n, cityId: c.c,
      districtName: d.n, districtId: d.c,
      townName: t ? t.n : "", townId: t ? t.c : "",
      latitude: c.a || "", longitude: c.o || "",
    },
    items,
  });
  btn.disabled = false; btn.textContent = "开始批量添加";
  if (r.ok) {
    baSaveLastRegion();
    toast(r.message || "批量添加完成", "ok");
    loadAccounts();
    closeModal($("#batchAddrModal"));
  } else {
    toast(r.message || "添加失败", "err");
  }
};

// ---------- 订单 ----------
async function openOrders(mobile) {
  curMobile = mobile;
  $("#orderSub").textContent = mobile;
  $("#orderList").innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  openModal("orderModal");
  await loadOrders();
}
async function loadOrders() {
  const box = $("#orderList");
  // 同时发两个请求，第二个强制用新IP新建session，两个请求走不同代理，谁先回来用谁的
  const p1 = get(`/api/account/${curMobile}/orders?page=1&size=20`);
  const p2 = get(`/api/account/${curMobile}/orders?page=1&size=20&force_new_ip=1`);
  const r = await Promise.race([p1, p2]);
  if (!r.ok) { box.innerHTML = `<div style="color:var(--red)">获取失败：${esc(r.message)}</div>`; return; }
  const orders = (r.data && r.data.orders) || [];
  if (!orders.length) { box.innerHTML = '<div style="color:var(--muted)">暂无订单</div>'; return; }
  box.innerHTML = orders.map((o) => {
    const goods = (o.goods || []).map((g) =>
      `<div class="g"><span>${esc(g.name)}</span><span>×${g.count}</span></div>`).join("");
    return `<div class="order-item" data-oid="${o.orderId}">
      <div class="order-top"><span>订单号 ${o.orderId} · ${fmtTime(o.createTime)} · ${esc(o.deliverMethodDesc)}</span>
        <span class="order-status">${esc(o.statusDesc || ("状态" + o.statusCode))}</span></div>
      <div class="order-goods">${goods}</div>
      <div class="order-top" style="margin-top:6px"><span>${esc(o.storeName)}</span>
        <span class="order-price">${esc(o.priceText)}</span></div>
      <div class="order-foot"><button class="btn sm" data-detail="${o.orderId}">查看详情 / 操作</button></div>
    </div>`;
  }).join("");
  box.querySelectorAll("[data-detail]").forEach((b) =>
    b.onclick = () => openOrderDetail(curMobile, b.dataset.detail));
}
$("#btnOrderRefresh").onclick = loadOrders;
$("#btnOrderCs").onclick = () => {
  if (!curMobile) return toast("请先选择账号", "err");
  $("#csSub").textContent = curMobile;
  // 内嵌 iframe：本地反代 /cs/im（资源全部重写 + 注入该账号登录态）
  const f = $("#csFrame");
  if (f) f.src = "/cs/im?mobile=" + encodeURIComponent(curMobile);
  openModal("csModal");
};

// 联系人工客服
function callHumanService() {
  var phone = "400-818-9999";
  var msg = "茅台官方客服热线：" + phone + "\n\n";
  msg += "服务时间：\n";
  msg += "- 茅台酒、茅台酱香酒业务：24小时全天候人工服务\n";
  msg += "- 赖茅酒业务：工作日8:30-12:00及13:30-17:30\n";
  msg += "- 其余产品业务：工作日9:00-17:00\n\n";
  msg += "点击确定复制电话号码";
  if (confirm(msg)) {
    navigator.clipboard.writeText(phone).then(function() {
      toast("客服电话已复制到剪贴板", "ok");
    }).catch(function() {
      toast("复制失败，请手动复制：" + phone, "err");
    });
  }
}

// ---------- 信息 ----------
async function openInfo(mobile) {
  $("#infoPre").textContent = "加载中…";
  openModal("infoModal");
  const r = await post(`/api/account/${mobile}/refresh`);
  if (!r.ok) { $("#infoPre").textContent = "获取失败：" + (r.message || ""); return; }
  const d = r.data || {};
  const lines = [
    "===== 账号信息 =====",
    "",
    "  手机号：" + (d.mobile || "-"),
    "  用户ID：" + (d.userId || "-"),
    "  实名状态：" + (d.verifyStatusText || (d.verifyStatus === 1 ? "已实名" : "未实名")),
    "  注册日期：" + (d.registerTime || "-"),
    "  生日：" + (d.birthday || "未设置"),
    "  用户标签：" + (d.userTag ?? "-"),
    "",
    "  头像：" + (d.avatarUrl || "-"),
  ];
  $("#infoPre").textContent = lines.join("\n");
}

// ---------- 导出单个账号token ----------
async function exportToken(mobile) {
  const acc = allAccounts.find(a => a.mobile === mobile);
  if (!acc) { toast("账号不存在", "err"); return; }
  const mobile_num = acc.mobile || "";
  const uid = acc.userId || "";
  const token = acc.token || "";
  const cookie = acc.cookie || "";
  const dh = acc.deviceHeaders || {};
  const dev_token = dh.mtDeviceId || "";
  const simple_ua = dh.simpleUserAgent || "";
  let full_ua = dh.userAgent || "";
  const screen = dh.mtRs || "1080*2400";
  // 完整格式和后台导出一致：手机号----uid----token----dev_token----simple_ua----full_ua----cookie----屏幕----1----@@@
  const text = `${mobile_num}----${uid}----${token}----${dev_token}----${simple_ua}----${full_ua}----${cookie}----${screen}----1----@@@`;
  // 复制到剪贴板
  try {
    await navigator.clipboard.writeText(text);
    toast("token已复制到剪贴板", "ok");
  } catch (e) {
    // 降级方案
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    toast("token已复制到剪贴板", "ok");
  }
}

// ---------- 异步获取注册时间（带缓存和限流） ----------
const _registerTimeCache = {};
let _registerTimeQueue = [];
let _registerTimeRunning = false;

async function loadRegisterTime(mobile) {
  // 先检查账号数据中是否已有registerTime
  const acc = allAccounts.find(a => a.mobile === mobile);
  // token已过期或已注销的账号不发起请求，避免弹出错误提示
  if (!acc || !acc.tokenAlive || acc.tokenDaysLeft === 0 || acc.tokenDaysLeft === undefined || acc.cancelled) {
    return;
  }
  if (acc && acc.registerTime) {
    _registerTimeCache[mobile] = acc.registerTime;
    const el = document.querySelector(`.register-time[data-mobile="${mobile}"]`);
    if (el) {
      el.textContent = viewMode === 'card' ? '注册:' + acc.registerTime : acc.registerTime;
      el.style.color = "var(--text)";
    }
    return;
  }
  // 再检查缓存
  if (_registerTimeCache[mobile]) {
    const el = document.querySelector(`.register-time[data-mobile="${mobile}"]`);
    if (el) {
      el.textContent = viewMode === 'card' ? '注册:' + _registerTimeCache[mobile] : _registerTimeCache[mobile];
      el.style.color = "var(--text)";
    }
    return;
  }
  // 加入队列
  _registerTimeQueue.push(mobile);
  if (!_registerTimeRunning) {
    _registerTimeRunning = true;
    // 后台逐个处理，每次间隔500ms，避免限流
    (async () => {
      while (_registerTimeQueue.length > 0) {
        const m = _registerTimeQueue.shift();
        if (_registerTimeCache[m]) continue;
        try {
          const r = await post(`/api/account/${m}/refresh`);
          if (r.ok && r.data && r.data.registerTime) {
            _registerTimeCache[m] = r.data.registerTime;
            const el = document.querySelector(`.register-time[data-mobile="${m}"]`);
            if (el) {
              el.textContent = viewMode === 'card' ? '注册:' + r.data.registerTime : r.data.registerTime;
              el.style.color = "var(--text)";
            }
          } else {
            _registerTimeCache[m] = "";
            const el = document.querySelector(`.register-time[data-mobile="${m}"]`);
            if (el) el.textContent = "";
          }
        } catch (e) {
          _registerTimeCache[m] = "";
        }
        await new Promise(r => setTimeout(r, 500));
      }
      _registerTimeRunning = false;
    })();
  }
}

// ---------- 找回身份（提交申请） ----------
let fiMobile = null;
async function findIdentity(mobile) {
  fiMobile = mobile;
  $("#fiSub").textContent = mobile;
  $("#fiName").value = "";
  $("#fiIdCode").value = "";
  $("#fiTip").textContent = "查询中…";
  $("#btnFiSubmit").disabled = true;
  // 移除可能存在的强制提交复选框
  const oldForce = document.getElementById("fiForceWrap");
  if (oldForce) oldForce.remove();
  openModal("findIdentityModal");
  // 先查询找回身份状态
  try {
    const r = await get(`/api/account/${mobile}/find-identity`);
    if (r.ok && r.data) {
      const status = r.data.status;
      const statusText = r.data.statusText || "";
      const submitNum = r.data.haveSubmitNum != null ? r.data.haveSubmitNum : 0;
      const oldName = r.data.name || '';
      const oldIdCard = r.data.idCardNo || '';
      let infoTip = '';
      if (oldName || oldIdCard) {
        infoTip = `<br><span style="color:#606266;font-size:12px">原实名信息：${oldName} ${oldIdCard}</span>`;
      }
      const numTip = `<br><span style="color:#909399;font-size:12px">已提交次数：${submitNum}/3</span>` + infoTip;
      if (status === 1) {
        $("#fiTip").innerHTML = "找回身份审核中，请勿重复提交" + numTip;
        $("#btnFiSubmit").disabled = true;
        return;
      } else if (status === 3) {
        // 已通过状态：如果实名未完成，允许强制重新提交
        $("#fiTip").innerHTML = `该账号找回身份已通过${statusText ? '（' + statusText + '）' : ''}<br><span style="color:#f56c6c">如实名仍未完成，可勾选下方强制重新提交</span>` + numTip;
        // 添加强制重新提交复选框
        const tipEl = $("#fiTip");
        const wrap = document.createElement("div");
        wrap.id = "fiForceWrap";
        wrap.style.marginTop = "8px";
        wrap.innerHTML = '<label style="cursor:pointer"><input type="checkbox" id="fiForceSubmit" style="margin-right:6px"> 强制重新提交（忽略已通过状态）</label>';
        tipEl.parentNode.insertBefore(wrap, tipEl.nextSibling);
        $("#btnFiSubmit").disabled = false;
        return;
      } else if (status === 2) {
        $("#fiTip").innerHTML = "上次找回身份已被驳回，请重新提交" + numTip;
        $("#btnFiSubmit").disabled = false;
        return;
        return;
      } else if (status === 0) {
        $("#fiTip").innerHTML = "未提交找回身份，请填写真实姓名和身份证号提交" + numTip;
        $("#btnFiSubmit").disabled = false;
        return;
      }
    }
  } catch (e) {}
  $("#fiTip").innerHTML = "未提交找回身份，请填写真实姓名和身份证号提交<br><span style=\"color:#909399;font-size:12px\">已提交次数：0/3</span>";
  $("#btnFiSubmit").disabled = false;
};

$("#btnFiSubmit").onclick = async () => {
  const userName = $("#fiName").value.trim();
  const idCode = $("#fiIdCode").value.trim();
  const forceSubmit = $("#fiForce") ? $("#fiForce").checked : false;
  if (!userName) return toast("请输入真实姓名", "err");
  if (!/^\d{17}[\dXx]$/.test(idCode)) return toast("身份证号应为 18 位（末位可为 X）", "err");
  if (!confirm(`确认为账号 ${fiMobile} 提交找回身份申请？\n姓名：${userName}${forceSubmit ? '\n（强制重新提交）' : ''}`)) return;
  const btn = $("#btnFiSubmit"); btn.disabled = true; btn.textContent = "提交中…";
  const r = await post(`/api/account/${fiMobile}/find-identity/submit`, { userName, idCode, forceSubmit });
  btn.disabled = false; btn.textContent = "提交找回";
  if (r.ok) {
    toast("提交成功，等待审核", "ok");
    closeModal($("#findIdentityModal"));
    loadAccounts();
  } else {
    $("#fiTip").textContent = r.message || "提交失败";
    toast(r.message || "提交失败", "err");
  }
};

// ---------- H5独立登录绑定（订单列表绕过APP单设备限制） ----------
let h5Mobile = null;
async function bindH5Flow(mobile) {
  h5Mobile = mobile;
  $("#h5Sub").textContent = mobile;
  $("#h5Code").value = "";
  $("#h5Tip").textContent = "点击「发送H5验证码」，H5独立登录不受APP单设备限制，绑定后订单列表可正常访问";
  openModal("h5BindModal");
}
$("#btnH5Send").onclick = async () => {
  if (!h5Mobile) return;
  const btn = $("#btnH5Send"); btn.disabled = true; btn.textContent = "发送中…";
  const r = await post(`/api/account/${h5Mobile}/send_code_h5`);
  btn.disabled = false; btn.textContent = "发送H5验证码";
  if (r.ok) { $("#h5Tip").textContent = "H5验证码已发送，请查看手机短信"; toast("已发送", "ok"); }
  else { $("#h5Tip").textContent = r.message || "发送失败"; toast(r.message || "发送失败", "err"); }
};
$("#btnH5Bind").onclick = async () => {
  const code = $("#h5Code").value.trim();
  if (!code) return toast("请输入H5验证码", "err");
  const btn = $("#btnH5Bind"); btn.disabled = true; btn.textContent = "绑定中…";
  const r = await post(`/api/account/${h5Mobile}/bind_h5`, { code });
  btn.disabled = false; btn.textContent = "绑定H5";
  if (r.ok) {
    toast("H5绑定成功，订单列表不受单设备限制", "ok");
    closeModal($("#h5BindModal"));
    loadAccounts();
  } else {
    $("#h5Tip").textContent = r.message || "绑定失败";
    toast(r.message || "绑定失败", "err");
  }
};

// ---------- 地址 ----------
async function openAddr(mobile) {
  curMobile = mobile;
  $("#addrSub").textContent = mobile;
  resetAddrForm();
  // 立即清空旧地址，显示加载中，避免显示前一个账号的地址
  $("#addrList").innerHTML = '<div style="color:var(--muted);padding:20px;text-align:center">加载中...</div>';
  openModal("addrModal");
  // 异步获取实名信息（不阻塞地址加载）
  const acc = (allAccounts || []).find(a => a.mobile === mobile);
  if (acc && !acc.idCardNo && acc.verifyStatus === 1) {
    (async () => {
      try {
        const r = await get(`/api/account/${mobile}/realname-info`);
        if (r.ok && r.data && r.data.idCardNo) {
          acc.idCardNo = r.data.idCardNo;
          acc.userName = r.data.idCardName || acc.userName;
          autoFillReceiverName();
        }
      } catch(e) {}
    })();
  }
  // 立即加载当前账号地址
  await loadAddr();
}
function resetAddrForm(editing) {
  $("#adShipId").value = "";
  ["adName", "adMobile", "adAddress"].forEach((id) => $("#" + id).value = "");
  $("#adDefault").value = "1";
  $("#addrFormTitle").textContent = editing ? "编辑地址" : "新增地址";
  fillProvinces();
  // 非编辑模式下，自动填充上次选择的省市区街道、当前账号手机号、收货人姓名
  if (!editing) {
    loadLastRegion();
    if (curMobile) $("#adMobile").value = curMobile;
    autoFillReceiverName();
  }
}
// 根据实名信息自动填入收货人姓名（姓氏+先生/女士）
function autoFillReceiverName() {
  try {
    const acc = (allAccounts || []).find(a => a.mobile === curMobile);
    if (!acc) return;
    // 提取姓氏（userName第一个字，兼容"用户123456"这种默认用户名）
    let surname = '';
    if (acc.userName && !acc.userName.startsWith('用户')) {
      surname = acc.userName.charAt(0);
    }
    if (!surname) return;
    // 从脱敏身份证号判断性别（倒数第二位：奇数男、偶数女）
    let gender = '';
    const idCard = acc.idCardNo || acc.idCode || '';
    if (idCard && idCard.length >= 2) {
      const genderChar = idCard.charAt(idCard.length - 2);
      if (/[0-9]/.test(genderChar)) {
        gender = (parseInt(genderChar) % 2 === 1) ? '先生' : '女士';
      }
    }
    // 有性别就填"姓氏+先生/女士"，没有性别就只填姓氏
    $("#adName").value = gender ? (surname + gender) : surname;
  } catch(e) {}
}
// 保存上次选择的省市区街道
function saveLastRegion() {
  try {
    const { p, c, d, t } = selectedRegion();
    if (p && c && d) {
      localStorage.setItem('last_addr_region', JSON.stringify({
        provinceName: p.n, cityName: c.n, districtName: d.n,
        townName: t ? t.n : ''
      }));
    }
  } catch(e) {}
}
// 加载上次选择的省市区街道
function loadLastRegion() {
  try {
    const saved = localStorage.getItem('last_addr_region');
    if (!saved) return;
    const r = JSON.parse(saved);
    if (!r.provinceName) return;
    // 逐级回填
    const pi = matchIndex(REGION, r.provinceName);
    if (pi >= 0) {
      $("#adProv").value = pi;
      fillCities();
      const ci = matchIndex(REGION[pi].s, r.cityName);
      if (ci >= 0) {
        $("#adCity").value = ci;
        fillDistricts();
        const di = matchIndex(REGION[pi].s[ci].s, r.districtName);
        if (di >= 0) {
          $("#adDistrict").value = di;
          fillTowns();
          if (r.townName) selectByText("#adTown", r.townName);
        }
      }
    }
  } catch(e) {}
}
// ---- 省 -> 市 -> 区县 -> 街道 四级级联（数据来自 region4.json，值为各级下标）----
function fillProvinces() {
  const prov = $("#adProv");
  prov.innerHTML = '<option value="">请选择省份</option>' +
    REGION.map((p, i) => `<option value="${i}">${p.n}</option>`).join("");
  $("#adCity").innerHTML = '<option value="">请先选省</option>';
  $("#adDistrict").innerHTML = '<option value="">请先选市</option>';
  $("#adTown").innerHTML = '<option value="">请先选区/县</option>';
  prov.onchange = fillCities;
  $("#adCity").onchange = fillDistricts;
  $("#adDistrict").onchange = fillTowns;
}
function fillCities() {
  const p = REGION[+$("#adProv").value];
  $("#adCity").innerHTML = '<option value="">请选择城市</option>' +
    (p ? p.s.map((c, i) => `<option value="${i}">${c.n}</option>`).join("") : "");
  $("#adDistrict").innerHTML = '<option value="">请先选市</option>';
  $("#adTown").innerHTML = '<option value="">请先选区/县</option>';
  fillDistricts();
}
function fillDistricts() {
  const p = REGION[+$("#adProv").value];
  const c = p && p.s[+$("#adCity").value];
  $("#adDistrict").innerHTML = '<option value="">请选择区/县</option>' +
    (c ? c.s.map((d, i) => `<option value="${i}">${d.n}</option>`).join("") : "");
  $("#adTown").innerHTML = '<option value="">请先选区/县</option>';
  fillTowns();
}
function fillTowns() {
  const p = REGION[+$("#adProv").value];
  const c = p && p.s[+$("#adCity").value];
  const d = c && c.s[+$("#adDistrict").value];
  $("#adTown").innerHTML = '<option value="">不选街道（可选）</option>' +
    (d ? d.s.map((t, i) => `<option value="${i}">${t.n}</option>`).join("") : "");
}
function selectByText(sel, text) {
  if (!text) return;
  const el = $(sel);
  [...el.options].forEach((o, i) => {
    if (o.textContent === text || o.textContent.includes(text) || text.includes(o.textContent))
      el.selectedIndex = i;
  });
}
function matchIndex(arr, name) {
  if (!name || !arr) return -1;
  let i = arr.findIndex((x) => x.n === name);
  if (i < 0) i = arr.findIndex((x) => x.n.includes(name) || name.includes(x.n));
  return i;
}
function selectedRegion() {
  const p = REGION[+$("#adProv").value];
  const c = p && p.s[+$("#adCity").value];
  const d = c && c.s[+$("#adDistrict").value];
  const tv = $("#adTown").value;
  const t = d && tv !== "" ? d.s[+tv] : null;
  return { p, c, d, t };
}
async function loadAddr() {
  // 同时发两个请求，第二个强制用新IP新建session，两个请求走不同代理，谁先回来用谁的
  const p1 = get(`/api/account/${curMobile}/address`);
  const p2 = get(`/api/account/${curMobile}/address?force_new_ip=1`);
  const r = await Promise.race([p1, p2]);
  const box = $("#addrList");
  if (!r.ok) { box.innerHTML = `<div style="color:var(--red)">读取失败：${esc(r.message)}</div>`; return; }
  const list = (r.data && r.data.list) || [];
  if (!list.length) { box.innerHTML = '<div style="color:var(--muted)">暂无收货地址</div>'; }
  else {
  box.innerHTML = list.map((a) => `
    <div class="addr-item">
      <div>
        <div><span class="who">${esc(a.name)} ${esc(a.mobile)}</span>
          ${a.isDefault == 1 ? '<span class="tag-default">默认</span>' : ""}</div>
        <div class="full">${esc(a.provinceName)}${esc(a.cityName)}${esc(a.districtName)}${esc(a.townName||"")} ${esc(a.address)}</div>
      </div>
      <div class="ops">
        <button class="btn sm" data-edit='${encodeURIComponent(JSON.stringify(a))}'>编辑</button>
        <button class="btn sm danger" data-del="${a.shipAddressId}">删除</button>
      </div>
    </div>`).join("");
  box.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => fillAddrForm(JSON.parse(decodeURIComponent(b.dataset.edit))));
  box.querySelectorAll("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("确定删除该地址？")) return;
    const r = await post(`/api/account/${curMobile}/address/delete`, { shipAddressId: b.dataset.del });
    toast(r.ok ? "已删除" : r.message || "删除失败", r.ok ? "ok" : "err");
    if (r.ok) loadAddr();
  });
  }
  // 地址拉取后后端异步回写默认地址，延迟刷新卡片（不阻塞地址列表显示）
  setTimeout(() => { try { loadAccounts(); } catch(e) {} }, 1500);
}
function fillAddrForm(a) {
  resetAddrForm(true);
  $("#adShipId").value = a.shipAddressId || "";
  $("#adName").value = a.name || "";
  $("#adMobile").value = a.mobile || "";
  // 逐级回填：先建下级列表再选中（程序设值不触发 onchange）
  const pi = Math.max(0, matchIndex(REGION, a.provinceName));
  $("#adProv").value = pi;
  fillCities();
  const ci = Math.max(0, matchIndex(REGION[pi].s, a.cityName));
  $("#adCity").value = ci;
  fillDistricts();
  const di = Math.max(0, matchIndex(REGION[pi].s[ci].s, a.districtName));
  $("#adDistrict").value = di;
  fillTowns();
  if (a.townName) selectByText("#adTown", a.townName);
  $("#adAddress").value = a.address || "";
  $("#adDefault").value = "1";  // 编辑地址时固定为默认
}
$("#btnAddrSave").onclick = async () => {
  // 检查当前账号是否被顶号（用当前账号手机号，不是收货地址里填的手机号）
  const acc = allAccounts.find(a => a.mobile === curMobile);
  if (acc && (acc.kicked || acc.kickedOut)) {
    return toast("该账号已在其他设备登录，禁止保存地址", "err");
  }
  const { p, c, d, t } = selectedRegion();
  if (!p || !c || !d) return toast("请依次选择 省 / 市 / 区（县）", "err");
  const body = {
    shipAddressId: $("#adShipId").value || undefined,
    name: $("#adName").value.trim(),
    mobile: $("#adMobile").value.trim(),
    provinceName: p.n, provinceId: p.c,
    cityName: c.n, cityId: c.c,
    districtName: d.n, districtId: d.c,
    townName: t ? t.n : "", townId: t ? t.c : "",
    address: $("#adAddress").value.trim(),
    latitude: c.a || "", longitude: c.o || "",
    isDefault: +$("#adDefault").value,
  };
  if (!body.name || !/^1\d{10}$/.test(body.mobile))
    return toast("请正确填写收货人姓名与 11 位手机号", "err");
  if (!body.address) return toast("请填写详细地址（楼栋/门牌号）", "err");
  const btn = $("#btnAddrSave"); btn.disabled = true;
  const r = await post(`/api/account/${curMobile}/address`, body);
  btn.disabled = false;
  if (r.ok) {
    toast("地址已保存", "ok");
    // 第一步：弹框还没关、表单还没重置，先把所有刚填的值读出来
    let newAddr = null;
    try {
      const name = $("#adName").value.trim();
      const mob = $("#adMobile").value.trim();
      const addr = $("#adAddress").value.trim();
      const provSel = $("#adProv");
      const citySel = $("#adCity");
      const distSel = $("#adDistrict");
      const townSel = $("#adTown");
      const pName = provSel.options[provSel.selectedIndex]?.textContent || "";
      const cName = citySel.options[citySel.selectedIndex]?.textContent || "";
      const dName = distSel.options[distSel.selectedIndex]?.textContent || "";
      const tName = townSel.options[townSel.selectedIndex]?.textContent || "";
      newAddr = {
        shipAddressId: $("#adShipId").value || (r.data && r.data.shipAddressId) || "",
        name: name,
        mobile: mob,
        provinceName: pName,
        cityName: cName,
        districtName: dName,
        townName: tName,
        address: addr,
        fullAddress: pName + cName + dName + tName + addr,
        dft: true,
      };
    } catch(e) {
      console.error("读表单值失败:", e);
    }
    // 第二步：正确关闭id是addrModal的弹框
    try { closeModal($("#addrModal")); } catch(e) {}
    try { saveLastRegion(); resetAddrForm(); } catch(e) {}
    // 第三步：更新本地账号数据，立刻重绘卡片，保留搜索筛选状态
    if (newAddr) {
      const acc = allAccounts.find(a => a.mobile === curMobile);
      if (acc) {
        acc.defaultAddress = newAddr;
        acc.shippingAddress = newAddr;
      }
      filterAccounts();
    }
  }
  else toast(r.message || "保存失败", "err");
};

// ---------- 订单详情 / 操作 ----------
let odMobile = null, odId = null, odData = null;
async function openOrderDetail(mobile, oid) {
  odMobile = mobile; odId = oid;
  $("#odSub").textContent = `${mobile} · ${oid}`;
  $("#odBody").innerHTML = "加载中…";
  $("#odActions").innerHTML = '<button class="btn ghost" data-close>关闭</button>';
  openModal("orderDetailModal");
  await loadOrderDetail();
}
async function loadOrderDetail() {
  const r = await get(`/api/account/${odMobile}/order/${odId}`);
  if (!r.ok) { $("#odBody").innerHTML = `<div class="err-text">获取失败：${esc(r.message)}</div>`; return; }
  odData = r.data; renderDetail(odData);
}
function renderDetail(d) {
  const goods = (d.goods || []).map((g) =>
    `<div class="od-goods"><span>${esc(g.name)} ${esc(g.spec || "")}</span><span>×${g.count} ${esc(g.priceText || "")}</span></div>`).join("");
  const tl = (d.timeline || []).map((t) => `<li>${fmtTime(t.time)} ${esc(t.msg)}</li>`).join("");
  // 订单备注：归一化字段 d.note，兜底读原始详情 raw.note，无备注为空串
  const noteText = String(d.note || (d.raw && d.raw.note) || "").trim();
  const row = (k, v) => `<div class="kv"><span>${k}</span><span>${v}</span></div>`;
  $("#odBody").innerHTML = `
    <div class="od-status"><span class="badge">${esc(d.statusDesc)}</span> 订单号 ${d.orderId}</div>
    <div class="od-sec"><h5>商品</h5>${goods}</div>
    <div class="od-sec"><h5>金额</h5>
      ${row("商品总额", esc(d.price.itemTotal))}${row("运费", esc(d.price.freight))}
      <div class="kv b"><span>实付</span><span class="order-price">${esc(d.price.real)}</span></div></div>
    <div class="od-sec"><h5>收货信息</h5>
      ${row("收货人", esc(d.address.name) + " " + esc(d.address.mobile))}
      ${row("地址", esc(d.address.fullAddress))}</div>
    <div class="od-sec"><h5>${esc(d.store.deliveryTag || "门店")}</h5>
      <div>${esc(d.store.name)}</div><div class="muted">${esc(d.store.address)}</div>
      <div class="muted">电话 ${esc(d.store.phone)} · 营业 ${esc(d.store.openTime)}</div></div>
    ${tl ? `<div class="od-sec"><h5>进度</h5><ul class="tl">${tl}</ul></div>` : ""}
    <div class="od-sec"><h5>时间</h5>
      ${row("下单", fmtTime(d.createTime))}${row("支付", d.payTime ? fmtTime(d.payTime) : "-")}
      ${noteText ? row("订单备注", esc(noteText)) : ""}
      ${row("提货/确认", d.confirmTime ? fmtTime(d.confirmTime) : (d.pickUpTime ? fmtTime(d.pickUpTime) : "-"))}</div>`;
  const acts = [];
  if (d.invoice.showElect) acts.push('<button class="btn" id="odInv1">电子发票</button>');
  if (d.invoice.showSaleDoc) acts.push('<button class="btn" id="odInv2">电子销售单</button>');
  if (d.showLogistics || d.deliverMethod === 1) acts.push('<button class="btn" id="odLogi">查看物流</button>');
  if (d.canUpdate) acts.push('<button class="btn" id="odEdit">修改订单</button>');
  if (d.canCancel) acts.push('<button class="btn danger" id="odCancel">取消订单</button>');
  if (d.canConfirm) acts.push('<button class="btn" id="odConfirm">确认收货</button>');
  acts.push('<button class="btn ghost" data-close>关闭</button>');
  $("#odActions").innerHTML = acts.join("");
  bindDetailActions();
}
function bindDetailActions() {
  const getInvoice = async (t, label) => {
    toast("正在获取" + label + "…");
    const r = await get(`/api/account/${odMobile}/order/${odId}/receipt?type=${t}`);
    const u = r.data && (r.data.downloadUrl || r.data.previewUrl);
    if (r.ok && u) { window.open(u, "_blank"); toast("已打开" + label, "ok"); }
    else toast(r.message || "当前订单暂无可查看的" + label, "err");
  };
  const b1 = $("#odInv1");
  if (b1) {
    b1.onclick = () => getInvoice(1, "电子发票");
    // 长按3秒触发重开发票
    let pressTimer = null;
    b1.addEventListener('mousedown', () => {
      pressTimer = setTimeout(() => {
        openRedrawInvoice();
        pressTimer = null;
      }, 3000);
    });
    b1.addEventListener('mouseup', () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } });
    b1.addEventListener('mouseleave', () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } });
  }
  const b2 = $("#odInv2"); if (b2) b2.onclick = () => getInvoice(2, "电子销售单");
  const bl = $("#odLogi"); if (bl) bl.onclick = openLogistics;
  const be = $("#odEdit"); if (be) be.onclick = editOrder;
  const bc = $("#odCancel"); if (bc) bc.onclick = cancelOrderFlow;
  const bcf = $("#odConfirm"); if (bcf) bcf.onclick = confirmFlow;
  const bs = $("#odService"); if (bs) bs.onclick = openCustomerService;
}

// 换开发票：在订单详情内切换视图，填抬头/税号/手机号提交
function openRedrawInvoice() {
  $("#odBody").innerHTML = `
    <div style="padding:10px;">
      <div class="form-row"><label>发票抬头（单位名称）</label><input id="rfTitle" type="text" placeholder="例：贵州茅台酒股份有限公司"></div>
      <div class="form-row"><label>统一社会信用代码</label><input id="rfTaxNo" type="text" placeholder="例：91520000MA6XXXXXXX"></div>
      <div class="form-row"><label>收票手机号</label><input id="rfPhone" type="text" placeholder="接收发票的手机号"></div>
    </div>`;
  $("#odActions").innerHTML = '<button class="btn" id="rfBack">返回详情</button><button class="btn primary" id="rfSubmit">提交重开</button>';
  $("#rfBack").onclick = () => openOrderDetail(odMobile, odId);
  $("#rfSubmit").onclick = async () => {
    const title = $("#rfTitle").value.trim();
    const taxNo = $("#rfTaxNo").value.trim();
    const phone = $("#rfPhone").value.trim();
    if (!title) { toast("请填写发票抬头", "err"); return; }
    if (!/^1\d{10}$/.test(phone)) { toast("收票手机号格式不正确", "err"); return; }
    toast("正在提交重开申请…");
    const r = await post('/api/order/invoice/update', { mobile: odMobile, orderId: odId, title, taxNo, phone });
    if (r.ok) { toast("重开发票提交成功", "ok"); setTimeout(() => openOrderDetail(odMobile, odId), 800); }
    else toast(r.message || "重开失败", "err");
  };
}

// 联系客服 - 打开在线客服页面
function openCustomerService() {
  const csUrl = "https://h5.moutai519.com.cn/mt/im";
  const html = `
    <div style="padding:20px;text-align:center;">
      <div style="font-size:48px;margin-bottom:16px;">💬</div>
      <h3 style="margin-bottom:16px;">在线客服</h3>
      <div style="background:#f5f7fa;padding:20px;border-radius:8px;margin-bottom:16px;">
        <div style="font-size:18px;color:#333;margin-bottom:12px;">i茅台官方在线客服</div>
        <div style="color:#666;font-size:14px;margin-bottom:8px;">机器人小茅 7×24小时在线</div>
        <div style="color:#999;font-size:13px;">点击下方按钮打开在线客服聊天页面</div>
      </div>
      <div style="color:#999;font-size:12px;margin-bottom:16px;">
        支持咨询：注册、实名认证、支付、提货等问题
      </div>
      <button class="btn primary" id="odOpenCs" style="width:100%;padding:12px;font-size:16px;">打开在线客服</button>
    </div>`;
  $("#odBody").innerHTML = html;
  $("#odActions").innerHTML = '<button class="btn" id="odBack">返回详情</button><button class="btn ghost" data-close>关闭</button>';
  const back = $("#odBack");
  if (back) back.onclick = () => renderDetail(odData);
  const openBtn = $("#odOpenCs");
  if (openBtn) openBtn.onclick = () => {
    window.open(csUrl, "_blank");
    toast("已打开在线客服页面", "ok");
  };
}
// 查看物流：物流公司 / 运单号 / 轨迹时间线
async function openLogistics() {
  $("#lgSub").textContent = `${odMobile} · ${odId}`;
  $("#lgBody").innerHTML = "加载中…";
  openModal("logisticsModal");
  const r = await get(`/api/account/${odMobile}/order/${odId}/logistics`);
  if (!r.ok || !r.data) {
    $("#lgBody").innerHTML = `<div class="err-text">暂无物流信息：${esc(r.message || "")}</div>`;
    return;
  }
  const L = r.data;
  const steps = (L.steps || []).map((s) =>
    `<li><div class="lg-type">${esc(s.type)}</div><div class="lg-desc">${esc(s.desc)}</div><div class="lg-time">${esc(s.time)}</div></li>`).join("");
  $("#lgBody").innerHTML = `
    <div class="lg-head">
      <span><b>物流公司</b> ${esc(L.company) || "-"}</span>
      <span><b>运单号</b> <span class="num" id="lgNum" title="点击复制">${esc(L.num) || "-"}</span></span>
      ${L.tel ? `<span><b>客服电话</b> ${esc(L.tel)}</span>` : ""}
    </div>
    ${steps ? `<ul class="lg-track">${steps}</ul>` : '<div class="muted">暂无物流轨迹（可能尚未发货）</div>'}`;
  const num = $("#lgNum");
  if (num && L.num) num.onclick = () => {
    if (navigator.clipboard) navigator.clipboard.writeText(L.num);
    toast("运单号已复制", "ok");
  };
}
async function editOrder() {
  $("#oeSub").textContent = `${odMobile} · ${odId}`;
  // 获取订单详情中的地址信息
  const orderAddr = (odData.raw && odData.raw.userAddressTO) || {};
  const fullAddr = orderAddr.fullAddress || "";
  // 拉账号地址列表，找到匹配的地址
  const ar = await get(`/api/account/${odMobile}/address`);
  const alist = (ar.ok && ar.data && ar.data.list) || [];
  // 找到与订单地址匹配的地址（通过fullAddress匹配）
  let matchedAddr = null;
  for (const a of alist) {
    if (a.fullAddress === fullAddr || (fullAddr && a.fullAddress && a.fullAddress.includes(fullAddr.substring(fullAddr.length - 20)))) {
      matchedAddr = a;
      break;
    }
  }
  // 如果没找到匹配的，用第一个地址
  if (!matchedAddr && alist.length) matchedAddr = alist[0];
  
  if (matchedAddr) {
    $("#oeProvName").value = matchedAddr.provinceName || "";
    $("#oeCityName").value = matchedAddr.cityName || "";
    $("#oeDistrictName").value = matchedAddr.districtName || "";
    $("#oeTownName").value = matchedAddr.townName || "";
    $("#oeAddress").value = matchedAddr.address || "";
    $("#oeShipAddressId").value = matchedAddr.shipAddressId || "";
    $("#oeProvinceId").value = matchedAddr.provinceId || "";
    $("#oeCityId").value = matchedAddr.cityId || "";
    $("#oeDistrictId").value = matchedAddr.districtId || "";
    $("#oeTownId").value = matchedAddr.townId || "";
    $("#oeAddrName").value = matchedAddr.name || "";
    $("#oeAddrMobile").value = matchedAddr.mobile || "";
    $("#oeLongitude").value = matchedAddr.longitude || "";
    $("#oeLatitude").value = matchedAddr.latitude || "";
    $("#oeTip").textContent = "";
  } else {
    $("#oeTip").textContent = "未找到匹配的收货地址，无法修改";
  }
  openModal("orderEditModal");
}

function toggleOeAddrMode() {
  const mode = document.querySelector('input[name="oeAddrMode"]:checked').value;
  $("#oeExistingAddrBox").style.display = mode === "existing" ? "block" : "none";
  $("#oeNewAddrBox").style.display = mode === "new" ? "block" : "none";
}

async function initOeRegion() {
  if (!REGION || !REGION.length) {
    try { REGION = await (await fetch("region4.json")).json(); } catch (e) { REGION = []; }
  }
  const provSel = $("#oeProv");
  if (!provSel) return;
  provSel.innerHTML = '<option value="">请选择省份</option>' +
    REGION.map((p, i) => `<option value="${i}">${p.n}</option>`).join("");
  $("#oeCity").innerHTML = '<option value="">请先选省</option>';
  $("#oeDistrict").innerHTML = '<option value="">请先选市</option>';
  $("#oeTown").innerHTML = '<option value="">请先选区/县</option>';
  const oeFillCities = () => {
    const p = REGION[+provSel.value];
    $("#oeCity").innerHTML = '<option value="">请选择城市</option>' +
      (p ? p.s.map((c, i) => `<option value="${i}">${c.n}</option>`).join("") : "");
    $("#oeDistrict").innerHTML = '<option value="">请先选市</option>';
    $("#oeTown").innerHTML = '<option value="">请先选区/县</option>';
    oeFillDistricts();
  };
  const oeFillDistricts = () => {
    const p = REGION[+provSel.value];
    const c = p && p.s[+$("#oeCity").value];
    $("#oeDistrict").innerHTML = '<option value="">请选择区/县</option>' +
      (c ? c.s.map((d, i) => `<option value="${i}">${d.n}</option>`).join("") : "");
    $("#oeTown").innerHTML = '<option value="">请先选区/县</option>';
    oeFillTowns();
  };
  const oeFillTowns = () => {
    const p = REGION[+provSel.value];
    const c = p && p.s[+$("#oeCity").value];
    const d = c && c.s[+$("#oeDistrict").value];
    $("#oeTown").innerHTML = '<option value="">不选街道（可选）</option>' +
      (d ? d.s.map((t, i) => `<option value="${i}">${t.n}</option>`).join("") : "");
  };
  provSel.onchange = oeFillCities;
  $("#oeCity").onchange = oeFillDistricts;
  $("#oeDistrict").onchange = oeFillTowns;
}
$("#btnOeSubmit").onclick = async () => {
  const shipId = $("#oeShipAddressId").value;
  if (!shipId) return toast("未找到匹配的收货地址", "err");
  const address = $("#oeAddress").value.trim();
  if (!address) return toast("请填写详细地址", "err");
  if (!confirm("确认修改订单收货地址？")) return;
  const btn = $("#btnOeSubmit"); btn.disabled = true; btn.textContent = "提交中…";
  try {
    // 直接把完整地址传给订单修改接口，后端自动用不顶号的upsert_address存地址，再只传ID改订单
    const ei = odData.editInfo || {};
    const payload = {
      deliverMethod: odData.deliverMethod || 1,
      orderLevel: odData.orderLevel || 2,
      itemList: ei.itemList || [],
      addressInfo: {
        shipAddressId: +shipId,
        name: $("#oeAddrName").value,
        mobile: $("#oeAddrMobile").value,
        provinceName: $("#oeProvName").value,
        provinceId: $("#oeProvinceId").value,
        cityName: $("#oeCityName").value,
        cityId: $("#oeCityId").value,
        districtName: $("#oeDistrictName").value,
        districtId: $("#oeDistrictId").value,
        townName: $("#oeTownName").value,
        townId: $("#oeTownId").value,
        address: address,
        longitude: $("#oeLongitude").value,
        latitude: $("#oeLatitude").value,
      },
    };
    const r = await post(`/api/account/${odMobile}/order/${odId}/update`, payload);
    btn.disabled = false; btn.textContent = "提交修改";
    const ok = r.ok && String((r.data || {}).updateResult) === "true";
    if (r.ok && (ok || (r.data || {}).updateResult === undefined)) {
      toast("订单地址修改成功", "ok"); closeModal($("#orderEditModal")); loadOrderDetail();
    } else toast((r.data && r.data.description) || r.message || "订单修改失败", "err");
  } catch (e) {
    btn.disabled = false; btn.textContent = "提交修改";
    toast("提交失败: " + e.message, "err");
  }
};
async function confirmFlow() {
  if (!confirm("确认为该订单执行「确认收货」？")) return;
  const r = await post(`/api/account/${odMobile}/order/${odId}/confirm`);
  toast(r.ok ? "已确认收货" : (r.message || "操作失败"), r.ok ? "ok" : "err");
  if (r.ok) loadOrderDetail();
}
async function cancelOrderFlow() {
  const rr = await get(`/api/account/${odMobile}/cancel-reasons`);
  const reasons = (rr.ok && rr.data && rr.data.reasons) || [];
  if (!reasons.length) return toast("获取取消原因失败", "err");
  const ans = prompt("取消订单，请输入原因序号：\n" + reasons.map((x, i) => `${i + 1}. ${x.value}`).join("\n"), "1");
  if (ans === null) return;
  const idx = parseInt(ans, 10) - 1;
  if (!reasons[idx]) return toast("序号无效", "err");
  if (!confirm(`确认以「${reasons[idx].value}」取消订单？取消后无法恢复。`)) return;
  const r = await post(`/api/account/${odMobile}/order/${odId}/cancel`,
    { reason: reasons[idx].code, orderStatus: odData.statusCode });
  toast(r.ok ? "取消申请已提交" : (r.message || "取消失败"), r.ok ? "ok" : "err");
  if (r.ok) loadOrderDetail();
}

// ---------- 代理池 ----------
const btnProxy = document.getElementById("btnProxy");
if (btnProxy) btnProxy.onclick = openProxy;
function togglePxBox() {
  const m = $("#pxMode").value;
  $("#pxApiBox").style.display = m === "api" ? "block" : "none";
  // 手动代理已移除
}
async function openProxy() {
  const r = await get("/api/proxy/config"); const c = r.data || {};
  $("#pxMode").value = c.mode || "none";
  $("#pxApiUrl").value = c.apiUrl || "";
  $("#pxApiUsername").value = c.apiUsername || "";
  $("#pxApiPassword").value = c.apiPassword || "";
  $("#pxStrategy").value = c.strategy || "rotate";
  $("#pxTtl").value = c.ttlSec || 60;
  // 手动代理已移除
  togglePxBox(); $("#pxResult").textContent = "尚未提取";
  openModal("proxyModal");
}
$("#pxMode").onchange = togglePxBox;
function pxBody() {
  return {
    mode: $("#pxMode").value, apiUrl: $("#pxApiUrl").value.trim(),
    apiUsername: $("#pxApiUsername").value.trim(),
    apiPassword: $("#pxApiPassword").value.trim(),

    strategy: $("#pxStrategy").value, ttlSec: parseInt($("#pxTtl").value, 10) || 60,
  };
}
$("#btnPxSave").onclick = async () => {
  const r = await post("/api/proxy/config", pxBody());
  toast(r.ok ? "代理配置已保存" : (r.message || "保存失败"), r.ok ? "ok" : "err");
  if (r.ok) closeModal($("#proxyModal"));
};
$("#btnPxFetch").onclick = async () => {
  await post("/api/proxy/config", pxBody());
  const r = await post("/api/proxy/fetch");
  $("#pxResult").textContent = (r.message || "") + "\n" + ((r.data && r.data.list) || []).join("\n");
  toast(r.message, r.ok ? "ok" : "err");
};
$("#btnPxView").onclick = async () => {
  const r = await get("/api/proxy/list?force=1");
  const l = (r.data && r.data.list) || [];
  $("#pxResult").textContent = `当前可用 ${l.length} 个：\n` + l.join("\n");
};

// 单账号代理绑定
let apMobile = null;
function openAccProxy(mobile) {
  apMobile = mobile; $("#apSub").textContent = mobile;
  // 打开弹框默认显示代理池自动分配
  $("#apCurrent").textContent = "当前：代理池自动分配";
  // 打开弹框默认选中代理池自动分配
  document.querySelectorAll("input[name=apMode]").forEach((ra) => { ra.checked = ra.value === "__pool__"; });
  openModal("accProxyModal");
}
$("#btnApSave").onclick = async () => {
  const url = document.querySelector("input[name=apMode]:checked").value;
  const r = await post(`/api/account/${apMobile}/proxy`, { proxyUrl: url });
  toast(r.ok ? "代理已设置" : "设置失败", r.ok ? "ok" : "err");
  if (r.ok) closeModal($("#accProxyModal"));
};

// ---------- 地区数据 & 启动 ----------
const btnReload = document.getElementById("btnReload");
if (btnReload) {
  btnReload.onclick = () => {
    // 点"刷新列表"始终回到全部账号视图：重置分组与搜索，避免筛选导致"账号消失"
    currentGroup = '__all__';
    $("#searchInput").value = "";
    renderGroups();
    loadAccounts().then(() => toast("已刷新", "ok"));
  };
}
$("#btnRemote").onclick = function(){ showRemoteLink('remote'); };
document.getElementById('btnCleanExpired').addEventListener('click', async function() {
  const expired = allAccounts.filter(a => !a.tokenAlive);
  const cancelled = allAccounts.filter(a => a.cancelled);
  const toClean = [...new Map([...expired, ...cancelled].map(a => [a.mobile, a])).values()];
  if (toClean.length === 0) { alert("没有过期或已注销账号"); return; }
  if (!confirm(`确定清理 ${toClean.length} 个账号吗？\n（过期${expired.length}个，已注销${cancelled.length}个）`)) return;
  const r = await post("/api/accounts/clean-expired");
  if (r.ok) {
    alert(`已清理 ${r.data.deleted} 个过期/注销账号`);
    loadAccounts();
  } else {
    alert(r.message || "清理失败");
  }
});;

function copyText(text){
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  document.body.removeChild(ta);
}

// 显示远程添加链接弹框（旧五步页面：登录→实名→填地址）
function showRemoteLink(kind) {
  var _unEl = document.getElementById('currentUsername');
  const username = (_unEl ? (_unEl.textContent || '') : '') || 'admin';
  const path = '/remote';
  const title = '📱 远程添加账号';
  const desc = '把下面的链接发给朋友，手机打开即可添加账号';
  const link = `${window.location.origin}/remote/index.html?username=${encodeURIComponent(username)}`;
  const titleEl = document.getElementById('remoteLinkTitle');
  const descEl = document.getElementById('remoteLinkDesc');
  if (titleEl) titleEl.textContent = title;
  if (descEl) descEl.textContent = desc;
  document.getElementById('remoteLinkInput').value = link;
  renderRemoteQr(link);
  document.getElementById('remoteLinkModal').style.display = 'flex';
  loadRemoteSwitch();
}

// 加载当前用户的远程登录开关状态
async function loadRemoteSwitch() {
  try {
    const r = await fetch('/api/user/remote_switch');
    const d = await r.json();
    const enabled = (d.ok && d.data) ? d.data.enabled !== false : true;
    const cb = document.getElementById('remoteSwitch');
    if (cb) cb.checked = enabled;
    applyRemoteSwitchUI(enabled);
  } catch (e) { console.error('加载远程开关失败', e); }
}

// 切换远程登录开关
async function toggleRemoteSwitch(enabled) {
  applyRemoteSwitchUI(enabled);
  try {
    await fetch('/api/user/remote_switch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !!enabled })
    });
  } catch (e) { console.error('保存远程开关失败', e); }
}

// 应用开关 UI（开启：绿色+圆点在右；关闭：灰色+圆点在左）
function applyRemoteSwitchUI(enabled) {
  const slider = document.getElementById('remoteSwitchSlider');
  const dot = document.getElementById('remoteSwitchDot');
  const label = document.getElementById('remoteSwitchLabel');
  const tip = document.getElementById('remoteSwitchTip');
  if (slider) slider.style.background = enabled ? '#22c55e' : '#cbd5e1';
  if (dot) dot.style.left = enabled ? '25px' : '3px';
  if (label) {
    label.textContent = enabled ? '已开启 · 他人可通过链接添加' : '已关闭 · 链接暂不可用';
    label.style.color = enabled ? '#16a34a' : '#94a3b8';
  }
  if (tip) tip.style.display = enabled ? 'none' : 'block';
}

// 渲染远程链接二维码（SVG 矢量，手机扫码直达链接；库未加载或生成失败时隐藏二维码区，不影响复制链接）
function renderRemoteQr(url) {
  const wrap = document.getElementById('remoteQrWrap');
  const box = document.getElementById('remoteQrBox');
  if (!wrap || !box || typeof qrcode === 'undefined') {
    if (wrap) wrap.style.display = 'none';
    return;
  }
  try {
    const qr = qrcode(0, 'M');
    qr.addData(url, 'Byte');
    qr.make();
    box.innerHTML = qr.createSvgTag({cellSize: 6, margin: 16, scalable: true, alt: '远程添加账号二维码'});
    const svg = box.querySelector('svg');
    if (svg) {
      svg.style.width = '180px';
      svg.style.height = '180px';
      svg.style.display = 'block';
      svg.style.margin = '0 auto';
    }
    wrap.style.display = 'block';
  } catch (e) {
    console.error('二维码生成失败:', e);
    box.innerHTML = '';
    wrap.style.display = 'none';
  }
}

// 关闭弹框时清空二维码，避免下次打开残留旧图
function clearRemoteQr() {
  const wrap = document.getElementById('remoteQrWrap');
  const box = document.getElementById('remoteQrBox');
  if (box) box.innerHTML = '';
  if (wrap) wrap.style.display = 'none';
}

// 关闭远程链接弹框
function closeRemoteModal() {
  clearRemoteQr();
  document.getElementById('remoteLinkModal').style.display = 'none';
}

// 复制远程链接
function copyRemoteLink() {
  const input = document.getElementById('remoteLinkInput');
  input.select();
  document.execCommand('copy');
  alert('链接已复制');
}

// 修改密码
async function changePassword() {
  const oldPwd = prompt('请输入旧密码：');
  if (!oldPwd) return;
  const newPwd = prompt('请输入新密码：');
  if (!newPwd) return;
  const r = await post('/api/user/change_password', {old_password: oldPwd, new_password: newPwd});
  if (r.ok) {
    alert('密码修改成功，请重新登录');
    logout();
  } else {
    alert(r.message || '修改失败');
  }
}

// 退出登录
async function logout() {
  await fetch('/api/user/logout', {method: 'POST'});
  window.location.href = '/login.html';
}

(async function init() {
  // 先检查用户登录
  try {
    const userR = await fetch('/api/user/info');
    const userData = await userR.json();
    if (!userData.ok) {
      console.warn('user/info 未返回 ok，跳过登录检查');
    }
    // 显示当前用户名（到期概念已移除）
    const username = (userData.data && userData.data.username) || 'admin';
    const _unEl = document.getElementById('currentUsername');
    if (_unEl) _unEl.textContent = username;
    window._forceAddrAuth = true;
  } catch (e) {
    // 获取用户信息失败不跳登录页（登录功能已关闭），继续正常加载
    console.warn('user/info 获取失败:', e);
  }
  // 先加载账号，最快显示
  await loadAccounts();
  await loadGroups();
  // 其他数据后台并行加载
  (async () => {
    try { REGION = await (await fetch("region4.json")).json(); } catch (e) { REGION = []; }
    try { checkAnnouncement(); } catch(e) {}
  })();
  // startRemoteSyncMonitor(); // 已去掉自动检测轮询
  // 绑定新建分组按钮
  const btnAddGroup = document.getElementById("btnAddGroup");
  if (btnAddGroup) btnAddGroup.addEventListener("click", createGroup);
  // 绑定默认分组按钮点击事件
  document.querySelectorAll('.group-item[data-group="__all__"], .group-item[data-group="__ungrouped__"]').forEach(btn => {
    btn.addEventListener('click', () => selectGroup(btn.dataset.group));
  });
})();

// 远程添加账号自动检测
let _lastAccountCount = 0;
function startRemoteSyncMonitor() {
  _lastAccountCount = allAccounts.length;
  setInterval(async () => {
    try {
      const r = await get("/api/accounts");
      if (r.ok) {
        const currentCount = r.data.length;
        if (currentCount > _lastAccountCount && _lastAccountCount > 0) {
          // 检测到新账号，自动刷新
          await loadAccounts();
          toast("检测到远程添加的新账号，已自动刷新", "ok");
        }
        _lastAccountCount = currentCount;
      }
    } catch (e) {}
  }, 60000);
}

// ---------- 公告检查 ----------
async function checkAnnouncement() {
  try {
    const r = await get("/api/announcement");
    if (r.ok && r.data && r.data.enabled && r.data.content) {
      document.getElementById("announcementTitle").textContent = r.data.title || "系统公告";
      document.getElementById("announcementDate").textContent = r.data.date || "";
      document.getElementById("announcementContent").innerHTML = r.data.content.replace(/\n/g, "<br>");
      openModal("announcementModal");
    }
  } catch (e) {
    // 公告检查失败不影响使用
  }
}

// ========== 批量操作账号 ==========
document.addEventListener('DOMContentLoaded', function() {
  // 打开批量操作弹框
  const btnBatchOps = document.getElementById('btnBatchOps');
  if (btnBatchOps) {
    btnBatchOps.addEventListener('click', function() {
      openModal('batchOpsModal');
      initBatchOpsRegion();
      // 填充分组下拉
      const sel = document.getElementById('batchGroup');
      if (sel) sel.innerHTML = '<option value="">未分组</option>' + allGroups.map(g => `<option value="${g.name}">${g.name}</option>`).join('');
    });
  }

  // 选项卡切换
  document.querySelectorAll('.batch-tab').forEach(function(tab) {
    tab.addEventListener('click', function() {
      const tabName = this.getAttribute('data-tab');
      // 切换选项卡样式
      document.querySelectorAll('.batch-tab').forEach(function(t) {
        t.classList.remove('active');
        t.style.color = '#606266';
        t.style.borderBottomColor = 'transparent';
        t.style.fontWeight = 'normal';
      });
      this.classList.add('active');
      this.style.color = '#409eff';
      this.style.borderBottomColor = '#409eff';
      this.style.fontWeight = '600';
      // 切换内容
      document.querySelectorAll('.batch-tab-content').forEach(function(c) {
        c.style.display = 'none';
      });
      document.getElementById('batchTab' + tabName.charAt(0).toUpperCase() + tabName.slice(1)).style.display = 'block';
    });
  });

  // 批量地址：表格文件上传
  const boAddrFile = document.getElementById('boAddrFile');
  if (boAddrFile) {
    boAddrFile.addEventListener('change', async function(e) {
      const file = e.target.files[0];
      if (!file) return;
      document.getElementById('boAddrFileName').textContent = '正在解析: ' + file.name + ' ...';
      try {
        // 读取文件转 base64
        const reader = new FileReader();
        reader.onload = async function(ev) {
          const base64 = ev.target.result.split(',')[1];
          const ext = file.name.split('.').pop().toLowerCase();
          // 上传到后端解析
          const r = await post('/api/parse_address_file', {
            filename: file.name,
            ext: ext,
            content: base64
          });
          if (r.ok && r.data && r.data.text) {
            document.getElementById('boAddrList').value = r.data.text;
            document.getElementById('boAddrFileName').textContent =
              '已解析 ' + (r.data.count || 0) + ' 条地址数据，可继续编辑或直接提交';
            document.getElementById('boAddrTip').innerHTML =
              '<span style="color:#67c23a">表格解析成功，共 ' + (r.data.count || 0) + ' 条</span>';
          } else {
            document.getElementById('boAddrFileName').textContent = '解析失败';
            toast(r.message || '表格解析失败', 'err');
          }
        };
        reader.readAsDataURL(file);
      } catch (err) {
        document.getElementById('boAddrFileName').textContent = '读取文件失败';
        toast('读取文件失败: ' + err.message, 'err');
      }
      // 重置 input，允许重复选择同一文件
      e.target.value = '';
    });
  }

  // 批量地址提交
  const btnBoAddrSubmit = document.getElementById('btnBoAddrSubmit');
  if (btnBoAddrSubmit) {
    btnBoAddrSubmit.addEventListener('click', async function() {
      const raw = document.getElementById('boAddrList').value.trim();
      if (!raw) { toast('请粘贴地址列表', 'err'); return; }
      const lines = splitBatchLines(raw);
      const p = REGION[+document.getElementById('boProv').value];
      const c = p && p.s[+document.getElementById('boCity').value];
      const d = c && c.s[+document.getElementById('boDistrict').value];
      const tv = document.getElementById('boTown').value;
      const t = d && tv !== '' ? d.s[+tv] : null;
      if (!p || !c || !d) { toast('请选择省、市、区/县', 'err'); return; }
      const items = [];
      for (let i = 0; i < lines.length; i++) {
        const parsed = parseBatchAddrLine(lines[i]);
        if (!parsed) continue;
        const { mobile, name, addrMobile, address } = parsed;
        if (!/^1\d{10}$/.test(mobile)) continue;
        if (!name || !addrMobile || !address) continue;
        items.push({ mobile, name, addrMobile, address });
      }
      if (!items.length) { toast('没有有效的地址数据', 'err'); return; }
      this.disabled = true;
      this.textContent = '添加中...';
      const r = await post('/api/accounts/batch-address', {
        region: {
          provinceName: p.n, provinceId: p.c,
          cityName: c.n, cityId: c.c,
          districtName: d.n, districtId: d.c,
          townName: t ? t.n : '', townId: t ? t.c : '',
          latitude: c.a || '', longitude: c.o || '',
        },
        items,
      });
      this.disabled = false;
      this.textContent = '开始批量添加地址';
      if (r.ok) {
        const data = r.data || {};
        const results = data.results || [];
        const failedList = results.filter(item => !item.ok);
        const kickedList = data.kicked || [];
        let html = '<div style="margin-bottom:8px">';
        html += '<span style="color:#67c23a">成功 ' + (data.success || 0) + '/' + (data.total || 0) + '</span>';
        if (failedList.length > 0) {
          html += '，<span style="color:#f56c6c">失败 ' + failedList.length + ' 个</span>';
        }
        if (kickedList.length > 0) {
          html += '，<span style="color:#e6a23c">跳过被顶号 ' + kickedList.length + ' 个</span>';
        }
        html += '</div>';
        // 失败详情
        if (failedList.length > 0) {
          html += '<div style="max-height:150px;overflow-y:auto;border:1px solid #f56c6c;border-radius:4px;padding:8px;background:#fef0f0">';
          html += '<div style="font-weight:bold;color:#f56c6c;margin-bottom:6px">失败账号详情：</div>';
          failedList.forEach(function(item) {
            html += '<div style="font-size:12px;padding:2px 0"><span style="font-family:monospace">' + (item.mobile || '未知') + '</span>：<span style="color:#606266">' + (item.message || '未知原因') + '</span></div>';
          });
          html += '</div>';
        }
        // 被顶号详情
        if (kickedList.length > 0) {
          html += '<div style="margin-top:8px;max-height:100px;overflow-y:auto;border:1px solid #e6a23c;border-radius:4px;padding:8px;background:#fdf6ec">';
          html += '<div style="font-weight:bold;color:#e6a23c;margin-bottom:6px">被顶号跳过（请重新登录后再添加）：</div>';
          kickedList.forEach(function(mobile) {
            html += '<div style="font-size:12px;padding:2px 0;font-family:monospace">' + mobile + '</div>';
          });
          html += '</div>';
        }
        document.getElementById('boAddrTip').innerHTML = html;
        if (failedList.length > 0) {
          toast('批量添加完成：成功 ' + (data.success || 0) + '，失败 ' + failedList.length + ' 个', 'warn');
        } else {
          toast(r.message || '批量添加完成', 'ok');
        }
        loadAccounts();
      } else {
        toast(r.message || '添加失败', 'err');
        document.getElementById('boAddrTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
      }
    });
  }

  // 批量实名提交
  const btnBoRealnameSubmit = document.getElementById('btnBoRealnameSubmit');
  if (btnBoRealnameSubmit) {
    btnBoRealnameSubmit.addEventListener('click', async function() {
      const text = document.getElementById('boRealnameList').value.trim();
      if (!text) { toast('请粘贴账号-姓名-身份证号', 'warn'); return; }
      const lines = splitBatchLines(text);
      const items = lines.map(parseBatchIdLine).filter(i => i && i.mobile && i.name && i.idcode);
      if (items.length === 0) { toast('没有有效的数据', 'warn'); return; }
      this.disabled = true;
      this.textContent = '提交中...';
      document.getElementById('boRealnameTip').innerHTML = '<span style="color:#409eff">正在提交 ' + items.length + ' 个账号...</span>';
      try {
        const r = await post('/api/batch/realname/submit', { items: items });
        if (r.ok) {
          toast(r.message || '批量实名提交完成', 'ok');
          showBatchResult('boRealnameResult', 'boRealnameResultBody', r.data.results);
          document.getElementById('boRealnameTip').innerHTML = '<span style="color:#67c23a">' + (r.message || '完成') + '</span>';
        } else {
          toast(r.message || '提交失败', 'error');
          document.getElementById('boRealnameTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
        }
      } catch (e) {
        toast('请求失败: ' + e.message, 'error');
      } finally {
        this.disabled = false;
        this.textContent = '开始批量提交实名';
      }
    });
  }

  // 批量找回提交
  const btnBoFindidSubmit = document.getElementById('btnBoFindidSubmit');
  if (btnBoFindidSubmit) {
    btnBoFindidSubmit.addEventListener('click', async function() {
      const text = document.getElementById('boFindidList').value.trim();
      if (!text) { toast('请粘贴账号-姓名-身份证号', 'warn'); return; }
      const lines = splitBatchLines(text);
      const items = lines.map(parseBatchIdLine).filter(i => i && i.mobile && i.name && i.idcode);
      if (items.length === 0) { toast('没有有效的数据', 'warn'); return; }
      this.disabled = true;
      this.textContent = '提交中...';
      document.getElementById('boFindidTip').innerHTML = '<span style="color:#409eff">正在提交 ' + items.length + ' 个账号...</span>';
      try {
        const r = await post('/api/batch/find-identity/submit', { items: items });
        if (r.ok) {
          toast(r.message || '批量找回身份完成', 'ok');
          showBatchResult('boFindidResult', 'boFindidResultBody', r.data.results);
          document.getElementById('boFindidTip').innerHTML = '<span style="color:#67c23a">' + (r.message || '完成') + '</span>';
        } else {
          toast(r.message || '提交失败', 'error');
          document.getElementById('boFindidTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
        }
      } catch (e) {
        toast('请求失败: ' + e.message, 'error');
      } finally {
        this.disabled = false;
        this.textContent = '开始批量找回身份';
      }
    });
  }

  // 批量注销提交
  const btnBoLogoutSubmit = document.getElementById('btnBoLogoutSubmit');
  if (btnBoLogoutSubmit) {
    btnBoLogoutSubmit.addEventListener('click', async function() {
      const text = document.getElementById('boLogoutList').value.trim();
      if (!text) { toast('请粘贴手机号', 'warn'); return; }
      const lines = text.split('\n').filter(l => l.trim());
      const mobiles = lines.map(l => l.trim()).filter(m => /^1\d{10}$/.test(m));
      if (mobiles.length === 0) { toast('没有有效的手机号', 'warn'); return; }
      if (!confirm('确定要批量注销 ' + mobiles.length + ' 个账号吗？')) return;
      // 敏感操作：需要输入密码确认，防止 session 劫持后批量注销
      const confirmPwd = prompt('请输入当前账号密码以确认批量注销操作：');
      if (!confirmPwd) return;
      this.disabled = true;
      this.textContent = '注销中...';
      document.getElementById('boLogoutTip').innerHTML = '<span style="color:#409eff">正在注销 ' + mobiles.length + ' 个账号...</span>';
      try {
        const r = await post('/api/batch/logout', { mobiles: mobiles, confirm_password: confirmPwd });
        if (r.ok) {
          toast(r.message || '批量注销完成', 'ok');
          showBatchResult('boLogoutResult', 'boLogoutResultBody', r.data.results);
          document.getElementById('boLogoutTip').innerHTML = '<span style="color:#67c23a">' + (r.message || '完成') + '</span>';
          loadAccounts();
        } else {
          toast(r.message || '注销失败', 'error');
          document.getElementById('boLogoutTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
        }
      } catch (e) {
        toast('请求失败: ' + e.message, 'error');
      } finally {
        this.disabled = false;
        this.textContent = '开始批量注销';
      }
    });
  }

  // 批量收货提交
  const btnBoConfirmSubmit = document.getElementById('btnBoConfirmSubmit');
  if (btnBoConfirmSubmit) {
    btnBoConfirmSubmit.addEventListener('click', async function() {
      const text = document.getElementById('boConfirmList').value.trim();
      if (!text) { toast('请粘贴手机号', 'warn'); return; }
      const lines = text.split('\n').filter(l => l.trim());
      const mobiles = lines.map(l => l.trim()).filter(m => /^1\d{10}$/.test(m));
      if (mobiles.length === 0) { toast('没有有效的手机号', 'warn'); return; }
      if (!confirm('确定要批量收货 ' + mobiles.length + ' 个账号吗？\n将自动确认每个账号中所有未收货的订单。')) return;
      this.disabled = true;
      this.textContent = '收货中...';
      document.getElementById('boConfirmTip').innerHTML = '<span style="color:#409eff">正在批量收货 ' + mobiles.length + ' 个账号...</span>';
      try {
        const r = await post('/api/batch/confirm_receipt', { mobiles: mobiles });
        if (r.ok) {
          toast(r.message || '批量收货完成', 'ok');
          showBatchResult('boConfirmResult', 'boConfirmResultBody', r.data.results);
          document.getElementById('boConfirmTip').innerHTML = '<span style="color:#67c23a">' + (r.message || '完成') + '</span>';
        } else {
          toast(r.message || '批量收货失败', 'error');
          document.getElementById('boConfirmTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
        }
      } catch (e) {
        toast('请求失败: ' + e.message, 'error');
      } finally {
        this.disabled = false;
        this.textContent = '开始批量收货';
      }
    });
  }

  // 批量删除提交
  const btnBoDeleteSubmit = document.getElementById('btnBoDeleteSubmit');
  if (btnBoDeleteSubmit) {
    btnBoDeleteSubmit.addEventListener('click', async function() {
      const text = document.getElementById('boDeleteList').value.trim();
      if (!text) { toast('请粘贴手机号', 'warn'); return; }
      const lines = text.split('\n').filter(l => l.trim());
      const mobiles = lines.map(l => l.trim()).filter(m => /^1\d{10}$/.test(m));
      if (mobiles.length === 0) { toast('没有有效的手机号', 'warn'); return; }
      if (!confirm('⚠️ 确定要批量删除 ' + mobiles.length + ' 个账号吗？删除后不可恢复！')) return;
      this.disabled = true;
      this.textContent = '删除中...';
      document.getElementById('boDeleteTip').innerHTML = '<span style="color:#409eff">正在删除 ' + mobiles.length + ' 个账号...</span>';
      try {
        const r = await post('/api/batch/delete', { mobiles: mobiles });
        if (r.ok) {
          toast(r.message || '批量删除完成', 'ok');
          showBatchResult('boDeleteResult', 'boDeleteResultBody', r.data.results);
          document.getElementById('boDeleteTip').innerHTML = '<span style="color:#67c23a">' + (r.message || '完成') + '</span>';
          loadAccounts();
        } else {
          toast(r.message || '删除失败', 'error');
          document.getElementById('boDeleteTip').innerHTML = '<span style="color:#f56c6c">' + (r.message || '失败') + '</span>';
        }
      } catch (e) {
        toast('请求失败: ' + e.message, 'error');
      } finally {
        this.disabled = false;
        this.textContent = '开始批量删除';
      }
    });
  }
});

// 显示批量结果
function showBatchResult(containerId, bodyId, results) {
  const container = document.getElementById(containerId);
  const body = document.getElementById(bodyId);
  if (!container || !body) return;
  container.style.display = 'block';
  body.innerHTML = results.map(function(r) {
    const status = r.success ? '<span style="color:#67c23a">成功</span>' : '<span style="color:#f56c6c">失败</span>';
    return '<tr><td>' + r.mobile + '</td><td>' + status + '</td><td>' + (r.message || '') + '</td></tr>';
  }).join('');
}

// 初始化批量操作区域选择
async function initBatchOpsRegion() {
  if (typeof REGION === 'undefined' || !REGION || REGION.length === 0) {
    try { REGION = await (await fetch("region4.json")).json(); } catch (e) { REGION = []; }
  }
  if (!REGION || REGION.length === 0) return;
  const prov = document.getElementById('boProv');
  const city = document.getElementById('boCity');
  const dist = document.getElementById('boDistrict');
  const town = document.getElementById('boTown');
  if (!prov) return;
  // 填充省份
  prov.innerHTML = '<option value="">请选择省份</option>' +
    REGION.map((p, i) => `<option value="${i}">${p.n}</option>`).join('');
  city.innerHTML = '<option value="">请先选省</option>';
  dist.innerHTML = '<option value="">请先选市</option>';
  town.innerHTML = '<option value="">请先选区/县</option>';
  // 省份变化
  prov.onchange = function() {
    const p = REGION[+this.value];
    city.innerHTML = '<option value="">请选择城市</option>' +
      (p ? p.s.map((c, i) => `<option value="${i}">${c.n}</option>`).join('') : '');
    dist.innerHTML = '<option value="">请先选市</option>';
    town.innerHTML = '<option value="">请先选区/县</option>';
  };
  // 城市变化
  city.onchange = function() {
    const p = REGION[+prov.value];
    const c = p && p.s[+this.value];
    dist.innerHTML = '<option value="">请选择区/县</option>' +
      (c ? c.s.map((d, i) => `<option value="${i}">${d.n}</option>`).join('') : '');
    town.innerHTML = '<option value="">请先选区/县</option>';
  };
  // 区县变化
  dist.onchange = function() {
    const p = REGION[+prov.value];
    const c = p && p.s[+city.value];
    const d = c && c.s[+this.value];
    town.innerHTML = '<option value="">不选街道（可选）</option>' +
      (d ? d.s.map((t, i) => `<option value="${i}">${t.n}</option>`).join('') : '');
  };
}

// 随机生成门牌号
function randomAddr() {
  const el = document.getElementById('adAddress');
  const building = Math.floor(Math.random()*20)+1; // 1-20栋
  const unit = Math.floor(Math.random()*4)+1; // 1-4单元
  const floor = Math.floor(Math.random()*30)+1; // 1-30层
  const room = Math.floor(Math.random()*4)+1; // 每层1-4户
  const randomPart = `${building}栋${unit}单元${floor}${room}室`;
  const oldVal = el.value.trim();
  el.value = oldVal ? oldVal + randomPart : randomPart;
  toast('已自动生成随机门牌号', 'ok');
}
// 导出格式 ↔ 文件格式 联动（原JSON/完整格式 → 只能 TXT）
document.addEventListener("change", function (e) {
  if (!e.target || (e.target.name !== "exportFormat" && e.target.name !== "fileFormat")) return;
  const ef = document.querySelector('input[name="exportFormat"]:checked')?.value || "simple";
  const txtOnly = (ef === "json" || ef === "full");
  document.querySelectorAll('input[name="fileFormat"]').forEach(function (r) {
    if (txtOnly) {
      r.disabled = (r.value !== "txt");
      if (r.value === "txt") r.checked = true;
    } else {
      r.disabled = false;
    }
    const lab = r.closest(".export-format-item");
    if (lab) lab.style.opacity = r.disabled ? "0.45" : "";
  });
});

// ========== 恢复账号（回收站） ==========
async function loadRecycleList() {
  const box = document.getElementById("recycleList");
  if (!box) return;
  box.innerHTML = '<div style="color:var(--muted);padding:20px;text-align:center">加载中...</div>';
  const r = await get("/api/account_deleted/list");
  if (!r.ok) { box.innerHTML = '<div style="color:var(--red);padding:16px">' + esc(r.message || "加载失败") + '</div>'; return; }
  const list = (r.data && r.data.list) || [];
  if (!list.length) {
    box.innerHTML = '<div style="color:var(--muted);padding:24px;text-align:center">回收站是空的（删除的账号会出现在这里）</div>';
    return;
  }
  box.innerHTML = list.map((f, i) => {
    const dt = f.deletedAt ? new Date(f.deletedAt * 1000).toLocaleString() : "-";
    const cancelTag = f.tokenAlive === false
      ? '<span style="background:#fef2f2;color:#dc2626;border:1px solid #fecaca;border-radius:5px;padding:1px 6px;font-size:11px;margin-left:6px;">已注销/失效</span>'
      : '';
    const verify = f.verifyStatus === 1 ? '已实名' : '未实名';
    return `<label style="display:flex;align-items:center;gap:10px;padding:9px 10px;border-bottom:1px solid #eef0f4;">
      <input type="checkbox" class="recycle-cb" value="${esc(f.mobile)}" style="width:16px;height:16px;accent-color:#f59e0b;">
      <div style="flex:1">
        <div style="font-weight:600;font-size:14px;">${esc(f.mobile)}${cancelTag}
          <span style="font-weight:400;font-size:12px;color:var(--muted);margin-left:8px;">${esc(f.userName || "")} · ${verify}</span>
        </div>
        <div style="font-size:12px;color:var(--muted);margin-top:2px;">删除时间 ${dt}</div>
      </div>
    </label>`;
  }).join("");
}

function openRecycle() {
  openModal("recycleModal");
  loadRecycleList();
}

document.addEventListener("click", async (e) => {
  const el = e.target;
  if (!el) return;
  if (el.id === "btnRecycle") {
    openRecycle();
    return;
  }
  if (el.id === "btnRecycleRestore") {
    const mobs = Array.from(document.querySelectorAll(".recycle-cb:checked")).map(x => x.value);
    if (!mobs.length) return toast("请先勾选要恢复的账号", "err");
    const r = await post("/api/account_deleted/restore", {mobiles: mobs});
    toast(r.message || (r.ok ? "已恢复" : "恢复失败"), r.ok ? "ok" : "err");
    if (r.ok) {
      await loadRecycleList();
      loadAccounts();
    }
    return;
  }
  if (el.id === "btnRecyclePurgeAll") {
    if (!confirm("确定清空回收站吗？清空后这些账号将无法恢复（平台侧不受影响）")) return;
    const r = await post("/api/account_deleted/purge", {mobiles: []});
    toast(r.message || "已清空", r.ok ? "ok" : "err");
    if (r.ok) loadRecycleList();
  }
});

// 客服：打开官方页面（内嵌接口受限时的兜底）
document.addEventListener("click", function (e) {
  if (e.target && e.target.id === "btnCsOfficial") {
    window.open("https://h5.moutai519.com.cn/mt/im", "_blank", "noopener");
    toast("已打开官方客服页（用该号手机号登录即可聊天）", "ok");
  }
});
