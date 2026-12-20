"""Local web workbench for data-quality-copilot.

Start with ``python run.py serve`` from the repository root.  The browser
uploads CSV/TSV/TXT or XLSX/XLSM data (or pastes a table) to this local Python
process only; each run calls the existing CLI with ``--llm offline``, writes
its outputs into a private temporary folder, and returns a summary with links
to the complete self-contained HTML report and cleaned/quarantine CSV files.
The original uploaded file is never modified.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import threading
import tempfile
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from . import cli as dq_cli

ROOT = Path(__file__).resolve().parents[2]
ALLOWED_SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_BODY_BYTES = 28 * 1024 * 1024
MAX_PASTE_CHARS = 2_000_000
DEMO_FILE = ROOT / "data" / "shipments_raw.csv"
MAX_JOBS = 8

HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>数据体检台 · data-quality-copilot</title>
<style>
:root{
  --ink:#12251f; --muted:#62736b; --paper:#f4efe4; --card:#fffdf8; --line:#dfd8ca;
  --green:#1d4c42; --green2:#2b7162; --teal:#2f6a60; --orange:#c96836; --amber:#b47b22;
  --red:#a83d32; --soft:#eaf2ee; --shadow:0 22px 60px rgba(35,45,34,.12);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;color:var(--ink);background:
  radial-gradient(900px 420px at 100% -10%, #d8e7dc 0%, transparent 65%),
  radial-gradient(760px 400px at -5% 35%, #efe0c2 0%, transparent 60%), var(--paper);
  font:15px/1.65 "Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif;}
.wrap{max-width:1180px;margin:0 auto;padding:26px 20px 50px}
header.hero{background:linear-gradient(140deg,#102f2a 0%,#1d4c42 62%,#2c6455 100%);border-radius:24px;color:#f1f7f2;padding:32px 36px 28px;position:relative;overflow:hidden;box-shadow:var(--shadow)}
header.hero::after{content:"";position:absolute;right:-80px;top:-100px;width:380px;height:380px;border-radius:50%;border:1px solid rgba(255,255,255,.14);box-shadow:0 0 0 40px rgba(255,255,255,.035),0 0 0 88px rgba(255,255,255,.022)}
.kicker{font-size:12px;letter-spacing:.18em;text-transform:uppercase;color:#f1b77c;font-weight:700}
h1{margin:8px 0 8px;font-size:clamp(26px,4vw,40px);line-height:1.16;letter-spacing:-.01em}
.hero p{margin:0;max-width:730px;color:#c9dcd4;font-size:15px}
.badges{display:flex;gap:8px;flex-wrap:wrap;margin-top:19px}
.badge{font-size:12px;border:1px solid rgba(255,255,255,.2);background:rgba(255,255,255,.07);padding:4px 10px;border-radius:999px;color:#d9e9e2}
.hero .disclaimer{margin-top:17px;padding-top:13px;border-top:1px solid rgba(255,255,255,.14);font-size:12.5px;color:#a9c3b8;max-width:880px}
main{display:grid;grid-template-columns:minmax(340px,430px) 1fr;gap:22px;margin-top:22px;align-items:start}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:0 8px 26px rgba(35,45,34,.06)}
.input-card{padding:22px 21px 20px;position:sticky;top:18px}
h2{margin:0 0 4px;font-size:19px;line-height:1.3}
.hint{color:var(--muted);font-size:12.5px;margin:0 0 12px}
.tabs{display:flex;background:#efe9dc;border-radius:11px;padding:3px;gap:3px;margin:12px 0 12px}
.tab{flex:1;border:0;background:transparent;padding:8px 8px;border-radius:8px;font-size:13.5px;color:#53645b;cursor:pointer;font-weight:600}
.tab.active{background:#fffdf8;color:var(--green);box-shadow:0 1px 4px rgba(30,40,30,.12)}
.dropzone{border:1.5px dashed #b8c5b8;background:linear-gradient(180deg,#f8f6ee,#f1f6f0);border-radius:14px;padding:22px 16px;text-align:center;cursor:pointer;transition:all .15s ease;display:block}
.dropzone:hover,.dropzone.over{border-color:var(--green2);background:#edf5ef}
.dropzone .icon{width:42px;height:42px;border-radius:12px;display:inline-flex;align-items:center;justify-content:center;background:#e2efe9;color:var(--green);font-size:22px;font-weight:700;margin-bottom:5px}
.dropzone .main{font-weight:700;font-size:14.5px;color:#1c4038}
.dropzone .sub{color:var(--muted);font-size:12px;margin-top:2px}
.filename{margin-top:9px;font-size:12.5px;color:#1f5a4e;background:#eaf3ef;border:1px solid #cfe0d4;padding:6px 9px;border-radius:9px;display:none;word-break:break-all}
textarea{width:100%;min-height:158px;margin-top:9px;border:1px solid #cfc8b9;border-radius:12px;padding:10px 12px;resize:vertical;font:13px/1.55 Consolas,"Cascadia Mono",monospace;color:#263a32;background:#fffefb}
textarea:focus,select:focus,button:focus-visible{outline:2px solid #2b7162;outline-offset:2px}
.paste-panel{display:none}
.controls{margin-top:14px}
label.fieldlabel{display:block;font-size:11.5px;font-weight:700;letter-spacing:.07em;color:#53645b;margin-bottom:5px;text-transform:uppercase}
select{width:100%;appearance:none;border:1px solid #cfc8b9;background:#fffefb url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='8'%3E%3Cpath d='M1 1l5 5 5-5' fill='none' stroke='%23506058' stroke-width='1.6' stroke-linecap='round'/%3E%3C/svg%3E") no-repeat right 12px center;border-radius:10px;padding:10px 34px 10px 12px;font:14px/1.3 inherit;color:var(--ink);cursor:pointer}
.mode-note{font-size:12px;color:var(--muted);margin-top:6px;line-height:1.5}
.primary{width:100%;border:0;background:linear-gradient(135deg,#1d5a4d,#2b7162);color:#fff;font-weight:700;font-size:15.5px;padding:13px 16px;margin-top:14px;border-radius:11px;cursor:pointer;box-shadow:0 10px 22px rgba(29,90,77,.22);transition:all .15s ease}
.primary:hover{background:linear-gradient(135deg,#226457,#31816f)} .primary:active{transform:translateY(1px)}
.primary[disabled]{opacity:.6;cursor:wait}
.ghost{border:1px solid #d1c9b9;background:#fffdf8;color:#375448;padding:8px 13px;font-size:12.5px;border-radius:10px;cursor:pointer;font:inherit;transition:background .15s ease}
.ghost:hover{background:#f1f6f1}
.linkish{display:block;background:none;border:0;padding:0;margin:10px auto 0;color:#286457;font-size:12.5px;text-decoration:underline;cursor:pointer;font:inherit}
.msg{margin-top:12px;border-radius:11px;padding:10px 12px;font-size:13.5px;display:none}
.msg.err{display:block;background:#fdf0ec;border:1px solid #efc4b9;color:#883225}
.result-col{min-width:0}
.placeholder{padding:50px 30px;text-align:center;color:var(--muted)}
.placeholder .big{font-size:38px;line-height:1;margin-bottom:12px;color:#85a99d}
.placeholder .steps{display:flex;gap:0;justify-content:center;flex-wrap:wrap;margin-top:22px}
.placeholder .step{font-size:12.5px;color:#66786f;padding:0 14px;border-right:1px solid #ddd5c7}
.placeholder .step:last-child{border-right:0}
.placeholder .step b{display:block;color:#1d4c42;font-size:15px;margin-bottom:2px}
.summary-hero{padding:24px 26px 22px;background:linear-gradient(160deg,#fffdf8 0%,#eef5ef 100%)}
.summary-top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap}
.mode-tag{display:inline-block;font-size:11.5px;font-weight:700;letter-spacing:.05em;background:#e5efe8;color:#23594d;border:1px solid #c7dacb;border-radius:999px;padding:2px 10px;margin-bottom:7px}
.ds-name{font-size:21px;font-weight:700;line-height:1.3;word-break:break-all;max-width:100%}
.headline{color:#5c6d64;font-size:13px;margin-top:4px}
.score-big{text-align:right;flex-shrink:0}
.score-big .k{font-size:11.5px;color:var(--muted);letter-spacing:.07em;text-transform:uppercase;font-weight:700}
.score-big .v{font-size:38px;font-weight:800;line-height:1.05;color:#1d5a4d;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.score-big .v small{font-size:15px;font-weight:600;color:#568072}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:18px}
.m{background:#fffefb;border:1px solid #e1dccf;border-radius:12px;padding:11px 12px;min-width:0}
.m .k{font-size:11.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.m .v{font-size:19px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.m.warn .v{color:#a55b23} .m.bad .v{color:#a83d32}
.actions{display:flex;gap:9px;flex-wrap:wrap;margin-top:16px;padding:0 22px 22px}
.summary-hero .actions{padding:0;margin-top:18px}
.btn-link{display:inline-flex;align-items:center;gap:6px;text-decoration:none;border-radius:10px;padding:9px 14px;font-size:13px;font-weight:600;border:1px solid #cfd9ce;background:#fffefb;color:#2b5c4f}
.btn-link:hover{background:#f0f6f0}
.btn-link.primary-link{background:linear-gradient(135deg,#1d5a4d,#2b7162);color:#fff;border:0;box-shadow:0 7px 16px rgba(29,90,77,.2)}
.btn-link .arr{font-size:11px;opacity:.7}
.list-card{margin-top:16px;overflow:hidden}
.list-head{padding:16px 20px 8px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.list-head h2{font-size:17px}.list-head .small{font-size:12px;color:var(--muted)}
.issues{padding:2px 20px 16px}
.issue{border-top:1px solid #ebe5d9;padding:11px 0;display:flex;gap:10px;align-items:flex-start}
.sev{flex-shrink:0;font-size:10.5px;font-weight:700;letter-spacing:.04em;border-radius:999px;padding:2px 8px;margin-top:2px}
.sev.high{background:#fbe5df;color:#993a2f}.sev.medium{background:#fbf0da;color:#8e6112}.sev.low,.sev.info{background:#e8f0ea;color:#2f6354}
.issue .body{min-width:0}.issue .t{font-weight:600;font-size:13.5px;line-height:1.45}
.issue .d{color:#677970;font-size:12.5px;margin-top:2px;line-height:1.55;overflow-wrap:anywhere}
.note-foot{padding:11px 20px 16px;border-top:1px solid #ebe5d9;color:#75847c;font-size:12px}
.caveat{margin-top:14px;padding:11px 14px;border-radius:11px;background:#f7f1e4;border:1px solid #e7d9bc;color:#6b5530;font-size:12.5px}
footer{color:#7a887f;font-size:12px;text-align:center;margin-top:28px;line-height:1.7}
@media(max-width:860px){main{grid-template-columns:1fr}.input-card{position:static}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:440px){.wrap{padding:14px 12px 38px}header.hero{padding:25px 21px}.summary-hero{padding:20px 17px}.score-big{text-align:left}}
</style>
</head>
<body>
<div class="wrap">
<header class="hero">
  <div class="kicker">data-quality-copilot · local workbench</div>
  <h1>数据体检台</h1>
  <p>把一张表丢进来，先看清它哪里有问题：缺了多少、重了多少、哪些规则没通过。清洗后的数据和原因一并带走，原文件一个字节都不动。</p>
  <div class="badges"><span class="badge">CSV / TSV / TXT / XLSX / XLSM</span><span class="badge">粘贴表格也行</span><span class="badge">离线模板 · 不调用大模型</span><span class="badge">本地处理 · 原文件不改</span></div>
  <div class="disclaimer">⚠ “自动判断”只在列名恰好匹配内置的运单字段时启用运单规则包，否则会退回通用体检。通用体检看的是表结构、缺失、重复和格式，不对你的业务含义做判断。</div>
</header>
<main>
  <section class="card input-card" aria-label="数据输入">
    <h2>放入待体检的数据</h2>
    <p class="hint">Excel 默认只读第一张工作表；单个文件最大 15 MB。没有数据也可以先用内置运单样例看流程。</p>
    <div class="tabs" role="tablist">
      <button class="tab active" id="tab-file" type="button" role="tab">上传文件</button>
      <button class="tab" id="tab-paste" type="button" role="tab">粘贴表格</button>
    </div>
    <div id="panel-file">
      <label class="dropzone" id="dropzone" for="file-input">
        <div class="icon">↑</div>
        <div class="main">把文件拖到这里，或点击选择</div>
        <div class="sub">支持 CSV、TSV、TXT、XLSX、XLSM（不支持旧版 .xls）</div>
      </label>
      <input id="file-input" type="file" accept=".csv,.tsv,.txt,.xlsx,.xlsm" hidden>
      <div class="filename" id="filename"></div>
    </div>
    <div id="panel-paste" class="paste-panel">
      <textarea id="paste-input" placeholder="从 Excel / Google Sheets 复制一块区域，直接 Ctrl+V 粘贴到这里。&#10;&#10;第一行应该是列名，例如：&#10;order_id&#9;date&#9;amount&#10;A001&#9;2025-01-03&#9;128.50"></textarea>
      <div class="mode-note">粘贴的内容按 UTF-8 文本处理；制表符或逗号分隔都可以。</div>
    </div>
    <div class="controls">
      <label class="fieldlabel" for="mode-select">体检模式</label>
      <select id="mode-select">
        <option value="auto" selected>自动判断（推荐）</option>
        <option value="generic">通用体检（只看表本身）</option>
      </select>
      <div class="mode-note" id="mode-note">自动：列名像运单就按运单规则包清洗；否则做通用体检。</div>
      <button class="primary" id="btn-run" type="button">开始体检</button>
      <button class="linkish" id="btn-demo" type="button">没有数据？用内置运单样例试试（740 行）</button>
    </div>
    <div class="msg" id="msg" role="alert" aria-live="polite"></div>
  </section>
  <section class="result-col" aria-live="polite">
    <div class="card placeholder" id="placeholder">
      <div class="big">◌</div>
      把数据放进来，点「开始体检」<br>
      <div class="steps">
        <div class="step"><b>1 · 读表</b>识别编码、分隔符和列</div>
        <div class="step"><b>2 · 体检 / 清洗</b>缺失、重复、类型、规则</div>
        <div class="step"><b>3 · 带走结果</b>完整报告 + 清洗后 CSV</div>
      </div>
    </div>
    <div id="result" hidden>
      <div class="card summary-hero">
        <div class="summary-top">
          <div style="min-width:0">
            <span class="mode-tag" id="mode-tag">—</span>
            <div class="ds-name" id="ds-name">—</div>
            <div class="headline" id="headline"></div>
          </div>
          <div class="score-big" id="score-box">
            <div class="k" id="score-label">—</div>
            <div class="v"><span id="score-val">—</span><small id="score-unit"></small></div>
          </div>
        </div>
        <div class="metrics" id="metrics"></div>
        <div class="actions" id="actions"></div>
        <div class="caveat" id="caveat"></div>
      </div>
      <div class="card list-card" id="issues-card">
        <div class="list-head"><h2 id="issues-title">发现的问题</h2><span class="small" id="issues-count"></span></div>
        <div class="issues" id="issues"></div>
        <div class="note-foot" id="issues-foot"></div>
      </div>
    </div>
  </section>
</main>
<footer>data-quality-copilot · 本地运行 · 每个任务写入独立临时目录，原文件不改动 · 离线模式不调用任何 LLM<br>通用体检结果用于发现问题线索，不替代对业务口径的人工确认。</footer>
</div>
<script>
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let activeTab = 'file';
let chosenFile = null;
let LAST = null;

function setError(text) {
  const el = $('msg');
  if (!text) { el.classList.remove('err'); el.textContent = ''; return; }
  el.classList.add('err'); el.textContent = text;
}

function showTab(tab) {
  activeTab = tab;
  $('tab-file').classList.toggle('active', tab === 'file');
  $('tab-paste').classList.toggle('active', tab === 'paste');
  $('panel-file').style.display = tab === 'file' ? '' : 'none';
  $('panel-paste').style.display = tab === 'paste' ? 'block' : 'none';
}

function chooseFile(file) {
  setError('');
  if (!file) { chosenFile = null; return; }
  const ok = /\.(csv|tsv|txt|xlsx|xlsm)$/i.test(file.name);
  if (!ok) { chosenFile = null; $('filename').style.display = 'none'; $('file-input').value = ''; setError('只支持 .csv / .tsv / .txt / .xlsx / .xlsm；旧版 .xls 请先在 Excel 里另存为 .xlsx。'); return; }
  if (file.size === 0) { chosenFile = null; setError('这个文件是空的，请换一个文件。'); return; }
  if (file.size > 15 * 1024 * 1024) { chosenFile = null; $('filename').style.display = 'none'; $('file-input').value = ''; setError('文件超过 15 MB 上限。可以先用 Excel 截取一部分行再试，或改用命令行模式。'); return; }
  chosenFile = file;
  $('filename').style.display = 'block';
  $('filename').textContent = `已选择：${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.onload = () => {
      const s = String(reader.result || '');
      const i = s.indexOf(',');
      resolve(i >= 0 ? s.slice(i + 1) : s);
    };
    reader.readAsDataURL(file);
  });
}

async function runRequest(body, label) {
  const btn = $('btn-run');
  btn.disabled = true; btn.textContent = label || '处理中…'; $('btn-demo').disabled = true;
  setError('');
  try {
    const res = await fetch('/api/run', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    let data;
    try { data = await res.json(); } catch (e) { throw new Error(`服务返回异常（HTTP ${res.status}）`); }
    if (!res.ok) { setError(data.error || `处理失败（HTTP ${res.status}）`); return; }
    render(data);
  } catch (err) {
    setError('无法连接本地体检进程。请确认终端里的 python run.py serve 仍在运行，再看一眼错误信息。');
  } finally {
    btn.disabled = false; btn.textContent = '开始体检'; $('btn-demo').disabled = false;
  }
}

async function runFromInput() {
  if (activeTab === 'file') {
    if (!chosenFile) { setError('请先选择一个 CSV / TSV / TXT / XLSX / XLSM 文件。'); return; }
    let b64;
    try { b64 = await fileToBase64(chosenFile); } catch (e) { setError('读取文件失败，请重试。'); return; }
    await runRequest({kind:'file', filename:chosenFile.name, data_b64:b64, mode:$('mode-select').value}, '体检中…');
  } else {
    const text = $('paste-input').value;
    if (!text || !text.trim()) { setError('请先把表格粘贴到上面的输入框里。'); return; }
    await runRequest({kind:'paste', text, mode:$('mode-select').value}, '体检中…');
  }
}

function render(data) {
  LAST = data;
  $('placeholder').hidden = true;
  $('result').hidden = false;
  $('mode-tag').textContent = data.mode_label || data.mode;
  $('ds-name').textContent = data.dataset || '未命名数据';
  $('headline').textContent = data.headline || '';
  if (data.score) {
    $('score-box').style.display = '';
    $('score-label').textContent = data.score.label;
    $('score-val').textContent = data.score.value;
    $('score-unit').textContent = data.score.unit || '';
  } else { $('score-box').style.display = 'none'; }
  $('metrics').innerHTML = (data.metrics || []).map(m =>
    `<div class="m ${m.tone ? esc(m.tone) : ''}"><div class="k">${esc(m.label)}</div><div class="v">${esc(m.value)}</div></div>`).join('');
  $('actions').innerHTML = (data.files || []).map((f, i) => {
    const url = `/api/file/${encodeURIComponent(data.job_id)}/${encodeURIComponent(f.name)}`;
    if (f.kind === 'report') return `<a class="btn-link primary-link" href="${url}" target="_blank" rel="noopener">${esc(f.label)} <span class="arr">↗</span></a>`;
    return `<a class="btn-link" href="${url}" download="${esc(f.name)}">↓ ${esc(f.label)}</a>`;
  }).join('');
  $('caveat').textContent = data.caveat || '';

  const notes = data.notes || [];
  if (notes.length === 0) {
    $('issues-card').style.display = 'none';
  } else {
    $('issues-card').style.display = '';
    $('issues-title').textContent = data.notes_title || '发现的问题';
    $('issues-count').textContent = data.notes_total != null ? `共 ${data.notes_total} 条 · 下方显示前 ${notes.length} 条` : `共 ${notes.length} 条`;
    $('issues').innerHTML = notes.map(n => {
      const sev = (n.severity || 'info').toLowerCase();
      const sevLabel = ({high:'高', medium:'中', low:'低', info:'提示'})[sev] || esc(n.severity || '提示');
      return `<div class="issue"><span class="sev ${esc(sev)}">${sevLabel}</span><div class="body"><div class="t">${esc(n.title || '')}</div>${n.detail ? `<div class="d">${esc(n.detail)}</div>` : ''}</div></div>`;
    }).join('');
    $('issues-foot').textContent = data.notes_footer || '完整内容、逐列统计和清洗规则细节都在 HTML 报告里。';
  }
}

function bind() {
  $('tab-file').addEventListener('click', () => showTab('file'));
  $('tab-paste').addEventListener('click', () => showTab('paste'));
  $('file-input').addEventListener('change', (e) => chooseFile(e.target.files[0]));
  const dz = $('dropzone');
  ['dragenter','dragover'].forEach(ev => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('over'); }));
  ['dragleave','drop'].forEach(ev => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('over'); }));
  dz.addEventListener('drop', (e) => { const f = e.dataTransfer.files && e.dataTransfer.files[0]; if (f) { showTab('file'); chooseFile(f); } });
  $('mode-select').addEventListener('change', () => {
    $('mode-note').textContent = $('mode-select').value === 'generic'
      ? '通用：只看表本身——行、列、缺失、重复、类型/格式和卫生分；不套运单规则。'
      : '自动：列名像运单就按运单规则包清洗；否则做通用体检。';
  });
  $('btn-run').addEventListener('click', runFromInput);
  $('btn-demo').addEventListener('click', () => runRequest({kind:'demo', mode:$('mode-select').value}, '体检样例中…'));
}
document.addEventListener('DOMContentLoaded', bind);
</script>
</body>
</html>
"""


