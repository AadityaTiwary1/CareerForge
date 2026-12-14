'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = name => `<i data-lucide="${name}" aria-hidden="true"></i>`;
const icons = () => lucide.createIcons({attrs:{'stroke-width':1.8}});
const btn = (act,label,symbol='',cls='',id='',title='') => `<button type="button" class="${cls}" data-act="${act}" data-id="${id}" ${title ? `title="${esc(title)}" aria-label="${esc(title)}"` : ''}>${symbol?icon(symbol):''}${label}</button>`;
const ib = (act,symbol,title,id='') => btn(act,'',symbol,'icon',id,title);
const navs = {dashboard:['Dashboard','layout-dashboard'],jobs:['Job workspaces','briefcase-business'],tracker:['Application tracker','columns-3'],masters:['Master resumes','files'],facts:['Knowledge base','book-open'],settings:['Settings','settings-2']};
const date = (v,opts={month:'short',day:'numeric',year:'numeric'}) => new Date(v.length===10?v+'T12:00:00':v).toLocaleDateString('en-US',opts);
const today = () => {const d=new Date(); return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,10)};
function relative(t) {
  const min=Math.floor((Date.now()-Date.parse(t))/60000);
  return min<1?'Just now':min<60?min+'m ago':min<1440?Math.floor(min/60)+'h ago':min<10080?Math.floor(min/1440)+'d ago':date(t,{month:'short',day:'numeric'});
}
const modal=$('#modal'), main=$('#main');
let state,prefs,jobs,masters,facts,page='',record=null,tab='resume',cm,dirty=false,timer,saveTask,previewId=0;
let filters={query:'',status:'',view:localStorage.getItem('tracker')||'board'};
let toastTimer, pending=0;
const authEvents = typeof BroadcastChannel==='function'?new BroadcastChannel('cf-auth'):null;
if(authEvents)authEvents.onmessage=()=>location.reload();
function signIn(register=false,notice=''){
  clearTimeout(timer);close();previewId++;routeId++;
  record=state=cm=prefs=jobs=facts=masters=null;
  dirty=false;page='auth';
  document.body.className='signed-out';
  document.documentElement.dataset.theme='light';
  $('#side').replaceChildren();$('#top').replaceChildren();
  document.title=(register?'Create account':'Sign in')+' · CareerForge AI';
  main.className='auth';
  main.innerHTML=`<section class="authbox">
    <div class="brand"><img src="/static/mark.svg" alt="">CareerForge<span>AI</span></div>
    <div class="authart"></div>
    <h1>${register?'Create your account':'Welcome back'}</h1>
    <p>${register?'Keep your resumes and applications in a private workspace.':'Sign in to your CareerForge workspace.'}</p>
    <form id="authForm">
      <label>Email address<input type="email" name="email" autocomplete="email" placeholder="you@example.com" required maxlength="254"></label>
      <label>Password<input type="password" name="password" autocomplete="${register?'new-password':'current-password'}" ${register?'minlength="8" placeholder="At least 8 characters"':''} required maxlength="512"></label>
      <p role="status" id="authStatus">${esc(notice)}</p>
      <button class="primary">${register?'Create account':'Sign in'}</button>
    </form>
    <div class="authswitch">${register?'Already have an account?':'New to CareerForge?'} <button type="button" class="plain" id="authSwitch">${register?'Sign in':'Create account'}</button></div>
  </section>`;
  $('#authSwitch').onclick=()=>signIn(!register);
  $('#authForm').onsubmit=async e=>{
    e.preventDefault();
    const form=e.target,submit=form.querySelector('button'),message=$('#authStatus');
    submit.disabled=true;$('#authSwitch').disabled=true;
    message.className='';message.textContent=register?'Creating account…':'Signing in…';
    try{
      const result=await api(register?'auth/signup':'auth/login','POST',Object.fromEntries(new FormData(form)));
      if(register){signIn(false,result.message);return}
      authEvents?.postMessage('changed');
      location.reload();
    }catch(err){
      message.className='errorbox';message.textContent=err.message;
      submit.disabled=false;$('#authSwitch').disabled=false;
    }
  };
}
function notify(msg,err=false){
  const el=$('#toast'); el.className=err?'error':''; el.textContent=msg; el.hidden=false;
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.hidden=true,err?7000:3200);
}
function report(e){
  const msg=e.message||String(e);
  if(modal.open && $('#modal .errorbox')) $('#modal .errorbox').textContent=msg;
  else notify(msg,true);
}
async function api(path,method='GET',body){
  let response;
  const form=body instanceof FormData;
  try{
    response=await fetch('/api/'+path,{method,headers:{'X-CareerForge':'1',...(!form&&body?{'Content-Type':'application/json'}:{})},
      body:form?body:JSON.stringify(body),keepalive:method==='PATCH'&&JSON.stringify(body||{}).length<30000});
  }catch{throw Error('Could not reach CareerForge. Check the server and retry.')}
  const result=await response.json().catch(()=>({}));
  if(response.status===401&&!path.startsWith('auth/')){
    signIn(false,state?'Your session ended. Sign in again.':'');
    throw Error('Sign in to continue.');
  }
  if(!response.ok)throw Error(Array.isArray(result.detail)?result.detail.map(d=>d.msg).join(' '):result.detail||'Request failed. Check the server and try again.');
  return result;
}
async function task(message,fn){
  const busy=$('#busy');
  if(message){
    pending++; busy.hidden=false; busy.lastElementChild.textContent=message;
    if(modal.open)modal.append(busy);
  }
  try{return await fn()}catch(e){report(e)}
  finally{if(message && --pending===0){busy.hidden=true;document.body.append(busy)}}
}
function popup(title,body,submit='',handler=null,wide=false){
  if(modal.open) modal.close();
  modal.className=wide?'wide':'';
  modal.innerHTML=`<form><div class="head"><h2>${esc(title)}</h2>${ib('close','x','Close')}</div><div class="formbody">${body}<div class="errorbox" role="alert"></div></div>${submit?`<div class="foot">${btn('close','Cancel')}<button class="primary">${esc(submit)}</button></div>`:''}</form>`;
  modal.querySelector('form').onsubmit=e=>{
    e.preventDefault();
    if(!pending && handler)task(e.target.elements.namedItem('action')?'Preparing suggestion…':'Saving…',()=>handler(Object.fromEntries(new FormData(e.target))));
  };
  icons();modal.showModal();
}
function close(){modal.close()}
function field(label,name,value='',attrs='',area=0){
  return `<label>${label}${area?`<textarea name="${name}" rows="${area}" ${attrs}>${esc(value)}</textarea>`:`<input name="${name}" value="${esc(value)}" ${attrs}>`}</label>`;
}
const options=(items,current)=>items.map(v=>`<option ${v===current?'selected':''}>${esc(v)}</option>`).join('');
const itemPath=r=>'items/'+r.id, patch=(r,body)=>api(itemPath(r)+'?rev='+r.rev,'PATCH',body);
async function refresh(){
  state=await api('state');prefs=state.settings.data;
  [jobs,masters,facts]=['job','master','fact'].map(k=>state.items.filter(r=>r.kind===k));
  document.documentElement.dataset.theme=prefs.theme;
}
function find(id){return state.items.find(r=>r.id===id)}
function logo(company){
  const name=company.toLowerCase();
  const marks={
    linear:'<svg viewBox="0 0 32 32"><defs><clipPath id="circle"><circle cx="16" cy="16" r="15"/></clipPath></defs><g clip-path="url(#circle)" fill="#6266ed"><path d="M0 0H32V32ZM0 3 29 32H23L0 9ZM0 12 20 32H14L0 18ZM0 21 11 32H0Z"/></g></svg>',
    stripe:'<b class="stripe">s</b>',
    notion:'<b class="notion">N</b>',
    figma:'<svg viewBox="0 0 30 32"><path fill="#f24e1e" d="M15 1H10a5 5 0 0 0 0 10h5Z"/><path fill="#ff7262" d="M15 1h5a5 5 0 0 1 0 10h-5Z"/><path fill="#a259ff" d="M15 11H10a5 5 0 0 0 0 10h5Z"/><circle cx="20" cy="16" r="5" fill="#1abcfe"/><path fill="#0acf83" d="M15 21H10a5 5 0 1 0 5 5Z"/></svg>',
    google:'<svg viewBox="0 0 24 24"><path fill="#4285F4" d="M23.5 12.3q0-1.2-.2-2.3H12v4.5h6.5a5.5 5.5 0 0 1-2.4 3.6l3.9 3c2.3-2.1 3.5-5.2 3.5-8.8"/><path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3a7.2 7.2 0 0 1-10.9-3.8l-4 3.1A12 12 0 0 0 12 24"/><path fill="#FBBC05" d="M5.2 14.3a7.2 7.2 0 0 1 0-4.6l-4-3.1a12 12 0 0 0 0 10.8Z"/><path fill="#EA4335" d="M12 4.7c1.8 0 3.4.6 4.6 1.8l3.5-3.4A12 12 0 0 0 1.2 6.6l4 3.1a7.2 7.2 0 0 1 6.8-5"/></svg>',
    spotify:'<b class="spotify">≋</b>'
  };
  return `<span class="logo">${Object.hasOwn(marks,name)?marks[name]:esc(company[0]?.toUpperCase())}</span>`;
}
function identity(r){
  const d=r.data;
  return `<div class="identity">${logo(d.company)}<div><strong>${esc(d.role)}</strong><small>${esc(d.company)}</small></div></div>`;
}
function status(d,id=''){
  return `<button type="button" data-act="stage" data-id="${id}" class="status s${state.stages.indexOf(d.status)}"><i></i>${esc(d.status)}</button>`;
}
function frame(){
  const active=page==='edit'?(record.kind==='job'?'jobs':'masters'):page;
  const nav=k=>`<a href="#${k}" class="nav ${k===active?'active':''}">${icon(navs[k][1])}${navs[k][0]}</a>`;
  const pins=jobs.filter(r=>r.data.pinned);
  $('#side').innerHTML=`<a href="#dashboard" class="brand"><img src="/static/mark.svg" alt="">CareerForge<span>AI</span></a>
    <div class="navarea">
      ${btn('search','Search<kbd>Ctrl K</kbd>','search','search')}
      <nav>${['dashboard','jobs','tracker','masters','facts'].map(nav).join('')}</nav>
      ${pins.length?`<div class="pins"><div class="sectionlabel">Pinned workspaces</div>${pins.map(r=>`<a class="nav pin" href="#edit/${r.id}" title="${esc(r.data.role)}">${logo(r.data.company)}<span>${esc(r.data.company)}</span></a>`).join('')}</div>`:''}
    </div>
    <div class="bottom">${nav('settings')}${btn('help','Help & shortcuts','circle-help','nav')}${btn('logout','Sign out','log-out','nav')}</div>
    <a href="#settings" class="profile"><span class="avatar">${esc(prefs.name.split(' ').map(s=>s[0]).join('').slice(0,2).toUpperCase()||'CF')}</span><div><strong>${esc(prefs.name||'Personal workspace')}</strong><small>${prefs.samples?'Sample data':state.cloud?'Supabase':'Local storage'}</small></div>${icon('chevrons-up-down')}</a>`;
  $('#top').innerHTML=`${ib('menu','panel-left','Toggle sidebar')}<span class="divider"></span><a href="#${active}">${navs[active][0]}</a>${prefs.samples&&page==='dashboard'?'<a class="sample-label" href="#settings">Sample data</a>':''}
    ${record?`${icon('chevron-right')}<strong>${esc(record.data.company||record.data.name)}</strong>`:''}<span class="spacer"></span>
    <span class="today">${icon('calendar-days')}${date(today(),{weekday:'long',month:'short',day:'numeric',year:'numeric'})}</span>
    ${ib('theme',prefs.theme==='dark'?'sun':'moon','Switch theme')}<span class="alerts ${upcoming().length?'dot':''}">${ib('alerts','bell','Deadlines')}</span>`;
  document.title=(record?record.data.role||record.data.name:navs[active][0])+' · CareerForge AI';
}
const upcoming=()=>jobs.filter(r=>r.data.deadline&&!['Rejected','Offer'].includes(r.data.status)).sort((a,b)=>a.data.deadline.localeCompare(b.data.deadline));
const newButton=()=>btn('new','New workspace','plus','primary');
const uploadButton=()=>btn('upload','Upload resume','upload');
const empty=(line,action='')=>`<div class="empty">${line}${action}</div>`;
const view=(path)=>`<a class="view" href="#${path}">View all ${icon('arrow-up-right')}</a>`;
function score(v){
  return v==null?'<span class="muted">—</span>':`<span class="score ${v<80?'amber':''}"><span><i style="width:${v}%"></i></span>${v}%</span>`;
}
function table(rows,tracker=false){
  if(!rows.length)return empty('No matching workspaces',newButton());
  return `<div class="table ${tracker?'tracking':''}"><div class="tr th"><span>Job role</span><span>Status</span><span>ATS match</span><span>${tracker?'Deadline':'Updated'}</span><span></span></div>
    ${rows.map(r=>`<div class="tr" data-act="open" data-id="${r.id}">
      <a href="#edit/${r.id}">${identity(r)}</a><div>${status(r.data,r.id)}</div><div>${score(r.data.score)}</div>
      <span class="muted">${tracker?r.data.deadline?date(r.data.deadline):'—':relative(r.updated)}</span>
      ${ib('more','ellipsis','Workspace options',r.id)}</div>`).join('')}</div>`;
}
function deadlines(list){
  return list.map(r=>{
    const d=r.data,when=d.deadline;
    return `<a href="#edit/${r.id}/details" class="line"><div class="calendar ${when<today()?'late':''}"><b>${date(when,{day:'numeric'})}</b><span>${date(when,{month:'short'})}</span></div>
      <div><strong>${esc(d.company)}</strong><small>${esc(d.role)}</small></div>${icon('chevron-right')}</a>`;
  }).join('')||empty('No upcoming deadlines');
}
function masterList(list,compact=false){
  return list.map(r=>`<div class="line" data-act="open" data-id="${r.id}"><span class="fileicon">${icon('file-text')}</span>
    <div><a href="#edit/${r.id}"><strong>${esc(r.data.name)}</strong></a><small>Edited ${relative(r.updated)}</small></div>
    ${prefs.default===r.id?'<span class="tag">Default</span>':''}
    ${compact?'':ib('masterMore','ellipsis','Resume options',r.id)}</div>`).join('')||empty('Upload a master resume to get started.',uploadButton());
}


