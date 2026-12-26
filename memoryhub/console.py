"""仅供临时本机管理服务返回的自包含页面。所有用户内容仅作纯文本处理。"""

PAGE = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>记忆库 · 记忆中枢</title>
<style>
:root{--ink:#163b33;--green:#136849;--light:#e5efe7;--muted:#556b63;--line:#d4dfd7;--paper:#f7f8f4;--red:#993f30}
*{box-sizing:border-box}
body{position:relative;min-height:100dvh;margin:0;background:var(--paper);color:var(--ink);font:17px/1.55 "FangSong","仿宋","FangSong_GB2312","FangS-SC","仿宋-简","STFangsong","Songti SC","Noto Serif CJK SC","SimSun",serif}
button,input,textarea,select{font:inherit;color:inherit;min-width:0;border:1px solid var(--line);border-radius:0;padding:9px 13px;background:#fff}
button{display:inline-flex;justify-content:center;align-items:center;gap:7px;cursor:pointer;font-size:16px;font-weight:550;white-space:nowrap}
button:hover{background:#edf2ec;border-color:#a5b8ac}
button:disabled{opacity:.5;cursor:default}
button:focus-visible,input:focus,textarea:focus,select:focus,summary:focus-visible{outline:3px solid #77ab9580;outline-offset:1px}
svg{display:block;flex:none}
.i{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.primary{background:#e1efe7;color:#154936;border-color:#79a892}
.primary:hover{background:#cce5d6;border-color:#54836b}
.danger{color:var(--red);border-color:#e4b9af}
.danger:hover{background:#fbe8e1}
.fill{color:var(--red);background:#fff2e9}
.fill:hover{background:#f8ded3}
.plain{background:none;border-color:transparent}
main,header>div{width:min(1080px,calc(100% - 88px));margin:auto}
header{border-bottom:1px solid var(--line)}
header>div,.hero,.bar,.actions,.popuphead,.beside,footer{display:flex;align-items:center;justify-content:space-between;gap:12px}
header>div{min-height:74px}
.brand,.privacy,.line{display:flex;align-items:center;gap:10px}
.brand{font-size:19px;font-weight:650;letter-spacing:.02em}
.privacy,small,p,footer{font-size:15px;color:var(--muted);margin:0}
.privacy{gap:6px}
.privacy button{margin-left:9px;padding:7px}
.hero{margin:48px 0 34px;align-items:center}
h1,h2,h3{margin:0;line-height:1.35;overflow-wrap:anywhere}
h1{font-size:36px;font-weight:650;letter-spacing:.01em}
h2{font-size:23px}
h3{font-size:16px}
.hero p{font-size:16px;margin-top:5px}
.actions{gap:10px}
.actions button{padding:10px 16px}
nav{display:flex;gap:28px;border-bottom:1px solid var(--line);margin:0 0 22px}
nav button{color:var(--muted);background:none;padding:0 0 13px;border:0;border-bottom:3px solid transparent;border-radius:0;gap:8px;font-size:15px;line-height:1.4}
nav button:hover{color:var(--ink);background:transparent;border-color:#b4c8bb}
nav button[aria-pressed=true]{border-color:var(--green);color:var(--green);font-weight:650}
.count{font-size:14px;padding:2px 7px;border-radius:0;background:#e8ede8;min-width:22px;font-variant-numeric:tabular-nums}
[aria-pressed=true] .count{background:#d9ebde}
.bar{justify-content:flex-start;margin-bottom:12px}
.bar small{margin-left:auto;white-space:nowrap}
.search{position:relative;display:flex;width:min(395px,50%)}
.search .i{position:absolute;left:13px;top:13px;color:var(--muted)}
.search input{padding-left:40px;width:100%;font-size:16px}
.bar select{max-width:210px;font-size:16px;text-overflow:ellipsis}
.bar select,.bar input{height:44px}
.row,.head{display:grid;grid-template-columns:minmax(0,1fr) minmax(95px,15%) 112px 100px 18px;gap:20px;align-items:center;padding:12px 10px}
.head{font-size:15px;color:var(--muted);border-bottom:1px solid #b9cbbf}
.row{width:100%;text-align:left;white-space:normal;border:0;border-radius:0;border-bottom:1px solid var(--line);background:none;font-weight:400;padding-block:19px}
.row:hover{background:#edf3ed;border-bottom-color:#c1d3c6}
.row>span,.ellipsis{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;min-width:0}
.row b,.row small{display:block;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
.row b{font-size:16px;font-weight:600}
.row small{margin-top:4px;font-size:16px}
.row .state{display:flex;align-items:center}
.pill{border-radius:0;display:inline-flex;align-items:center;gap:6px;padding:3px 9px;font-size:14px;font-weight:550;background:#e7ece9;color:#51665f;white-space:nowrap}
.pill:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.pending{background:#f8eed7;color:#865a14}
.live{background:#e0f0e5;color:#185f41}
.warn{background:#f9e8df;color:#9e3c20}
.date,.source,.row .i{color:var(--muted);font-size:15px}
.row .i{width:16px}
.empty{display:flex;flex-direction:column;align-items:center;text-align:center;padding:42px 20px 52px;border-bottom:1px solid var(--line)}
.empty h2{font-size:21px;margin:20px 0 9px}
.empty p{font-size:16px;max-width:32em;text-wrap:balance}
.empty button{margin-top:20px}
footer{padding:20px 0 35px;flex-wrap:wrap}
#pages{display:flex;align-items:center;gap:12px;font-variant-numeric:tabular-nums}
#pages button{padding:6px 10px;font-size:15px}
[hidden]{display:none!important}
dialog{border:none;padding:0;max-width:calc(100% - 24px);width:550px;max-height:calc(100dvh - 32px);border-radius:0;background:#fbfcfa;color:var(--ink);box-shadow:0 18px 72px #092e222c;overscroll-behavior:contain}
dialog::backdrop{background:transparent}
body:has(dialog[open])::after{content:"";position:absolute;inset:0;background:#102a2466}
body:has(dialog[open]) #toast{display:none}
body:has(dialog[open]){overflow:hidden}
.popuphead{position:sticky;top:0;padding:20px 26px 16px;background:#fbfcfa;border-bottom:1px solid var(--line);z-index:1}
.popuphead button{padding:6px}
#contents{padding:22px 26px 26px;overflow-wrap:anywhere}
#contents p{line-height:1.65}
#contents h3{font-size:18px;margin:12px 0 4px}
#contents .copy{color:var(--ink);font-size:15px;white-space:pre-wrap}
#contents .notice,#alert,#problem{padding:11px 13px;background:var(--light);border-radius:0;color:#275a47;font-size:16px}
#contents .notice{margin-bottom:16px}
#alert,#problem,#contents .warning{color:#873823;background:#fbece6;overflow-wrap:anywhere;margin-bottom:18px}
#contents label{display:grid;gap:5px;margin:0 0 14px;font-size:16px;font-weight:550}
#contents input,#contents textarea,#contents select{width:100%;font-size:15px;font-weight:400}
textarea{resize:vertical;min-height:88px}
form{margin:0}
.fields input,.fields select{height:45px}
.fields label{position:relative}
.fields label:has(input.blank:not(:focus))::after{content:"长期有效";position:absolute;bottom:11px;left:14px;pointer-events:none;color:var(--muted);font-size:15px;font-weight:400}
input.blank:not(:focus)::-webkit-datetime-edit{visibility:hidden}
input.blank:not(:focus){color:transparent!important}
.fields{display:grid;grid-template-columns:1fr 1.5fr;gap:15px}
.controls{display:flex;align-items:center;flex-wrap:wrap;gap:9px;margin-top:18px;justify-content:flex-end}
.controls button:first-child.danger{margin-right:auto}
.boxline,details{margin-top:18px;padding-top:15px;border-top:1px solid var(--line)}
.boxline h3:first-child{margin-top:0!important}
summary{font-size:16px;cursor:pointer}
dl{display:grid;grid-template-columns:84px minmax(0,1fr);gap:8px 16px;font-size:16px;margin:16px 0 0}
dd{margin:0;white-space:pre-wrap}
dt{color:var(--muted)}
.boxline p+p,details p{margin-top:7px}
#problem{margin:15px 0 0}
#toast{position:fixed;left:50%;bottom:25px;transform:translateX(-50%);padding:12px 20px;border-radius:0;max-width:90%;color:var(--ink);background:#e1efe7;border:1px solid #79a892;box-shadow:0 5px 16px #143e2b21}
@media(max-width:900px){
 main,header>div{width:calc(100% - 52px)}
 nav{gap:0;justify-content:space-between}
 nav button{font-size:16px;gap:5px}
 .head,.row{grid-template-columns:minmax(0,1fr) 110px 95px 85px 16px;gap:12px;padding-inline:3px}
}
@media(max-width:700px){
 main,header>div{width:calc(100% - 36px)}
 header>div{min-height:62px}
 .brand{font-size:17px;gap:7px}
 .brand svg{width:27px}
 .privacy{font-size:14px}
 .privacy button{margin:0;padding:7px}
 .privacy button span{display:none}
 .hero{display:block;margin:25px 0 21px}
 h1{font-size:29px}
 .hero p{font-size:15px}
 .actions{justify-content:flex-start;margin-top:17px}
 .actions button{flex:1;padding:9px 10px}
 nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;margin-bottom:15px;padding-bottom:15px}
 nav button{padding:8px 3px;gap:6px;border:none;border-radius:0;font-size:15px}
 nav button[aria-pressed=true]{background:#dfede3}
 .count{padding:1px 4px;font-size:11px;min-width:16px}
 [aria-pressed=true] .count{background:#fff9}
 .bar{gap:8px;margin-bottom:3px}
 .bar small,.head{display:none}
 .search{flex:1;width:auto;min-width:0}
 .bar select{width:34%;padding-inline:7px}
 .bar select,.bar input{font-size:16px}
 .row{grid-template-columns:minmax(0,1fr) auto auto;gap:10px 13px;padding:16px 0}
 .row .subject{grid-column:1/-1}
 .row .state{grid-column:1;grid-row:2}
 .row .source{grid-column:2;grid-row:2;max-width:27vw}
 .row .date{grid-column:3;grid-row:2}
 .row b{font-size:15px}
 .row .i{display:none}
 .empty{padding:34px 0}
 .empty svg{width:116px;height:80px}
 .empty h2{font-size:19px;margin:12px 0 6px}
 .empty p{font-size:15px}
 .popuphead{padding:16px 17px 13px}
 h2{font-size:20px}
 #contents{padding:18px}
 .controls{gap:7px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
 .controls button:first-child.danger{margin-right:0}
 .controls button:only-child{grid-column:1/-1}
 .controls button{font-size:15px;padding:9px 11px}
 .fields{grid-template-columns:1fr;gap:0}
 footer{font-size:14px;gap:9px}
 #pages{gap:8px}
 #pages button{font-size:14px;padding:6px 8px}
}
</style></head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" aria-hidden="true">
<defs>
<symbol id="refresh" viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2 6m2-13v7h-7"/></symbol>
<symbol id="lock" viewBox="0 0 24 24"><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></symbol>
<symbol id="plus" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol>
<symbol id="searchIcon" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></symbol>
<symbol id="importIcon" viewBox="0 0 24 24"><path d="M5 13v6a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-6M12 3v12m-5-5 5 5 5-5"/></symbol>
<symbol id="closeIcon" viewBox="0 0 24 24"><path d="m6 6 12 12M6 18 18 6"/></symbol>
<symbol id="arrow" viewBox="0 0 24 24"><path d="m9 5 7 7-7 7"/></symbol>
</defs></svg>
<header><div>
<div class="brand"><svg width="32" height="32" aria-hidden="true" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><path fill="#e1efe7" stroke="#225747" stroke-width="2" d="M3 3H29V29H3Z"/><path d="M9 23V10L16 17L23 10V23" fill="none" stroke="#225747" stroke-width="2.4"/></svg>记忆中枢</div>
<div class="privacy"><svg class="i"><use href="#lock"/></svg>本机空间
<button type="button" class="plain" id="refreshBtn" aria-label="刷新"><svg class="i"><use href="#refresh"/></svg><span>刷新</span></button></div>
</div></header>
<main>
<div class="hero">
<div><h1>记忆库</h1><p id="summary">正在读取本机空间…</p></div>
<div class="actions">
<button id="importBtn" disabled><svg class="i"><use href="#importIcon"/></svg>从来源提取</button>
<button id="create" class="primary" disabled><svg class="i"><use href="#plus"/></svg>新建记忆</button>
</div></div>
<div id="alert" role="alert" hidden></div>
<nav aria-label="按状态筛选"></nav>
<div class="bar">
<label class="search"><svg class="i"><use href="#searchIcon"/></svg>
<input type="search" id="search" autocomplete="off" placeholder="搜索主题、内容或依据" aria-label="搜索记忆"></label>
<select id="source" aria-label="按来源筛选"><option value="">全部来源</option></select>
<small id="result" aria-live="polite"></small>
</div>
<div class="head" aria-hidden="true"><span>主题与内容</span><span>来源</span><span>状态</span><span>最近更新</span></div>
<div id="list"></div>
<footer><span>只有已生效的记忆可供检索</span><div id="pages"></div></footer>
</main>
<template id="emptyGraphic">
<svg viewBox="0 0 168 114" width="150" height="102" aria-hidden="true">
<ellipse cx="82" cy="98" rx="68" ry="8" fill="#e7ebe1"/>
<g stroke="#326759" stroke-linejoin="round" stroke-width="1.8">
<path d="M35 86 24 49l24-16h75l16 17-11 36z" fill="#92bb9e"/>
<rect x="48" y="15" width="69" height="68" rx="5" transform="rotate(-9 48 15)" fill="#eef3e2"/>
<rect x="55" y="17" width="65" height="69" rx="5" transform="rotate(6 55 17)" fill="#fffefb"/>
<path d="m66 33 35 4m-36 6 43 5m-44 5 22 3" stroke-linecap="round" stroke="#90ad9e" stroke-width="3"/>
<path d="M24 49h38l8 12h25l8-12h36l-8 43q-1 5-7 5H39q-6 0-7-5z" fill="#d4e8d5"/>
<path d="M68 76h28" stroke-linecap="round" stroke-width="5"/>
</g>
<path d="M135 6q0 14 12 15-12 1-12 15-1-14-13-15 12-1 13-15" fill="#b78840"/>
<path d="M15 26h9m-4-5v10m124 45h10m-5-5v10" stroke="#739c89" stroke-linecap="round" stroke-width="2"/>
</svg></template>
<dialog aria-labelledby="title">
<div class="popuphead"><h2 id="title"></h2><button class="plain" id="close" aria-label="关闭"><svg class="i"><use href="#closeIcon"/></svg></button></div>
<div id="contents"></div>
</dialog>
<div id="toast" role="status" hidden></div>
<script>
'use strict';
const $=id=>document.getElementById(id), modal=document.querySelector('dialog'), box=$('contents');
let token=location.hash.slice(1);
history.replaceState(null,'',location.pathname);
try{
  if(token) sessionStorage.setItem('hub',token);
  else token=sessionStorage.getItem('hub')||'';
}catch{}
let items=[], revision='', sources=[], tab=0, page=0, saving=false, timer, seq=0, previewSeq=0;
const size=12;
function el(tag,text,cl){
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cl) node.className=cl;
  return node;
}
function btn(text,click,cl){
  const b=el('button',text,cl);
  b.type='button';
  b.onclick=click;
  return b;
}
function controls(...children){
  const row=el('div',null,'controls');
  row.append(...children);
  return row;
}
function message(node,text){
  node.textContent=text;
  node.hidden=!text;
}
function toast(text){
  clearTimeout(timer);
  message($('toast'),text);
  timer=setTimeout(()=>message($('toast'),''),3000);
}
async function api(op,data={}){
  if(!token) throw Error('请使用启动命令返回的完整本机地址。');
  let response, result;
  try{
    response=await fetch('/api',{method:'POST',redirect:'error',credentials:'omit',cache:'no-store',
      headers:{'Content-Type':'application/json','X-Hub-Token':token},body:JSON.stringify({op,...data}),
      signal:AbortSignal.timeout(20000)});
    result=await response.json();
  }catch{throw Error('连接本机服务失败。请确认服务仍在运行，刷新后再核对结果。')}
  if(!response.ok||result.error) throw Error(result.error||'操作未完成，请刷新后重试。');
  return result;
}
const statusNames={pending:'待审核',accepted:'已采纳',rejected:'已拒绝',archived:'已归档',superseded:'已被替换'};
const active=x=>['pending','accepted'].includes(x.status);
const filters=[
 ['全部',()=>true],['待审核',x=>x.status==='pending'],['已生效',x=>x.published],
 ['有冲突',x=>x.conflict&&x.status==='pending'],['已失效',x=>active(x)&&(x.stale||x.expired)],
 ['历史',x=>!active(x)]
];
const sourceName=s=>s==='manual'?'手动添加':s.replace(/^inbox:/,'');
const date=(time,full=false)=>new Date(time*1000).toLocaleString('zh-CN',
  {year:'numeric',month:'2-digit',day:'2-digit',...(full?{hour:'2-digit',minute:'2-digit'}:{})});
function pill(x){
  const badge=(name,tone='')=>el('span',name,'pill '+tone);
  if(!active(x))return badge(statusNames[x.status]||'未知');
  if(x.stale)return badge('来源变化','warn');
  if(x.expired)return badge('已到期','warn');
  if(x.published)return badge('已生效','live');
  if(x.conflict)return badge('有冲突','warn');
  return badge(statusNames[x.status]||'未生效','pending');
}
function render(){
  const nav=document.querySelector('nav');
  nav.replaceChildren();
  filters.forEach(([label,test],i)=>{
    const b=btn(label,()=>{tab=i;page=0;render();nav.children[i].focus()});
    b.append(el('span',items.filter(test).length,'count'));
    b.setAttribute('aria-pressed',String(i===tab));
    nav.append(b);
  });
  $('summary').textContent=items.length?'共 '+items.length+' 条记忆 · '+items.filter(x=>x.published).length+' 条生效 · '+items.filter(x=>x.status==='pending').length+' 条待审核':'在本机整理、审核和更新项目记忆';
  const selected=$('source').value;
  $('source').replaceChildren(new Option('全部来源',''));
  for(const name of new Set(items.map(x=>x.source))) $('source').add(new Option(sourceName(name),name));
  if([...$('source').options].some(x=>x.value===selected)) $('source').value=selected;
  rows();
}
function rows(){
  const query=$('search').value.trim().toLowerCase(), source=$('source').value;
  const filtered=items.filter(x=>filters[tab][1](x)&&(!source||x.source===source)
    &&[x.topic,x.text,x.evidence].some(s=>s&&s.toLowerCase().includes(query)));
  const total=filtered.length;
  const pages=Math.ceil(total/size);
  page=Math.max(0,Math.min(page,pages-1));
  const list=$('list');
  list.replaceChildren();
  document.querySelector('.head').hidden=!total;
  $('result').textContent=total?'按最近更新排列 · '+total+' 条':'';
  for(const x of filtered.slice(page*size,(page+1)*size)){
    const button=btn('',()=>detail(x),'row');
    const subject=el('span',null,'subject');
    subject.append(el('b',x.topic),el('small',x.text));
    const st=el('span',null,'state');st.append(pill(x));
    const arrow=document.querySelector('#refreshBtn svg').cloneNode(true);
    arrow.querySelector('use').setAttribute('href','#arrow');
    const src=el('span',sourceName(x.source),'source');src.title=x.source;
    button.append(subject,src,st,el('span',date(x.updated),'date'),arrow);
    list.append(button);
  }
  if(!total){
    const empty=el('div',null,'empty');
    empty.append($('emptyGraphic').content.cloneNode(true));
    if(items.length){
      empty.append(el('h2','没有符合条件的记忆'),el('p','换个关键词或清除筛选条件。'),btn('查看全部',()=>reset(0)));
    }else{
      empty.append(el('h2','还没有记忆'),el('p','添加一条项目约定，或从收件箱提取记忆。'),btn('添加第一条记忆',()=>create(),'primary'));
    }
    list.append(empty);
  }
  $('pages').replaceChildren();
  if(pages>1){
    function move(n){page+=n;rows();document.querySelector('nav').scrollIntoView()}
    const prev=btn('上一页',()=>move(-1)), next=btn('下一页',()=>move(1));
    prev.disabled=page===0;next.disabled=page+1===pages;
    $('pages').append(prev,el('span',(page+1)+' / '+pages),next);
  }
}
function reset(i){tab=i;page=0;$('search').value='';$('source').value='';render()}
let automatic=false;
async function load(jump){
  const request=++seq;
  $('refreshBtn').disabled=true;document.querySelector('main').inert=true;
  try{
    const data=await api('list');
    if(request!==seq)return;
    automatic=data.automatic;
    items=data.items.sort((a,b)=>b.updated-a.updated||b.version-a.version);
    revision=data.revision;sources=data.sources.filter(s=>s.startsWith('inbox:'));
    message($('alert'),'');
    $('create').disabled=$('importBtn').disabled=false;
    if(jump!=null) reset(jump);else render();
    return true;
  }catch(error){
    if(request!==seq)return;
    message($('alert'),error.message);
    $('create').disabled=$('importBtn').disabled=true;
    items=[];revision='';sources=[];
    $('summary').textContent='未能读取当前空间';
    $('list').replaceChildren();$('pages').replaceChildren();$('result').textContent='';
    document.querySelector('nav').replaceChildren();document.querySelector('.head').hidden=true;
    $('source').replaceChildren(new Option('全部来源',''));
  }finally{if(request===seq){$('refreshBtn').disabled=false;document.querySelector('main').inert=false}}
}
function openPanel(title){
  previewSeq++;
  $('title').textContent=title;
  box.replaceChildren();
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;
  $('close').focus();
}
function warn(error){
  let problem=$('problem');
  if(!problem){
    problem=el('div');problem.id='problem';problem.setAttribute('role','alert');box.append(problem);
  }
  message(problem,error.message);
  problem.scrollIntoView({block:'nearest'});
}
async function save(op,data,success,jump){
  if(saving)return;
  saving=true; box.inert=true;$('close').disabled=true;
  try{
    const result=await api(op,{revision,...data});
    modal.close();
    if(result.accepted){jump=2;success='记忆已生效'}
    const ok=await load(jump);
    if(ok)toast(result.added===0?'内容已存在，未新增记忆':success);
    else toast('操作已提交，请重新连接后核对');
  }catch(error){warn(error)}
  finally{saving=false;box.inert=false;$('close').disabled=false}
}
function field(form,label,name,control,limit,required=true){
  const group=el('label',label);
  control.name=name;control.required=required;control.autocomplete='off';
  if(limit)control.maxLength=limit;
  group.append(control);form.append(group);
  return control;
}
const clean=s=>s.trim().replace(/[\r\n]+/g,' ');
function create(previous){
  const draft=previous?.status==='pending';
  openPanel(previous?.status==='history'?'另存为手动提案':previous?(draft?'编辑提案':'编辑记忆'):'新建记忆');
  const form=el('form');
  box.append(el('p',previous?.status==='history'?'将作为手动提案保存，不再跟踪原文件。':previous?(draft?'保存后原提案移入历史，修改后的内容仍需审核。':'修改后生成同主题提案，审核前不会替换原记忆。'):automatic?'新主题自动生效，同主题冲突转入待审核。':'采纳后，获授权的助手可以读取正文。','notice'),form);
  const topic=field(form,'主题','topic',el('input'),80);
  topic.placeholder='例如，项目交付规范';
  const body=field(form,'记忆内容','text',el('textarea'),640);
  body.placeholder='写下一条可以核实的规则或结论';
  const evidence=field(form,'验证依据（可选）','evidence',el('input'),320,false);
  const fields=el('div',null,'fields');form.append(fields);
  const priority=field(fields,'优先级','priority',el('select'));
  ['最低','较低','普通','较高','最高'].forEach((name,i)=>priority.add(new Option(name,i+1)));
  priority.value=String(previous?.priority||3);
  const expiry=field(fields,'到期日（可选）','expires',el('input'),null,false);expiry.type='date';
  if(previous){
    topic.value=previous.topic;topic.readOnly=previous.status!=='history'&&(!draft||!!previous.active_id);body.value=previous.text;
    evidence.value=previous.evidence||"";
    if(previous.expires>Date.now()/1000){
      const d=new Date(previous.expires*1000);
      expiry.value=[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
    }
  }
  expiry.oninput=()=>expiry.classList.toggle('blank',!expiry.value);
  expiry.oninput();
  const submit=el('button',draft?'保存提案':previous?'提交修改':automatic?'保存记忆':'提交审核','primary');submit.type='submit';
  form.append(controls(btn('取消',()=>modal.close()),submit));
  form.onsubmit=e=>{
    e.preventDefault();
    const expires=expiry.value?Math.floor(new Date(expiry.value+'T23:59:59').getTime()/1000):0;
    if(expiry.value&&!(expires>Date.now()/1000))return warn(Error('请选择尚未到期的日期。'));
    const entry={topic:clean(topic.value),text:clean(body.value),source:'manual',evidence:clean(evidence.value),priority:Number(priority.value),expires};
    if(!entry.topic||!entry.text)return warn(Error('请填写主题和记忆内容。'));
    if(previous&&previous.status!=='history'){
      const {source,...changes}=entry;
      return save('edit',{id:previous.id,changes},'修改已保存，等待审核',1);
    }
    save(previous?'submit':'save',{entries:[entry]},'已提交，等待审核',1);
  };
  (previous?body:topic).focus();
}
function detail(x){
  openPanel('记忆详情');
  const meta=el('div',null,'beside');
  meta.append(pill(x),el('small','版本 '+x.version+' · '+date(x.updated,true)));
  box.append(meta,el('h3',x.topic),el('p',x.text,'copy'));
  const attrs=el('dl');
  const pair=(k,v)=>attrs.append(el('dt',k),el('dd',v));
  pair('来源',sourceName(x.source));pair('验证依据',x.evidence||'未提供');
  pair('优先级',['最低','较低','普通','较高','最高'][x.priority-1]);
  pair('到期时间',x.expires?date(x.expires,true):'长期有效');
  if(x.reason)pair('审核说明',x.reason);
  box.append(attrs);
  const old=items.find(y=>y.id===x.active_id&&y.id!==x.id);
  if(x.status==='pending'&&x.active_id){
    const compare=el('div',null,'boxline');
    compare.append(el('h3','当前采纳版本'+(old?' · '+old.version:'')),el('p',old?old.text:'无法核对当前版本，请刷新。','copy'));
    box.append(compare);
  }
  if(x.status==='pending'&&x.conflict){
    const key=s=>s.normalize('NFKC').toLowerCase().replace(/\s+/g,' ').trim();
    const peers=items.filter(y=>y.status==='pending'&&y.id!==x.id&&key(x.topic)===key(y.topic));
    if(peers.length){
      const compare=el('details');
      compare.append(el('summary','同主题还有 '+peers.length+' 条待审核'));
      for(const y of peers)compare.append(el('p','版本 '+y.version+' · '+sourceName(y.source)),el('p',y.text,'copy'));
      box.append(compare);
    }
  }
  if(active(x)&&(x.stale||x.expired||x.status==='pending'&&!x.can_accept)){
    box.append(el('p',x.stale?'来源已变化或不可用，请核对原文后重新提取。':x.expired?'记忆已到期，不再参与检索。':'已有更新的采纳记录，请重新提交候选。','boxline'));
  }
  const details=el('details');
  details.append(el('summary','查看标识和审核记录'),el('p','记录编号 '+x.id));
  if(x.sha256)details.append(el('p','来源摘要 '+x.sha256));
  for(const h of x.history||[])details.append(el('p',date(h.at,true)+' · '+(statusNames[h.status]||h.status)+' '+(h.reason||'')));
  box.append(details);
  const actions=[btn('遗忘',()=>decide(x,'forget'),'danger')];
  if(active(x)&&!x.stale)actions.push(btn(x.status==='pending'?'编辑提案':'编辑记忆',()=>create(x)));

  if(!active(x))actions.push(btn('另存为手动提案',()=>create({...x,status:'history'})));
  if(x.status==='accepted')actions.push(btn('归档',()=>decide(x,'archive')));
  if(x.status==='pending'){
    actions.push(btn('拒绝',()=>decide(x,'reject')));
    if(x.can_accept&&(!x.active_id||old))actions.push(btn(x.active_id?'替换并采纳':'采纳',()=>decide(x,'accept',old),'primary'));
  }
  box.append(controls(...actions));
}
function decide(x,action,old){
  const forget=action==='forget';
  const [title,tip,done]={
    accept:old?['替换并采纳','确认后，新版本将参与检索。当前采纳版本会移入历史。','已替换原版本']:['采纳记忆','获准检索的客户端将可以读取此条记忆。','记忆已生效'],
    reject:['拒绝候选','候选将移至历史，不参与检索。','已拒绝候选'],
    archive:['归档记忆','归档后将停止检索，保留历史。','已归档'],
    forget:['遗忘整个主题','将从当前空间移除这一主题的所有版本和审核记录，阻止原样导入。此操作无法撤销。原始来源、旧备份和已发送内容不会一并清除。','已遗忘整个主题']
  }[action];
  openPanel(title);
  box.append(el('p',tip,forget?'notice warning':'notice'),el('h3',x.topic));
  if(old)box.append(el('p','被替换的版本 '+old.version),el('p',old.text,'copy'),el('p','新版本 '+x.version,'boxline'));
  box.append(el('p',x.text,'copy'));
  const form=el('form',null,'boxline');box.append(form);
  const reason=field(form,'操作理由','reason',el('input'),320);
  const confirm=forget?field(form,'请输入「确认遗忘」','confirmation',el('input'),8):null;
  const submit=el('button',title,forget?'danger fill':'primary');submit.type='submit';
  form.append(controls(btn('返回',()=>detail(x)),submit));
  form.onsubmit=e=>{
    e.preventDefault();
    if(!reason.value.trim())return warn(Error('请填写操作理由。'));
    if(forget&&confirm.value!=='确认遗忘')return warn(Error('请输入「确认遗忘」后再提交。'));
    save('act',{id:x.id,action,reason:clean(reason.value),replace:old?old.id:null},done,forget?0:null);
  };
  reason.focus();
}
function extract(){
  openPanel('从来源提取');
  box.append(el('p','仅提取当前空间 inbox 目录中主动放入的 Markdown 文件。预览后提交为候选，审核前不会生效。','notice'));
  if(!sources.length){
    box.append(el('h3','收件箱暂无来源'),el('p','在空间的 inbox 目录添加一份已脱敏的材料，例如 inbox/notes.md。每行一条，可使用以下格式。'),
      el('p','决策：主题 | 结论 | 验证依据','boxline copy'),el('p','Worker：主题 | 结论 | 验证依据','copy'),
      controls(btn('返回',()=>modal.close())));
    return;
  }
  const source=field(box,'收件箱来源','source',el('select'));
  for(const s of sources)source.add(new Option(sourceName(s),s));
  const preview=el('div');
  const start=btn('预览提取',async()=>{
    const id=++previewSeq, name=source.value;
    start.disabled=true;preview.replaceChildren();
    $('problem')?.remove();
    try{
      const res=await api('preview',{source:name});
      if(id!==previewSeq||!modal.open)return;
      if(res.revision!==revision||res.source!==name)throw Error('来源或记忆库已变化，请关闭窗口并刷新。');
      preview.append(el('h3','提取结果 · '+res.entries.length+' 条'));
      for(const x of res.entries){
        const row=el('div',null,'boxline');
        row.append(el('b',x.topic),el('p',x.text,'copy'));
        if(x.evidence)row.append(el('p','依据 · '+x.evidence));
        preview.append(row);
      }
      if(res.entries.length)preview.append(controls(btn('全部提交审核',()=>save('import',{source:name,proof:res.proof},'已提交提取结果',1),'primary')));
      else preview.append(el('p','请确认原文使用「决策：主题 | 结论 | 验证依据」格式。'));
    }catch(error){if(id===previewSeq)warn(error)}
    finally{start.disabled=false}
  },'primary');
  source.onchange=()=>{previewSeq++;preview.replaceChildren();start.disabled=false;$('problem')?.remove()};
  box.append(controls(btn('取消',()=>modal.close()),start),preview);
}
$('close').onclick=()=>modal.close();
modal.oncancel=e=>{if(saving)e.preventDefault()};
modal.onclose=()=>{if(!modal.open){previewSeq++;box.replaceChildren()}};
$('search').oninput=$('source').onchange=()=>{if(revision){page=0;rows()}};
$('importBtn').onclick=extract;
$('create').onclick=()=>create();
$('refreshBtn').onclick=async()=>{if(await load())toast('已刷新')};
load();
</script>
</body></html>'''