class WebError(ValueError):
    """A user-fixable request error."""


def _mode_label(mode: str) -> str:
    return {"shipment": "完整运单规则包（自动识别）", "partial": "部分运单规则包（自动识别）", "generic": "通用体检", "network": "网络数据校验"}.get(mode, mode)


def _read_json(files: dict, name: str) -> Optional[dict]:
    raw = files.get(name)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def _pct(x, digits: int = 1) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def _summary_from_files(files: dict) -> dict:
    """Build a compact JSON summary (only the preview data; full details in files)."""
    generic = _read_json(files, "generic_profile.json")
    if generic is not None:
        s = generic.get("summary", {}) or {}
        issues = generic.get("issues", []) or []
        metrics = [
            {"label": "数据行数", "value": f"{int(s.get('rows', 0)):,}"},
            {"label": "列数", "value": f"{int(s.get('columns', 0)):,}"},
            {"label": "缺失单元格", "value": f"{int(s.get('missing_cells', 0)):,}", "tone": "warn" if s.get("missing_cells", 0) else ""},
            {"label": "缺失率", "value": _pct(s.get("missing_pct"), 2), "tone": "warn" if s.get("missing_pct", 0) > 0 else ""},
            {"label": "重复行", "value": f"{int(s.get('duplicate_rows', 0)):,}"},
            {"label": "空行", "value": f"{int(s.get('empty_rows', 0)):,}"},
            {"label": "去重后行数", "value": f"{int(s.get('rows_after_dedupe', 0)):,}"},
            {"label": "问题总数", "value": f"{len(issues):,}", "tone": "warn" if issues else ""},
        ]
        try:
            score_val = f"{float(s.get('hygiene_score', 0)):.1f}"
        except (TypeError, ValueError):
            score_val = str(s.get("hygiene_score", "—"))
        notes = [
            {"severity": str(i.get("severity", "info")).lower(), "title": i.get("title") or "", "detail": i.get("detail") or ""}
            for i in issues[:12]
        ]
        return {
            "mode": "generic",
            "mode_label": _mode_label("generic"),
            "dataset": (generic.get("dataset") or {}).get("name") or "未命名数据",
            "score": {"label": "数据卫生分", "value": score_val, "unit": "/ 100"},
            "headline": f"发现 {len(issues)} 个问题；清洗后的数据可下载，原文件不变。",
            "metrics": metrics,
            "notes": notes,
            "notes_total": len(issues),
            "notes_title": "发现的问题",
            "notes_footer": "通用体检的完整逐列统计、格式检查和清洗日志都在 HTML 报告里；结果用于发现线索，不替代业务口径确认。",
            "caveat": "通用体检只看表结构与可机检的问题；它不会替你判断某列数值在业务上是否“合理”。",
        }

    shipment = _read_json(files, "quality_report.json")
    partial = _read_json(files, "partial_quality_report.json")
    q = shipment or partial
    if q is not None:
        actual_mode = "shipment" if shipment is not None else "partial"
        meta = q.get("meta", {}) or {}
        mode = meta.get("mode") or actual_mode
        raw = (q.get("quality") or {}).get("raw", {}) or {}
        clean = (q.get("quality") or {}).get("clean", {}) or {}
        cl = q.get("cleaning", {}) or {}
        b = q.get("business", {}) or {}
        rows_in = int(cl.get("rows_in", raw.get("rows", 0)) or 0)
        rows_out = int(clean.get("rows", cl.get("rows_out", 0)) or 0)
        quarantined = int(cl.get("quarantined", 0) or 0)
        metrics = [
            {"label": "原始质量分", "value": f"{float(raw.get('overall', 0) or 0):.1f}"},
            {"label": "清洗后质量分", "value": f"{float(clean.get('overall', 0) or 0):.1f}"},
            {"label": "输入行数", "value": f"{rows_in:,}"},
            {"label": "保留行数", "value": f"{rows_out:,}"},
            {"label": "隔离行", "value": f"{quarantined:,}", "tone": "warn" if quarantined else ""},
        ]
        if b.get("total_shipments") is not None:
            metrics.append({"label": "运单数（清洗后）", "value": f"{int(b.get('total_shipments', 0)):,}"})
        if b.get("on_time_rate") is not None:
            metrics.append({"label": "已交付准时率", "value": _pct(b.get("on_time_rate"), 2)})
        if b.get("delivered_shipments") is not None:
            metrics.append({"label": "已交付票数", "value": f"{int(b.get('delivered_shipments', 0)):,}"})
        notes = []
        narrative = q.get("narrative") or {}
        for f in (narrative.get("key_findings") or [])[:10]:
            if isinstance(f, dict):
                notes.append({"severity": str(f.get("severity", "info")).lower(), "title": f.get("title", ""), "detail": f.get("detail", "")})
        if not notes:
            # partial reports may not carry a narrative; surface high-signal cleaning counts instead.
            fixes = cl.get("field_fixes") or {}
            for k, v in list(fixes.items())[:8]:
                if v:
                    notes.append({"severity": "info", "title": f"字段修正：{k}", "detail": f"共修正 {v} 处。"})
            if not notes:
                notes.append({"severity": "info", "title": "清洗流程完成", "detail": "逐字段问题与规则细节见完整报告。"})
        notes_total = len(narrative.get("key_findings") or []) if narrative.get("key_findings") else len(notes)
        score = {"label": "清洗后质量分", "value": f"{float(clean.get('overall', 0) or 0):.1f}", "unit": "/ 100"}
        headline = narrative.get("executive_summary") or f"输入 {rows_in:,} 行，保留 {rows_out:,} 行，隔离 {quarantined:,} 行；已按离线规则模板生成摘要。"
        caveat = "自动判断依据列名与字段映射；这份结果来自内置规则包，不调用大模型。清洗后的 CSV 是建议版本，请先抽查再使用。"
        if actual_mode == "partial":
            caveat = "识别为部分运单字段：只对已存在的字段做可评估的检查，缺失的关键列会影响业务指标计算；不要把它当作完整运单报告。"
        return {
            "mode": mode,
            "mode_label": _mode_label(mode),
            "dataset": (q.get("dataset") or {}).get("name") or "未命名数据",
            "score": score,
            "headline": headline,
            "metrics": metrics,
            "notes": notes[:12],
            "notes_total": notes_total,
            "notes_title": "关键发现",
            "notes_footer": "完整口径、逐列统计和全部规则失败明细都在 HTML 报告里。",
            "caveat": caveat,
        }

    raise WebError("处理结束但没有找到可识别的体检结果文件。")