function stats(){
  const groups=[['Total applications','briefcase-business','blue',jobs],['Interviews','messages-square','purple',jobs.filter(r=>r.data.status==='Interview')],['Offers','trophy','green',jobs.filter(r=>r.data.status==='Offer')],['Avg. ATS match','scan-line','orange',jobs.filter(r=>r.data.score!=null)]];
  return `<div class="stats">${groups.map(([title,symbol,cls,arr],i)=>{
    const v=i===3?arr.length?Math.round(arr.reduce((a,r)=>a+r.data.score,0)/arr.length)+'%':'—':arr.length;
    const series=Array.from({length:14},(_,j)=>arr.filter(r=>Date.now()-Date.parse(r.created)<(14-j)*86400000).length);
    const example=[[2,4,3,7,6,8,5,9,9,13,11,15,14,18],[2,3,7,6,3,5,4,6,12,10,9,14,12,16],[2,2,3,3,7,6,6,5,8,9,8,8,13,15],[3,5,4,9,7,5,9,8,13,10,12,16,14,18]];
    const points=prefs.samples?example[i]:i===3?arr.slice(0,14).reverse().map(r=>r.data.score):series.map((a,k)=>a-(series[k+1]||0)).reverse();
    const path=points.map((a,k)=>`${k?'L':'M'}${96*k/Math.max(1,points.length-1)} ${31-a/Math.max(...points,1)*27}`).join(' ');
    return `<a class="metric ${cls}" href="#tracker" data-filter="${i===1?'Interview':i===2?'Offer':''}">
      <div><span>${icon(symbol)}</span>${title}</div><b>${v}</b>
      ${points.length>1?`<svg viewBox="0 0 98 38" aria-hidden="true" class="spark"><defs><linearGradient id="grad${i}" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".22"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs><path d="${path} L96 38 H0Z" fill="url(#grad${i})"/><path d="${path}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`:''}</a>`;
  }).join('')}</div>`;
}
function dashboard(){
  const h=new Date().getHours(),name=prefs.name.trim().split(' ')[0];
  const intro=prefs.name?`Good ${h<12?'morning':h<17?'afternoon':'evening'}, ${esc(name)}`:'Welcome to CareerForge';
  main.innerHTML=`<div class="hero"><div><h1>${intro}</h1>
    <p>${jobs.length?"Here's what's happening with your job search.":"Start by uploading your master resume."}</p>
    <div class="actions">${newButton()}${uploadButton()}</div></div></div>
    ${stats()}
    <div class="overview"><section class="panel recent"><div class="head"><h2>Recent workspaces</h2>${view('jobs')}</div>${table(jobs.slice(0,7))}</section>
    <div class="rail"><section class="panel"><div class="head"><h2>Upcoming deadlines</h2>${ib('alerts','calendar-days','All deadlines')}</div>${deadlines(upcoming().slice(0,3))}</section>
    <section class="panel"><div class="head"><h2>Master resumes</h2>${view('masters')}</div>${masterList(masters.slice(0,3),true)}</section></div></div>`;
}
const heading=(title,description,action='')=>`<div class="heading"><div><h1>${title}</h1><p>${description}</p></div>${action}</div>`;
function listing(){
  const tracker=page==='tracker';
  main.innerHTML=heading(navs[page][0],tracker?'Track each application from draft to offer.':'Each job has its own resume, letter, analysis and notes.',newButton())+`
    <div class="tools"><label class="lookup">${icon('search')}<input type="search" id="query" placeholder="Search roles, companies or notes" value="${esc(filters.query)}"></label>
    <select id="filter" aria-label="Filter by status"><option value="">All statuses</option>${options(state.stages,filters.status)}</select>
    ${tracker?`<span class="spacer"></span><div class="segmented">${ib('board','columns-3','Kanban view')+ib('table','list','Table view')}</div>`:''}</div>
    <div id="results"></div>`;
  $('#query').oninput=e=>{filters.query=e.target.value;results()};
  $('#filter').onchange=e=>{filters.status=e.target.value;results()};
  results();
}
const searchRows=(rows,q)=>rows.filter(r=>Object.values(r.data).join(' ').toLowerCase().includes(q.trim().toLowerCase()));
function results(){
  const rows=searchRows(jobs,filters.query).filter(r=>!filters.status||r.data.status===filters.status);
  let out=`<div class="panel">${table(rows,page==='tracker')}</div>`;
  if(page==='tracker'&&filters.view==='board'){
    out=`<div class="board">${state.stages.filter(s=>!filters.status||s===filters.status).map(s=>{
      const col=rows.filter(r=>s===r.data.status);
      return `<section data-stage="${s}"><div class="head"><span class="status s${state.stages.indexOf(s)}"><i></i>${s}</span>${col.length}</div>${col.map(r=>`<article draggable="true" data-id="${r.id}" class="panel">
        <a href="#edit/${r.id}">${identity(r)}</a><div class="between">${score(r.data.score)}${ib('stage','arrow-right-left','Change status',r.id)}${ib('more','ellipsis','Workspace options',r.id)}</div>
        ${r.data.deadline?`<small>Due ${date(r.data.deadline)}</small>`:''}<small>${esc(r.data.notes.slice(0,95))}</small></article>`).join('')}</section>`;
    }).join('')}</div>`;
  }
  $('#results').innerHTML=out;icons();
  $$('.segmented button').forEach(b=>b.classList.toggle('on',b.dataset.act===filters.view));
  $$('article[draggable]').forEach(el=>el.ondragstart=e=>e.dataTransfer.setData('text/plain',el.dataset.id));
  $$('[data-stage]').forEach(el=>{
    el.ondragover=e=>{e.preventDefault();el.classList.add('over')};
    el.ondragleave=()=>el.classList.remove('over');
    el.ondrop=e=>{e.preventDefault();el.classList.remove('over');const r=find(e.dataTransfer.getData('text/plain'));if(r)task('Updating…',()=>editRow(r,{status:el.dataset.stage}))};
  });
}
function library(){
  if(page==='masters'){
    main.innerHTML=heading('Master resumes','Choose the factual starting point for each new application.',uploadButton())+
      `<div class="panel library">${masterList(masters)}</div>`;
  }else if(page==='facts'){
    main.innerHTML=heading('Knowledge base','Save verified details the AI can use when relevant.',btn('fact','Add entry','plus','primary'))+
      `<div class="grid">${facts.map(r=>`<section class="panel pad"><div class="head"><span class="tag">${esc(r.data.category)}</span>${ib('fact','pencil','Edit',r.id)}${ib('delete','trash-2','Delete',r.id)}</div><h2>${esc(r.data.name)}</h2><p class="pre">${esc(r.data.text)}</p></section>`).join('')}</div>`+(facts.length?'':empty('Add a verified project, skill, achievement, certification or publication.',btn('fact','Add entry','plus')));
  }else{
    main.innerHTML=heading('Settings','Personalize your dashboard and manage your data.')+`<div class="settings">
      <section class="panel pad"><h2>Profile</h2><p>${esc(state.email)}</p>${btn('logout','Sign out','log-out')}<form id="profile">${field('Display name','name',prefs.name,'maxlength="80" placeholder="Your name"')}<button class="primary">Save name</button></form>
      <div class="between">Appearance ${btn('theme',prefs.theme==='light'?'Light mode':'Dark mode',prefs.theme==='light'?'sun':'moon')}</div>
      ${prefs.samples?`<p>Sample data is visible. Uploading your first resume will hide the examples.</p>${btn('clean','Hide sample data','eye-off')}`:''}</section>
      <section class="panel pad"><h2>Connections</h2>
      <div class="between">Storage <strong>${state.cloud?'Supabase · private':'Local only'}</strong></div>
      <div class="between">Groq <strong>${state.ai?esc(state.model):'Key required'}</strong></div>
      <div class="between">LaTeX <strong>${state.compiler?'Installed':'Compiler required'}</strong></div>
      <p>Manage connections in the server’s .env file and restart after changes. When configured, Groq receives the job description for role detection and relevant career data for writing requests.</p>
      <p>Back up all documents, versions, original files, settings and application data, including hidden examples.</p>
      <a class="button" href="/api/backup" download>${icon('download')}Export ZIP backup</a></section></div>`;
    $('#profile').onsubmit=e=>{e.preventDefault();task('Saving…',()=>editRow(state.settings,{name:e.target.elements.name.value.trim()}))};
  }
}
function search(){
  popup('Search',`<input type="search" autofocus id="global" aria-label="Search library" placeholder="Search jobs, resumes and knowledge"><div id="matches"></div>`);
  $('#global').oninput=e=>{
    const rows=searchRows(state.items,e.target.value).slice(0,25);
    $('#matches').innerHTML=rows.map(r=>`<button type="button" class="choice" data-act="${r.kind==='fact'?'fact':'open'}" data-id="${r.id}">${r.kind==='job'?identity(r):icon('file-text')+esc(r.data.name)}</button>`).join('')||empty('No results');
    icons();
  };
  $('#global').dispatchEvent(new Event('input'));
}
function upload(){
  popup('Upload master resumes',`<label class="drop">${icon('file-up')}<b>Choose files or drop them here</b>PDF, DOCX or TEX · 10 MB each<input type="file" accept=".pdf,.docx,.tex" multiple required name="file"></label>
    <p>Review the extracted LaTeX before using a new master. Scanned PDFs need OCR first.</p>${prefs.samples?'<small>Uploading hides the sample library.</small>':''}<div id="progress"></div>`,'Upload',async()=>{
    const files=[...$('.drop input').files];let last;
    const errors=[];
    for(const file of files){
      $('#progress').textContent='Importing '+file.name;
      const f=new FormData(); f.append('file',file);
      try{last=await api('upload','POST',f)}catch(e){errors.push(file.name+' — '+e.message)}
    }
    await refresh();frame();
    if(errors.length){
      $('#progress').textContent=(files.length-errors.length)+' imported. Select failed files to retry.';
      $('.drop input').value=''; throw Error(errors.join('\n'));
    }
    close();go(files.length===1?'edit/'+last.id:'masters');
  });
  const drop=$('.drop');
  drop.ondragover=e=>e.preventDefault();drop.ondrop=e=>{e.preventDefault();$('.drop input').files=e.dataTransfer.files};
}
function newJob(){
  if(!masters.length){popup('Start with a master resume','<p>Upload a resume before creating a job workspace.</p>'+uploadButton());return}
  popup('New workspace',`<label>Master resume<select name="master">${masters.map(r=>`<option value="${r.id}" ${prefs.default===r.id?'selected':''}>${esc(r.data.name)}${r.id===prefs.default?' · Default':''}</option>`).join('')}</select></label>
    ${field('Job description','jd','','required autofocus maxlength="32000" minlength="5" placeholder="Paste the full job description here…"',7)}<small id="detect">Paste a job description to detect the company and role.</small>
    <div class="pair">${field('Company','company','','required maxlength="100"')+field('Job role','role','','required maxlength="120"')}</div>
    ${field('Deadline (optional)','deadline','','type="date"')}<div id="workspaceName" class="muted"></div>`,'Create workspace',async data=>{
      const row=await api('jobs','POST',{...data,deadline:data.deadline||null,day:today()});
      close();go('edit/'+row.id);
    });
  const form=$('#modal form'),f=form.elements;
  const display=()=>{$('#workspaceName').textContent=[f.company.value,f.role.value,today()].join(' — ')};
  f.role.oninput=f.company.oninput=display;
  let tid;
  f.jd.oninput=()=>{
    clearTimeout(tid);const jd=f.jd.value;
    if(jd.trim().length<5)return;
    tid=setTimeout(async()=>{
      if(!form.isConnected||!modal.open)return;
      $('#detect').textContent='Reading job details…';
      try{
        const r=await api('identify','POST',{jd});
        if(jd!==f.jd.value||!form.isConnected)return;
        if(!f.company.value)f.company.value=r.company;
        if(!f.role.value)f.role.value=r.role;
        $('#detect').textContent='Check the company and role before creating your workspace.';display();
      }catch(e){if(form.isConnected)$('#detect').textContent=e.message+' Fill in the details below.'}
    },600);
  };
}


