// PROTOTYPE. The saved page has no app behind it, so this makes tabs, dropdowns and switches click.
const q=new URLSearchParams(location.search),sheet=document.getElementById('tuned');
const MAP={Fuzzy:'brown',Mythic:'purple','Gifted Fuzzy':'cream',Buoyant:'blue',Commander:'commander','Basic Bee':'basic-black'};
const theme=t=>document.documentElement.dataset.theme=MAP[t]||'brown';theme(q.get('theme'));
const mode=b=>{sheet.disabled=b};
addEventListener('message',e=>{if(e.data.theme)theme(e.data.theme);if('before' in e.data)mode(e.data.before)});
if(q.has('before'))mode(true);
const tab=id=>{document.querySelectorAll('.content').forEach(x=>x.style.display=x.id===id+'-placeholder'?'flex':'none');document.querySelectorAll('.sidebar-item').forEach(x=>x.classList.toggle('active',x.id===id+'-tab'))};
tab(q.get('tab')||'home');
let on=false;
addEventListener('click',e=>{const t=e.target;
 const s=t.closest('.sidebar-item');if(s)return tab(s.id.split('-')[0]);
 if(t.closest('#start-btn,#stop-btn')){on=!on;document.getElementById('start-btn').classList.toggle('d-none',on);document.getElementById('stop-btn').classList.toggle('d-none',!on);return}
 const rm=t.closest('.home-task-remove');if(rm)return rm.closest('.home-task').remove();
 const sub=t.closest('.sub-nav-bar [id]');
 if(sub&&/tab-item/.test(sub.className)){[...sub.parentNode.children].forEach(x=>{x.classList.remove('active');const p=document.getElementById(x.id+'-tab');if(p)p.style.display='none'});sub.classList.add('active');const p=document.getElementById(sub.id+'-tab');if(p)p.style.display='block';return}
 const sel=t.closest('.custom-select'),menu=sel&&sel.querySelector('.select-menu'),was=menu&&menu.style.display==='block';
 document.querySelectorAll('.select-menu').forEach(m=>m.style.display='none');
 if(!sel)return;const o=t.closest('.option');
 if(o){sel.querySelector('.value').innerHTML=o.innerHTML;sel.querySelectorAll('.option').forEach(x=>x.classList.toggle('selected',x===o))}else if(!was)menu.style.display='block'});
addEventListener('keydown',e=>{if(/^Arrow(Left|Right)$/.test(e.key)&&e.target===document.body&&parent!==window)parent.postMessage({go:e.key==='ArrowLeft'?-1:1},'*')});
// Embedded in the Split draft: only the app's own pages, with the draft's bar and Home around them.
if(q.has('embed')){
 mode(true);const say=m=>parent.postMessage(m,'*'),css=document.createElement('style');// With the sidebar, the window's and the page's top padding stacked up; pages now start 24px down, like Home.
 css.textContent='.app-nav{display:none!important}.side-nav .main-content-container{padding-top:24px}.side-nav .page{padding-top:0}.side-nav .page>.sub-nav-bar{margin-bottom:0!important}.planter-mode .slider{accent-color:var(--primary)}[data-short]{font-size:0}[data-short]::after{content:attr(data-short);font-size:.875rem}';document.head.append(css);
 // Shorter names keep the Tools tabs on one row. They're only drawn over the full name, which search still reads.
 const SHORT={'Bond Calculator':'Bonds','Ticket Price Calculator':'Ticket Prices','Auto Gifted Basic Bee':'Gifted Basic Bee'};
 document.querySelectorAll('.tools-tab-item').forEach(e=>{const n=SHORT[e.textContent.trim()];if(n){e.title=e.textContent.trim();e.dataset.short=n}});
 const rail=document.createElement('link');rail.rel='stylesheet';rail.href='styles/top-nav.css';sheet.before(rail);
 const top=b=>{document.documentElement.classList.toggle('side-nav',!b);rail.disabled=!b;if(!b)rail.media='not all';else rail.media='all';const t=document.getElementById('top_nav');if(t)t.checked=b};top(q.has('top'));
 window.isMac=true;const s=document.createElement('script');s.src='scripts/search.js';s.onload=()=>say({ready:1});document.body.append(s);
 let found=[];
 addEventListener('message',({data:d})=>{if(d.tab)tab(d.tab);if('top' in d)top(d.top);
  if('search' in d){found=searchSettings(d.search);say({hits:found.map(r=>[r.title,r.path.names.join(' › ')])})}
  if('pick' in d&&found[d.pick]){const r=found[d.pick];say({cat:r.path.content.id.split('-')[0]});showSearchResult(r)}});
 addEventListener('change',e=>{if(e.target.id==='top_nav')say({topnav:e.target.checked})});
 addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();say({find:1})}});
 addEventListener('pointerdown',()=>say({away:1}));
}