def _pick_files(files: dict) -> list[dict]:
    out = []
    if "report_zh.html" in files:
        out.append({"name": "report_zh.html", "label": "打开完整 HTML 报告", "kind": "report"})
    clean_order = ["cleaned_shipments.csv", "cleaned_partial_shipments.csv", "cleaned_generic.csv"]
    labels = {"cleaned_shipments.csv": "下载清洗后的 CSV", "cleaned_partial_shipments.csv": "下载清洗后的 CSV", "cleaned_generic.csv": "下载清洗后的 CSV"}
    for name in clean_order:
        if name in files:
            out.append({"name": name, "label": labels[name], "kind": "clean"})
            break
    if "quarantine_shipments.csv" in files:
        out.append({"name": "quarantine_shipments.csv", "label": "下载隔离明细", "kind": "quarantine"})
    elif "quarantine_partial_shipments.csv" in files:
        out.append({"name": "quarantine_partial_shipments.csv", "label": "下载隔离明细", "kind": "quarantine"})
    return out


class Store:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.run_lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.order: list[str] = []

    def put(self, job_id: str, files: dict, summary: dict) -> None:
        with self.lock:
            self.jobs[job_id] = {"files": files, "summary": summary}
            self.order.append(job_id)
            while len(self.order) > MAX_JOBS:
                old = self.order.pop(0)
                self.jobs.pop(old, None)

    def get(self, job_id: str) -> Optional[dict]:
        with self.lock:
            return self.jobs.get(job_id)