function editor(){
  const r=record,d=r.data,isJob=r.kind==='job',letter=tab==='letter',build=d.builds?.[tab];
  main.innerHTML=`<div class="dochead">
    ${isJob?identity(r):`<h2>${esc(d.name)}</h2>`}
    <span class="muted">${isJob?esc(d.day)+' · '+esc(d.masterName):'Master resume'}</span><span class="spacer"></span>
    ${isJob?status(d,r.id):''}${ib(isJob?'more':'masterMore','ellipsis','Options',r.id)}</div>
    ${isJob?`<nav class="tabs">${[['resume','Resume'],['letter','Cover letter'],['ats','ATS analysis'],['details','Job details']].map(([key,t])=>`<a class="${tab===key?'selected':''}" href="#edit/${r.id}/${key}">${t}</a>`).join('')}</nav>`:''}
    <div id="pane"></div>`;
  if(tab==='ats')return analysis();
  if(tab==='details')return details();
  $('#pane').innerHTML=`<div class="tools doctools">
    ${isJob?btn(letter?'letter':'optimize',letter?'Generate letter':'Optimize resume','sparkles','primary'):''}
    ${isJob?btn('assistant','Assistant','bot'):''}
    ${isJob&&!letter?btn('projects','Review projects','list-checks'):''}
    ${ib('history','history','Version history')}<span class="spacer"></span>
    <span id="saveState">Saved</span>${ib('save','save','Save document')+btn('compile','Compile','play',isJob?'':'primary')}
    ${ib('download','download','Download files')}
    </div>
    <div class="mobiletabs segmented">${btn('code','Editor','code-xml','on')+btn('preview','Preview','file-text')}</div>
    <div class="split">
      <section class="codepane"><div class="subbar">${icon('file-code-2')}${tab}.tex<span class="spacer"></span>${btn('fix','Fix LaTeX','wand-sparkles','plain')}</div><textarea id="tex" aria-label="LaTeX source"></textarea></section>
      <section class="previewpane"><div class="subbar">${icon('file-text')}PDF preview<span class="spacer"></span>${btn('logs','Logs','terminal','plain')}</div><div id="pdf"></div></section>
    </div>`;
  $('#tex').value=d[tab];
  cm=CodeMirror.fromTextArea($('#tex'),{mode:'stex',lineNumbers:true,lineWrapping:true,indentUnit:2,tabSize:2,
    extraKeys:{'Ctrl-S':()=>task('Saving…',flush),'Cmd-S':()=>task('Saving…',flush),'Ctrl-Enter':()=>run('compile')}});
  cm.on('change',()=>{
    dirty=true;setSaved('Unsaved');clearTimeout(timer);
    timer=setTimeout(()=>task('',flush),1100);
    $('#pdf').innerHTML=empty('Compile to preview your changes.');previewId++;
  });
  if(!d[tab]&&letter){
    $('#pdf').innerHTML=empty('Generate a letter or write LaTeX in the editor.',btn('letter','Generate letter','sparkles'));
  }else if(build?.ok&&!build.stale)renderPdf();
  else if(build&&!build.ok&&!build.stale)buildFailure();
  else $('#pdf').innerHTML=empty('Compile to preview this document.',btn('compile','Compile PDF','play'));
}
function setSaved(text){if($('#saveState'))$('#saveState').textContent=text}
async function flush(){
  clearTimeout(timer);
  if(saveTask)await saveTask;
  if(!dirty||!cm)return;
  const source=cm.getValue(),current=cm;
  setSaved('Saving…');
  saveTask=patch(record,{[tab]:source}).then(row=>{
    record=row;dirty=current.getValue()!==source;setSaved(dirty?'Unsaved':'Saved');
  }).catch(e=>{setSaved('Save failed');throw e}).finally(()=>{saveTask=null});
  await saveTask;
  if(dirty)await flush();
}
const fileUrl=name=>'/api/'+itemPath(record)+'/file/'+name;
function downloads(){
  const build=record.data.builds?.[tab];
  const link=(name,title)=>`<a class="choice" download href="${fileUrl(name)}">${icon('download')}${title}</a>`;
  popup('Download',`${record.data[tab]?link(tab+'.tex','LaTeX source (.tex)'):''}
    ${build?.ok&&!build.stale?link(tab+'.pdf','Compiled PDF'):btn('compile','Compile PDF','play','choice')}
    ${record.data.original?link('original','Original upload'):''}`);
}
function buildFailure(){
  $('#pdf').innerHTML=empty('Compilation failed',btn('logs','Read logs','terminal')+btn('fix','Fix LaTeX','wand-sparkles'));
}
function mobileTab(which){
  $('.split').classList.toggle('showpreview',which==='preview');
  $$('.mobiletabs button').forEach(b=>b.classList.toggle('on',b.dataset.act===which));
  if(which==='code')cm.refresh();
}
async function renderPdf(){
  const id=++previewId,holder=$('#pdf'),url=fileUrl(tab+'.pdf');
  holder.innerHTML=empty('Loading PDF…');
  try{
    const pdfjs=await import('/static/vendor/pdf.mjs');
    pdfjs.GlobalWorkerOptions.workerSrc='/static/vendor/pdf.worker.mjs';
    const response=await fetch(url);
    if(!response.ok)throw Error('PDF unavailable');
    const pdf=await pdfjs.getDocument({data:new Uint8Array(await response.arrayBuffer()),isEvalSupported:false,useSystemFonts:true}).promise;
    if(id===previewId)holder.replaceChildren();
    for(let i=1;i<=pdf.numPages&&id===previewId;i++){
      const p=await pdf.getPage(i),canvas=document.createElement('canvas');
      const viewport=p.getViewport({scale:1.65});
      canvas.width=viewport.width;canvas.height=viewport.height;canvas.setAttribute('aria-label','Page '+i);
      holder.append(canvas);await p.render({canvasContext:canvas.getContext('2d'),viewport}).promise;p.cleanup();
    }
    await pdf.destroy();
  }catch(e){
    if(id===previewId)holder.innerHTML=empty('Preview unavailable. Try recompiling or downloading the PDF.',btn('download','Download','download'));
    icons();
  }
}
async function compile(){
  close();await flush();
  const r=record,which=tab;
  cm.setOption('readOnly',true);
  try{
    const row=await api(itemPath(r)+'/'+which+'/compile?rev='+r.rev,'POST');
    if(record?.id!==r.id||tab!==which)return;
    record=row;mobileTab('preview');
    if(row.data.builds[which].ok){await renderPdf();notify('PDF compiled')}
    else {buildFailure();logs()}
  }finally{cm?.setOption('readOnly',false)}
}
function logs(){
  popup('Compilation logs',`<pre>${esc(record.data.builds?.[tab]?.log||'Compile this document to see logs.')}</pre>${btn('fix','Fix LaTeX','wand-sparkles')}`,'',null,true);
}
async function versions(){
  const items=await api(itemPath(record)+'/'+tab+'/history');
  popup('Version history',items.map((v,i)=>`<details><summary>Version ${v.rev} · ${new Date(v.saved).toLocaleString()}</summary><pre>${esc(v.source)}</pre>${btn('restore','Restore version','history','',i)}</details>`).join('')||empty('Previous versions appear here after edits.'));
  $$('[data-act="restore"]').forEach(b=>b.onclick=()=>{cm.setValue(items[b.dataset.id].source);close();task('Restoring…',flush)});
}
function analysis(){
  const a=record.data.analysis;
  const tags=list=>list.map(t=>`<span class="tag">${esc(t)}</span>`).join('')||'<span class="muted">None</span>';
  const bullets=items=>items.map(t=>`<li>${esc(t)}</li>`).join('')||'<li>No evidence identified.</li>';
  $('#pane').innerHTML=`<div class="reading">
    <div class="between"><h2>Estimated compatibility</h2><div class="actions">${btn('analyze',state.ai?'Review with AI':'Recalculate','scan-line')}${state.ai&&a.after.missing.length?btn('optimize','Add missing keywords','sparkles','primary'):''}</div></div>
    <p>Keyword coverage is an estimate. Related evidence earns half credit. Employers use different screening criteria.</p>
    <div class="pair">${['before','after'].map((k,i)=>`<section class="panel pad"><h3>${i?'Current resume':'Original master'}</h3><h1>${a[k].score==null?'—':a[k].score+'%'}</h1><p>Matched keywords</p>${tags(a[k].matched)}<p>Missing exact keywords</p>${tags(a[k].missing)}<p>Related experience</p>${tags(a[k].related)}</section>`).join('')}</div>
    <h2>Relevant experience</h2><ul>${bullets(a.experience)}</ul>
    <h2>Qualifications to check</h2><ul>${bullets(a.requirements)}</ul>
    <h2>Semantic review</h2><p class="pre">${esc(a.semantic||(state.ai?'Run an AI review to check for qualification gaps.':'Add a Groq key for semantic analysis.'))}</p>
    ${a.evidence.map(x=>`<p><b>${esc(x.keyword)}</b> · ${esc(x.evidence)}</p>`).join('')}</div>`;
}
function details(){
  const d=record.data;
  $('#pane').innerHTML=`<form id="details" class="reading">
    <h2>${esc([d.company,d.role,d.day].join(' — '))}</h2>
    <p>Based on ${esc(d.masterName)}, version ${d.masterRev}. This copy is fixed to the workspace.</p>
    <div class="pair">${field('Company','company',d.company,'required maxlength="100"')+field('Job role','role',d.role,'required maxlength="120"')}</div>
    <div class="pair"><label>Status<select name="status">${options(state.stages,d.status)}</select></label>${field('Deadline','deadline',d.deadline,'type="date"')}</div>
    ${field('Notes','notes',d.notes,'maxlength="16000"',4)+field('Job description','jd',d.jd,'required maxlength="32000"',9)}
    <button class="primary">Save details</button><details><summary>Original master snapshot</summary><pre>${esc(d.base)}</pre></details></form>`;
  $('#details').onsubmit=e=>{
    e.preventDefault();
    const changes=Object.fromEntries(new FormData(e.target));
    if(changes.jd===d.jd)delete changes.jd;
    task('Saving…',()=>editRow(record,changes));
  };
}
function assistant(){
  popup('Workspace assistant',`<p>Use the saved master and verified knowledge to improve this ${tab==='letter'?'cover letter':'resume'}.</p>
    <div class="actions">${(tab==='letter'?['Expand with two relevant projects','Make it more personal','Shorten this letter']:['Add supported JD keywords','Sharpen the bullets','Emphasize relevant skills','Shorten to one page']).map(t=>btn('prompt',t,'','',t)).join('')}</div>
    ${field('Your request','request','','required maxlength="3000"',4)}
    <label>Response<select name="action"><option value="rewrite">Suggest an edit</option><option value="ask">Answer a question</option></select></label>`,'Send',data=>assist(data.action,data.request));
}
function reviewProjects(items,r){
  const choices=items.map(p=>`<label class="project-choice">
    <input type="checkbox" name="remove-${p.id}" ${p.remove?'checked':''}>
    <span><b>${esc(p.title)}</b>${p.remove?' <span class="tag">Suggested removal</span>':''}
    ${p.reason?`<span>${esc(p.reason)}</span>`:''}
    <small>${p.matches.length?'Matched terms · '+esc(p.matches.join(', ')):'No exact keyword matches'}</small></span></label>`).join('');
  popup('Review projects',`<p>Select projects to remove from this application. Keep at least one. Your master resume stays unchanged.</p>${choices}`,'Preview removal',data=>{
    const ids=items.filter(p=>data['remove-'+p.id]).map(p=>p.id);
    if(!ids.length||ids.length===items.length)throw Error('Select at least one project to remove and one to keep.');
    if(record?.id!==r.id||record.rev!==r.rev||tab!=='resume')throw Error('Reopen the project review for the current resume.');
    return assist('prune','',ids);
  },true);
}
async function assist(action,request='',project_ids=[]){
  const r=record,which=tab;
  if(cm)cm.setOption('readOnly',true);
  let res;
  const waiting=setTimeout(()=>{
    if($('#busy')&&!$('#busy').hidden)$('#busy').lastElementChild.textContent='Waiting for Groq… Short rate limits retry automatically.';
  },10000);
  try{res=await api(itemPath(r)+'/'+(which==='ats'?'resume':which)+'/assist?rev='+r.rev,'POST',{action,request,project_ids})}
  finally{clearTimeout(waiting);cm?.setOption('readOnly',false)}
  if(record?.id!==r.id||tab!==which)return;
  if(res.projects)return reviewProjects(res.projects,r);
  if(res.row){record=res.row;analysis();icons();notify('Analysis updated');return}
  if(!res.token){popup('Assistant',`<p class="pre">${esc(res.message)}</p>${btn('assistant','Ask another question','bot')}`);return}
  const emphasis=text=>esc(text).replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/\*([^*]+)\*/g,'<em>$1</em>');
  const edits=res.changes?.map(c=>`<section class="revision"><strong>${c.title?'Remove · '+esc(c.title):'Line '+c.line}</strong><del class="pre">${emphasis(c.before)}</del>${c.after?'<ins>'+emphasis(c.after)+'</ins>':''}</section>`).join('');
  const preview=edits?edits+'<details><summary>View complete LaTeX</summary><pre>'+esc(res.tex)+'</pre></details>':'<pre>'+esc(res.tex)+'</pre>';
  popup('Review suggestion',`<p>${esc(res.message)}</p><small>Verify all claims before applying. The current version stays in history.</small>${preview}`,'Apply changes',async()=>{
    record=await api(itemPath(r)+'/accept/'+res.token,'POST');close();editor();icons();notify('Changes saved');
  },true);
}