def _safe_filename(name: str, kind: str) -> str:
    base = Path(str(name or "")).name
    base = re.sub(r"[^\w.\-()\u4e00-\u9fff ]+", "_", base).strip(" .")
    suffix = Path(base).suffix.lower()
    if kind == "paste":
        return "pasted_table.tsv" if "\t" in (name or "") else "pasted_table.csv"
    if not base:
        base = "uploaded.csv"
    if suffix not in ALLOWED_SUFFIXES:
        raise WebError("只支持 .csv / .tsv / .txt / .xlsx / .xlsm；旧版 .xls 请先另存为 .xlsx。")
    return base


def process_request(body: dict) -> dict:
    """Run one job and return the JSON response.  Raises WebError on bad input."""
    if not isinstance(body, dict):
        raise WebError("请求格式不正确。")
    kind = body.get("kind")
    mode = str(body.get("mode") or "auto").lower()
    if mode not in ("auto", "generic"):
        raise WebError("体检模式只支持 auto 或 generic。")
    if kind not in ("file", "paste", "demo"):
        raise WebError("未知的请求类型。")

    tmp = tempfile.TemporaryDirectory(prefix="dq_web_")
    try:
        tmpdir = Path(tmp.name)
        input_dir = tmpdir / "input"
        out_dir = tmpdir / "out"
        input_dir.mkdir()
        out_dir.mkdir()
        if kind == "demo":
            src = DEMO_FILE
            if not src.exists():
                raise WebError("内置样例文件不在 expected 位置，检查仓库是否完整。")
            input_name = src.name
            input_path = input_dir / input_name
            input_path.write_bytes(src.read_bytes())
        elif kind == "file":
            filename = str(body.get("filename") or "uploaded.csv")
            input_name = _safe_filename(filename, "file")
            try:
                raw = base64.b64decode(str(body.get("data_b64") or ""), validate=True)
            except Exception:
                raise WebError("文件内容解码失败，请重新选择文件。")
            if not raw:
                raise WebError("文件是空的，请换一个文件。")
            if len(raw) > MAX_UPLOAD_BYTES:
                raise WebError("文件超过 15 MB 上限，请先截取一部分数据再试。")
            input_path = input_dir / input_name
            input_path.write_bytes(raw)
        else:  # paste
            text = str(body.get("text") or "")
            if not text.strip():
                raise WebError("请先把表格粘贴到输入框里。")
            if len(text) > MAX_PASTE_CHARS:
                raise WebError("粘贴内容超过 2,000,000 字符，请改用文件上传。")
            has_tab = "\t" in text
            input_name = _safe_filename("pasted_table.tsv" if has_tab else "pasted_table.csv", "paste")
            input_path = input_dir / input_name
            input_path.write_text(text, encoding="utf-8", newline="")

        argv = ["-i", str(input_path), "-o", str(out_dir), "--mode", mode, "--llm", "offline"]
        stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            try:
                rc = dq_cli.main(argv)
            except SystemExit as exc:
                rc = int(exc.code) if isinstance(exc.code, int) else 2
            except Exception as exc:  # defensive: report a readable error instead of dropping the connection
                raise WebError(f"体检程序内部出错：{exc}")
        if rc != 0:
            err = (stderr_buf.getvalue() or stdout_buf.getvalue() or "").strip()
            for line in reversed(err.splitlines()):
                if line.startswith("ERROR:"):
                    err = line[len("ERROR:"):].strip()
                    break
            if rc == 2:
                raise WebError(err or "输入无法解析。请确认文件是有效的 CSV/Excel，并检查编码。")
            raise WebError(err or f"处理没有成功（退出码 {rc}）。")
        files = {p.name: p.read_bytes() for p in sorted(out_dir.iterdir()) if p.is_file()}
        summary = _summary_from_files(files)
        job_id = uuid.uuid4().hex
        downloadable = {f["name"]: files[f["name"]] for f in _pick_files(files)}
        summary["job_id"] = job_id
        summary["files"] = _pick_files(files)
        return {"job_id": job_id, "summary": summary, "files": downloadable}
    finally:
        tmp.cleanup()