function fact(r){
  popup(r?'Edit entry':'Add verified entry',`<label>Category<select name="category">${options(state.categories,r?.data.category)}</select></label>
    ${field('Title','name',r?.data.name,'required maxlength="120"')}
    ${field('Verified details','text',r?.data.text,'required maxlength="4000"',6)}
    <small>Only include details you can verify. Groq can reference these when writing.</small>`,'Save entry',async data=>{
      if(r)await patch(r,data);else await api('facts','POST',data);
      close();go('facts');
    });
}
function more(r){
  const choice=(act,label,symbol)=>btn(act,label,symbol,'choice',r.id);
  popup(r.data.name||r.data.company,r.kind==='master'?
    choice('open','Edit LaTeX','file-code-2')+choice('rename','Rename','pencil')+choice('copy','Duplicate','copy')+
    choice('default','Set as default','star')+choice('delete','Delete resume','trash-2'):
    choice('open','Open workspace','folder-open')+choice('details','Details and notes','notebook-pen')+
    choice('stage','Change status','columns-3')+choice('pin',r.data.pinned?'Unpin workspace':'Pin workspace','pin')+choice('delete','Delete workspace','trash-2'));
}
async function editRow(r,changes){
  await patch(r,changes);close();await route();notify('Saved');
}
function go(hash){
  close();
  if(location.hash.slice(1)===hash)task('',route);
  else location.hash=hash;
}
async function run(act,id=''){
  const message=['projects','optimize','letter','analyze','fix'].includes(act)?'Preparing suggestion…':act==='compile'?'Compiling…':['copy','history','pin','default','save','theme','clean'].includes(act)?'Working…':'';
  await task(message,async()=>{
    if(act==='close'){close();return}
    if(act==='menu'){document.body.classList.toggle(matchMedia('(max-width: 960px)').matches?'menuopen':'collapsed');return}
    await flush();
    if(act==='logout'){
      await api('auth/logout','POST');authEvents?.postMessage('changed');location.replace('/');return;
    }
    const r=record?.id===id?record:find(id);
    switch(act){
      case 'new':return newJob();
      case 'upload':return upload();
      case 'search':return search();
      case 'open':return go('edit/'+id);
      case 'details':return go('edit/'+id+'/details');
      case 'alerts':return popup('Application deadlines',deadlines(upcoming()));
      case 'help':return popup('Help & shortcuts',`<p>Upload a master, review the LaTeX and create a workspace from a job description. Optimize, check the suggested edits and compile both documents.</p><p>Use Settings to export a backup or check connections.</p>
        <div class="between">Search <kbd>Ctrl K</kbd></div><div class="between">Save <kbd>Ctrl S</kbd></div><div class="between">Compile <kbd>Ctrl Enter</kbd></div>`);
      case 'theme':return editRow(state.settings,{theme:prefs.theme==='dark'?'light':'dark'});
      case 'clean':return editRow(state.settings,{samples:false});
      case 'more':case 'masterMore':return more(r);
      case 'fact':return fact(r);
      case 'board':case 'table':filters.view=act;localStorage.setItem('tracker',act);results();return;
      case 'pin':return editRow(r,{pinned:!r.data.pinned});
      case 'default':return editRow(state.settings,{default:id});
      case 'rename':return popup('Rename resume',field('Name','name',r.data.name,'required maxlength="120" autofocus'),'Rename',d=>editRow(r,d));
      case 'copy':await api(itemPath(r)+'/copy','POST');go('masters');return;
      case 'stage':return popup('Change status',`<label>Application status<select name="status">${options(state.stages,r.data.status)}</select></label>`,'Update status',d=>editRow(r,d));
      case 'delete':return popup('Delete '+(r.kind==='fact'?'entry':r.kind==='job'?'workspace':'master resume')+'?',
        `<p>This permanently removes ${esc(r.data.name||r.data.company+' — '+r.data.role)} and its stored files and versions. Other workspaces keep their own copies.</p>`,'Delete',async()=>{
          await api(itemPath(r)+'?rev='+r.rev,'DELETE');go(r.kind==='master'?'masters':r.kind==='fact'?'facts':page==='edit'?'jobs':page);
        });
      case 'save':return notify('Saved');
      case 'compile':return compile();
      case 'logs':return logs();
      case 'code':case 'preview':return mobileTab(act);
      case 'history':return versions();
      case 'download':return downloads();
      case 'prompt':$('#modal textarea').value=id;return;
      case 'assistant':return assistant();
      case 'projects':case 'letter':case 'optimize':case 'analyze':case 'fix':return assist(act);
    }
  });
}
let routeId=0;
async function route(){
  const seq=++routeId;
  await flush();
  close();document.body.classList.remove('menuopen');
  const [target,id,which]=location.hash.slice(1).split('/');
  await refresh();
  const row=target==='edit'&&['master','job'].includes(find(id)?.kind)?await api('items/'+id):null;
  if(seq!==routeId)return;
  record=row;cm=null;previewId++;
  page=row?'edit':Object.hasOwn(navs,target)?target:'dashboard';
  tab=row?.kind==='job'&&['letter','details','ats'].includes(which)?which:'resume';
  frame();main.className=page;
  if(page==='dashboard')dashboard();
  else if(page==='edit')editor();
  else if(page==='jobs'||page==='tracker')listing();
  else library();
  icons();window.scrollTo(0,0);
}
document.addEventListener('click',e=>{
  const a=e.target.closest('a[href^="#"]');
  if(a){
    document.body.classList.remove('menuopen');
    close();filters.status=a.dataset.filter||'';filters.query='';
    if(a.hash===location.hash)task('',route);
    return;
  }
  const el=e.target.closest('[data-act]');
  if(el&&!pending)run(el.dataset.act,el.dataset.id);
});
document.addEventListener('keydown',e=>{
  if(page==='auth')return;
  if(e.key==='Escape')document.body.classList.remove('menuopen');
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){
    e.preventDefault();if(!pending)run('search');
  }
});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=true}});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&dirty)task('',flush)});
window.addEventListener('hashchange',()=>{if(page!=='auth')task('',route)});
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
if(/^#(?:access_token|error|refresh_token)=/.test(location.hash)) history.replaceState(null,'','/');
route().catch(e=>{if(page!=='auth')main.innerHTML=empty(esc(e.message),'<a href="/" class="button">Retry</a>')});