_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


def make_server(port: int = 8770, host: str = "127.0.0.1", port_scan: int = 20) -> ThreadingHTTPServer:
    store = Store()
    page: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        server_version = "dq-webui/1.0"

        def log_message(self, fmt, *args):
            pass

        def _send(self, status: int, data: bytes, content_type: str, extra: Optional[dict] = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, obj: dict) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            from urllib.parse import unquote
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                if not page:
                    page.append(HTML.encode("utf-8"))
                self._send(200, page[0], "text/html; charset=utf-8")
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path.startswith("/api/file/"):
                rest = path[len("/api/file/"):]
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self._json(404, {"error": "文件不存在。"})
                    return
                job = store.get(unquote(parts[0]))
                name = unquote(parts[1])
                if not job or name not in job["files"]:
                    self._json(404, {"error": "文件不存在或结果已过期，请重新运行。"})
                    return
                data = job["files"][name]
                suffix = Path(name).suffix.lower()
                ctype = _CONTENT_TYPES.get(suffix, "application/octet-stream")
                disp = "inline" if suffix == ".html" else "attachment"
                # RFC 5987-safe ASCII fallback + UTF-8 filename
                ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", name) or "download"
                extra = {"Content-Disposition": f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''" + __import__("urllib.parse").parse.quote(name)}
                self._send(200, data, ctype, extra)
                return
            self._json(404, {"error": "未找到该路径。"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path != "/api/run":
                self._json(404, {"error": "未找到该路径。"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY_BYTES:
                self._json(413 if length > MAX_BODY_BYTES else 400, {"error": "请求为空或文件过大（上限 15 MB）。"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"error": "请求格式不正确。"})
                return
            if not store.run_lock.acquire(blocking=False):
                self._json(429, {"error": "上一个大文件还在处理中，请稍等它完成后再试。"})
                return
            try:
                try:
                    result = process_request(body)
                except WebError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                except Exception as exc:  # pragma: no cover - defensive boundary
                    self._json(500, {"error": f"处理失败：{exc}"})
                    return
                store.put(result["job_id"], result["files"], result["summary"])
                self._json(200, result["summary"])
            finally:
                store.run_lock.release()

    last_exc: Optional[OSError] = None
    ports = [port] if port == 0 else range(port, port + max(1, port_scan))
    for p in ports:
        try:
            httpd = ThreadingHTTPServer((host, p), Handler)
            httpd.daemon_threads = True
            return httpd
        except OSError as exc:
            last_exc = exc
            continue
    raise OSError(f"无法绑定 {host}:{port} 起的 {max(1, port_scan)} 个端口：{last_exc}")


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="数据体检台（本地网页）")
    parser.add_argument("--port", type=int, default=8770, help="首选端口，默认 8770；被占用会自动往后尝试")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机 127.0.0.1")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)
    try:
        httpd = make_server(port=args.port, host=args.host)
    except OSError as exc:
        print(f"启动失败：{exc}")
        return 1
    host, port = httpd.server_address[0], httpd.server_address[1]
    url = f"http://{host}:{port}"
    print("数据体检台已启动")
    print(f"打开： {url}")
    print("按 Ctrl+C 结束。这个窗口需要保持打开，网页才能工作。")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
