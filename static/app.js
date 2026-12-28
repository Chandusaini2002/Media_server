'use strict';
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const audio=$('#audioPlayer'), shell=$('#musicShell');
let queue=[],queueIndex=0,shuffle=false,repeat=false,observer=null,homeFeedObserver=null,homeFeedRequest=null,watchCleanup=null,settingsTimer=null,activeUploads=0,uploadJobs=[],processingTimer=null;
const csrf=()=>$('#csrf input').value;
const signedIn=()=>Boolean($('#main').dataset.user);
function toast(message){const t=$('#toast');t.textContent=message;t.hidden=false;clearTimeout(t.timer);t.timer=setTimeout(()=>t.hidden=true,4500);}
async function api(url,data,raw=false){
 const r=await fetch(url,{method:'POST',headers:{'X-CSRFToken':csrf(),'Content-Type':raw?'application/octet-stream':'application/json'},body:raw?data:JSON.stringify(data||{})});
 if(r.redirected){throw new Error('Please log in again.');}
 const body=await r.json().catch(()=>({error:`Request failed (${r.status})`}));
 if(!r.ok){const e=new Error(body.error||`Request failed (${r.status})`);e.status=r.status;e.data=body;throw e;}return body;
}
async function navigate(url,push=true,options){
 if(activeUploads || uploadJobs.some(j=>j.state==='waiting')){toast('Finish or cancel the upload queue before leaving this page.');return;}
 const response=await fetch(url,options);const html=await response.text();const doc=new DOMParser().parseFromString(html,'text/html');
 const next=doc.querySelector('#main');if(!next){location.href=url;return;}
 if(watchCleanup){watchCleanup(true);watchCleanup=null;}
 if(settingsTimer){clearInterval(settingsTimer);settingsTimer=null;}
 if(observer)observer.disconnect();if(homeFeedObserver){homeFeedObserver.disconnect();homeFeedObserver=null;}if(homeFeedRequest){homeFeedRequest.abort();homeFeedRequest=null;}if(processingTimer)clearInterval(processingTimer);
 $$('#main video').forEach(v=>v.pause());
 $('#main').replaceWith(next);
 // Refresh navigation and token after account-sensitive responses.
 $('#sidebar').replaceWith(doc.querySelector('#sidebar'));$('#topbar').replaceWith(doc.querySelector('#topbar'));$('#csrf').replaceWith(doc.querySelector('#csrf'));
 if(push)history.pushState({},'',response.url);document.title=doc.title;window.scrollTo(0,0);init();$('#main').focus({preventScroll:true});
}
document.addEventListener('click',e=>{
 const confirmation=e.target.closest('[data-confirm]');if(confirmation&&!confirm(confirmation.dataset.confirm)){e.preventDefault();return;}
 const link=e.target.closest('a');
 if(link&&!link.hasAttribute('data-native')&&!link.target&&!link.download&&link.origin===location.origin&&link.getAttribute('href')!=='#'&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.button===0&&!link.pathname.startsWith('/admin/')){e.preventDefault();navigate(link.href).catch(()=>toast('Could not load the page. Try again.'));}
 const play=e.target.closest('.play-music');if(play){queue=$$('.play-music').map(b=>({...b.dataset}));queueIndex=queue.findIndex(t=>t.id===play.dataset.id);playTrack(queueIndex);}
 const favorite=e.target.closest('.favorite');
 if(favorite){
  if(!signedIn()){navigate('/login/?next='+encodeURIComponent(location.pathname));return;}
  const id=favorite.dataset.id;
  if(favoritePending.has(id))return;
  favoritePending.add(id);favorite.disabled=true;
  api(`/media/${id}/favorite/`).then(r=>{
   favoriteStates.set(id,r.saved);
   $$('.favorite').filter(b=>b.dataset.id===id).forEach(b=>paintFavorite(b,r.saved));
   toast(r.saved?'Saved to favorites':'Removed from favorites');
  }).catch(e=>toast(e.message)).finally(()=>{favoritePending.delete(id);favorite.disabled=false;});
 }
 if(e.target.closest('#menuToggle')){e.stopPropagation();document.body.classList.toggle('sidebar-open');}else if(!e.target.closest('#sidebar')){document.body.classList.remove('sidebar-open');}
 if(e.target.closest('#themeToggle')){document.body.classList.toggle('light');localStorage.setItem('media-theme',document.body.classList.contains('light')?'light':'dark');}
 if(e.target.closest('.fullscreen-photo'))$('.photo-view').requestFullscreen?.();
});
document.addEventListener('submit',async e=>{
 const f=e.target;if(f.hasAttribute('data-native'))return;
 e.preventDefault();const data=new FormData(f);if(e.submitter?.name)data.append(e.submitter.name,e.submitter.value);
 const target=new URL(f.getAttribute('action')||location.href,location.href);
 const method=(f.getAttribute('method')||'get').toLowerCase();
 if(method==='post'&&/^\/media\/[^/]+\/action\/$/.test(target.pathname)&&['trash','delete'].includes(data.get('action'))){
   const password=await askPassword(data.get('action'));if(password===null)return;data.set('password',password);
 }
 if(method==='get'){const u=target;u.search=new URLSearchParams(data).toString();u.searchParams.delete('page');navigate(u.href).catch(e=>toast(e.message));}
 else navigate(target.href,true,{method:'POST',body:data}).catch(e=>toast(e.message));
});
window.addEventListener('popstate',()=>navigate(location.href,false).catch(()=>location.reload()));
window.addEventListener('beforeunload',e=>{if(activeUploads||uploadJobs.some(j=>j.state==='waiting')){e.preventDefault();e.returnValue='';}});
if(localStorage.getItem('media-theme')==='light')document.body.classList.add('light');
document.addEventListener('toggle',e=>{
 const details=e.target;
 if(details?.tagName==='DETAILS'){const card=details.closest('.media-card');if(card)card.classList.toggle('menu-open',details.open);}
},true);
function playTrack(index){
 if(!queue.length)return;queueIndex=(index+queue.length)%queue.length;const t=queue[queueIndex];
 $$('#main video').forEach(v=>v.pause());audio.src=t.url;audio.dataset.id=t.id;shell.hidden=false;$('#trackTitle').textContent=t.title;$('#trackCreator').textContent='@'+t.creator;
 audio.play().catch(()=>toast('Press play to start, or check browser format support.'));renderQueue();
}
function renderQueue(){const list=$('#queueList');list.replaceChildren();queue.forEach((t,i)=>{const b=document.createElement('button');b.textContent=(i===queueIndex?'▶ ':'')+t.title;b.onclick=()=>playTrack(i);list.append(b);});}
$('#previous').onclick=()=>playTrack(queueIndex-1);$('#next').onclick=()=>playTrack(shuffle?Math.floor(Math.random()*queue.length):queueIndex+1);
$('#shuffle').onclick=e=>{shuffle=!shuffle;e.currentTarget.setAttribute('aria-pressed',shuffle);};
$('#repeat').onclick=e=>{repeat=!repeat;e.currentTarget.setAttribute('aria-pressed',repeat);};
$('#expandPlayer').onclick=()=>shell.classList.toggle('expanded');
$('#closePlayer').onclick=()=>{audio.pause();audio.removeAttribute('src');audio.load();shell.hidden=true;};
audio.addEventListener('ended',()=>{if(repeat){audio.currentTime=0;audio.play().catch(()=>{});}else if(queueIndex+1<queue.length||shuffle)$('#next').click();});
audio.addEventListener('play',()=>$$('#main video').forEach(v=>v.pause()));
audio.addEventListener('error',()=>toast('Cannot play this track. It may be unavailable or unsupported by your browser.'));
let lastProgress=0;
function progressKey(id){return `pu_video_progress:${$('#main')?.dataset.user||'guest'}:${id}`;}
function readLocalProgress(id){try{const raw=JSON.parse(localStorage.getItem(progressKey(id))||'null');if(raw&&Number.isFinite(raw.seconds)&&raw.seconds>=0)return {seconds:raw.seconds,updated:Number(raw.updated)||0};}catch{}return null;}
function writeLocalProgress(id,seconds){try{localStorage.setItem(progressKey(id),JSON.stringify({seconds,updated:Date.now()}));}catch{}}
function saveProgress(player,explicitSeconds){
 const id=player?.dataset?.id;if(!id)return;
 const hasExplicit=typeof explicitSeconds==='number'&&Number.isFinite(explicitSeconds)&&explicitSeconds>=0;
 const rawSeconds=hasExplicit?explicitSeconds:player.currentTime;
 if(!Number.isFinite(rawSeconds)||rawSeconds<0)return;
 const seconds=(!hasExplicit&&Number.isFinite(player.duration)&&player.duration>0&&player.duration-rawSeconds<=2)?0:rawSeconds;
 if(player.tagName==='VIDEO')writeLocalProgress(id,seconds);
 if(!signedIn())return;
 const token=csrf();
 fetch(`/media/${encodeURIComponent(id)}/progress/`,{method:'POST',credentials:'same-origin',keepalive:true,headers:{'X-CSRFToken':token,'Content-Type':'application/json'},body:JSON.stringify({seconds})}).catch(()=>{});
}
audio.addEventListener('timeupdate',()=>{if(Date.now()-lastProgress>5000){lastProgress=Date.now();saveProgress(audio);}});audio.addEventListener('pause',()=>saveProgress(audio));
function askPassword(action){
 return new Promise(resolve=>{
 const dialog=document.createElement('dialog');dialog.className='password-dialog';
 const title=document.createElement('h2');title.textContent=action==='delete'?'Delete permanently?':'Move to Trash?';
 const label=document.createElement('label');label.textContent='Enter your account password to confirm';
 const input=document.createElement('input');input.type='password';input.autocomplete='current-password';input.required=true;label.append(input);enhancePasswordInput(input);
 const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Cancel';
 const submit=document.createElement('button');submit.type='submit';submit.textContent='Confirm';submit.className='danger';
 const form=document.createElement('form');form.className='stack';form.append(title,label,cancel,submit);dialog.append(form);document.body.append(dialog);
 const finish=value=>{input.value='';dialog.close();dialog.remove();resolve(value);};
 cancel.onclick=()=>finish(null);dialog.oncancel=e=>{e.preventDefault();finish(null);};
 form.onsubmit=e=>{e.preventDefault();e.stopPropagation();finish(input.value);};dialog.showModal();input.focus();
 });
}
function initSearch(){
 $$('form[data-search-scope]').forEach(form=>{
 const input=$('input[name="q"]',form),list=document.createElement('div');list.className='search-results';list.hidden=true;list.setAttribute('aria-label','Search suggestions');form.append(list);
 let timer,controller,version=0;
 input.autocomplete='off';input.setAttribute('aria-expanded','false');
 const hide=()=>{list.hidden=true;input.setAttribute('aria-expanded','false');};
 input.addEventListener('input',()=>{
 clearTimeout(timer);controller?.abort();const current=++version;hide();const q=input.value.trim();if(!q)return;
 timer=setTimeout(async()=>{controller=new AbortController();try{
 const params=new URLSearchParams({q,scope:form.dataset.searchScope,kind:form.dataset.searchKind||''});
 const response=await fetch('/api/search/?'+params,{signal:controller.signal});if(!response.ok)throw new Error('Search unavailable');const data=await response.json();
 if(current!==version||!form.isConnected)return;list.replaceChildren();
 const allLink=document.createElement('a');allLink.href='/?q='+encodeURIComponent(q)+'&tab=all';allLink.textContent=`Search "${q}" across All, Images, Shorts, Videos, Apps, MP3, TXT & Files`;allLink.dataset.kind='All';list.append(allLink);
 data.results.forEach(item=>{const a=document.createElement('a');a.href=item.url;a.textContent=item.title;if(item.kind_display)a.dataset.kind=item.kind_display;list.append(a);});
 if(!data.results.length){const empty=document.createElement('span');empty.textContent='Press Enter to search across all categories';list.append(empty);}
 list.hidden=false;input.setAttribute('aria-expanded','true');
 }catch(e){if(e.name!=='AbortError')hide();}},180);
 });
 form.addEventListener('keydown',e=>{const links=$$('a',list);if(e.key==='Escape'){hide();input.focus();}if(e.key==='ArrowDown'&&links.length){e.preventDefault();links[(links.indexOf(document.activeElement)+1)%links.length].focus();}if(e.key==='ArrowUp'&&links.length){e.preventDefault();const i=links.indexOf(document.activeElement);if(i<=0)input.focus();else links[i-1].focus();}});
 form.addEventListener('focusout',()=>setTimeout(()=>{if(!form.contains(document.activeElement))hide();},0));
 });
}
// One preference survives feed pagination and in-app navigation.
let shortsMuted=true;
try{shortsMuted=localStorage.getItem('shorts-muted')!=='false';}catch(e){}
let shortsSoundTimer=null;
function setShortsMuted(muted,showControl=true){
 shortsMuted=muted;
 try{localStorage.setItem('shorts-muted',String(muted));}catch(e){}
 $$('[data-short]').forEach(v=>v.muted=muted);
 $$('.short-sound').forEach(b=>{b.textContent=muted?'🔇':'🔊';b.title=muted?'Unmute all Shorts':'Mute all Shorts';b.setAttribute('aria-label',muted?'Unmute all Shorts':'Mute all Shorts');b.setAttribute('aria-pressed',String(!muted));});
 clearTimeout(shortsSoundTimer);
 $$('.short-sound').forEach(b=>b.classList.toggle('sound-visible',showControl));
 if(showControl)shortsSoundTimer=setTimeout(()=>$$('.short-sound').forEach(b=>b.classList.remove('sound-visible')),5000);
}
const favoriteStates=new Map(),favoritePending=new Set();
let favoriteUser=null;
function paintFavorite(button,saved){
 button.style.color=saved?'#ef4444':'';
 button.setAttribute('aria-pressed',String(saved));
 button.setAttribute('aria-label',saved?'Remove from favorites':'Save favorite');
 button.textContent=button.classList.contains('icon')?(saved?'♥':'♡'):(saved?'♥ Favorited':'♡ Favorite');
}
function initFavorites(){
 const user=$('#main').dataset.user||'';
 if(user!==favoriteUser){favoriteStates.clear();favoriteUser=user;}
 const state=$('#favoriteState');
 if(state){
  const ids=new Set(JSON.parse(state.textContent));
  favoriteStates.clear();ids.forEach(id=>favoriteStates.set(id,true));
  $$('.favorite').forEach(b=>paintFavorite(b,ids.has(b.dataset.id)));
 }else $$('.favorite').forEach(b=>paintFavorite(b,favoriteStates.get(b.dataset.id)===true));
}
function initHomeFeed(){
 const grid=$('#main .media-grid'),sentinel=$('#feedSentinel'),loading=$('#feedLoading');
 if(!grid||!sentinel||!loading||!('IntersectionObserver' in window))return;
 const spinner=$('.feed-spinner',loading),loadingText=$('#feedLoadingText',loading),retryButton=$('#feedRetry',loading);
 if(!spinner||!loadingText||!retryButton)return;
 let page=Number(sentinel.dataset.page)||1;
 let hasNextPage=sentinel.dataset.hasNext==='true';
 let isLoading=false;
 const seenIds=new Set($$('.media-card',grid).map(card=>card.dataset.mediaId).filter(Boolean));
 const feedObserver=new IntersectionObserver(entries=>{
  if(hasNextPage&&!isLoading&&entries.some(entry=>entry.target===sentinel&&entry.isIntersecting))loadNextPage();
 },{rootMargin:'400px'});
 const stopObserving=()=>{
  feedObserver.disconnect();
  if(homeFeedObserver===feedObserver)homeFeedObserver=null;
  sentinel.hidden=true;
 };
 async function loadNextPage(){
  if(!hasNextPage||isLoading)return;
  isLoading=true;loading.hidden=false;spinner.hidden=false;retryButton.hidden=true;loadingText.textContent='Loading more media…';
  const nextPage=page+1;
  const controller=new AbortController();
  homeFeedRequest=controller;
  const nextUrl=new URL(location.href);
  nextUrl.searchParams.set('page',String(nextPage));
  if(sentinel.dataset.seed)nextUrl.searchParams.set('seed',sentinel.dataset.seed);
  try{
   const response=await fetch(nextUrl.href,{signal:controller.signal});
   if(!response.ok)throw new Error(`Could not load more media (${response.status}).`);
   const doc=new DOMParser().parseFromString(await response.text(),'text/html');
   const nextGrid=doc.querySelector('#main .media-grid'),nextSentinel=doc.querySelector('#feedSentinel');
   if(!nextGrid||!nextSentinel)throw new Error('Could not load more media.');
   if(!sentinel.isConnected)return;
   const appended=[];
   $$('.media-card',nextGrid).forEach(card=>{
    const id=card.dataset.mediaId;
    if(!id||seenIds.has(id))return;
    seenIds.add(id);
    const nextCard=document.importNode(card,true);
    grid.insertBefore(nextCard,sentinel);
    appended.push(nextCard);
   });
   appended.forEach(card=>$$('.favorite',card).forEach(button=>paintFavorite(button,favoriteStates.get(button.dataset.id)===true)));
   page=Number(nextSentinel.dataset.page)||nextPage;
   hasNextPage=nextSentinel.dataset.hasNext==='true';
   sentinel.dataset.page=String(page);
   sentinel.dataset.hasNext=String(hasNextPage);
   if(hasNextPage){feedObserver.unobserve(sentinel);feedObserver.observe(sentinel);}
   else stopObserving();
  }catch(error){
   if(error.name!=='AbortError'){
    spinner.hidden=true;
    loadingText.textContent='Could not load more media.';
    retryButton.hidden=false;
    toast(error.message||'Could not load more media.');
   }
  }finally{
   if(homeFeedRequest===controller)homeFeedRequest=null;
   isLoading=false;
   if(retryButton.hidden)loading.hidden=true;
  }
 }
 retryButton.addEventListener('click',()=>loadNextPage());
 if(hasNextPage){
  homeFeedObserver=feedObserver;
  feedObserver.observe(sentinel);
 }else stopObserving();
}
function enhancePasswordInput(input){
 if(!input||input.type!=='password'||input.closest('.password-field'))return;
 const wrap=document.createElement('span');wrap.className='password-field';
 input.parentNode.insertBefore(wrap,input);wrap.append(input);
 const btn=document.createElement('button');
 btn.type='button';btn.className='password-toggle';
 const eyeOff='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
 const eyeOn='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
 const sync=shown=>{
  btn.innerHTML=shown?eyeOff:eyeOn;
  const text=shown?'Hide password':'Show password';
  btn.setAttribute('aria-label',text);btn.setAttribute('aria-pressed',String(shown));btn.title=text;
 };
 sync(false);
 btn.addEventListener('click',()=>{
  const shown=input.type==='password';
  const start=input.selectionStart,end=input.selectionEnd;
  input.type=shown?'text':'password';
  sync(shown);
  input.focus({preventScroll:true});
  if(start!==null&&end!==null){try{input.setSelectionRange(start,end);}catch{}}
 });
 wrap.append(btn);
}
function initPasswordToggles(){
 $$('#main input[type="password"]').forEach(enhancePasswordInput);
}
function initSettingsPage(){
 const app=$('#settingsApp');if(!app)return;
 const tabs=$$('[data-stg-tab]',app),panels=$$('[data-stg-panel]',app);
 const nav=$('#stgSidebar',app),navToggle=$('#stgNavToggle',app),navLabel=$('#stgNavCurrentLabel',app);
 const validTabs=new Set(tabs.map(t=>t.dataset.stgTab));
 const activate=tabName=>{
  const target=validTabs.has(tabName)?tabName:'profile';
  tabs.forEach(t=>{
   const active=t.dataset.stgTab===target;
   t.classList.toggle('active',active);
   t.setAttribute('aria-selected',String(active));
   if(active&&navLabel)navLabel.textContent=$('span',t)?.textContent||target;
  });
  panels.forEach(p=>{p.hidden=p.dataset.stgPanel!==target;});
  if(nav&&navToggle){nav.classList.remove('open');navToggle.setAttribute('aria-expanded','false');}
 };
 const hashTab=(location.hash||'').replace(/^#/,'');
 const initial=app.dataset.initialTab==='security'?'security':(validTabs.has(hashTab)?hashTab:(app.dataset.initialTab||'profile'));
 activate(initial);
 tabs.forEach(t=>t.addEventListener('click',()=>{
  const tab=t.dataset.stgTab;
  activate(tab);
  try{history.replaceState(null,'',location.pathname+location.search+'#'+tab);}catch{}
 }));
 if(navToggle&&nav){
  navToggle.addEventListener('click',()=>{
   const open=nav.classList.toggle('open');
   navToggle.setAttribute('aria-expanded',String(open));
  });
 }
 // Storage quota bar + percentage
 const used=Number(app.dataset.used)||0,quota=Math.max(1,Number(app.dataset.quota)||1);
 const pct=Math.max(0,Math.min(100,Math.round((used/quota)*100)));
 $$('[data-storage-bar]',app).forEach(bar=>{
  bar.style.width=pct+'%';
  bar.classList.toggle('warn',pct>=75&&pct<90);
  bar.classList.toggle('crit',pct>=90);
 });
 const pctEl=$('#stgStoragePct',app);if(pctEl)pctEl.textContent=pct+'%';
 // Bio character counter
 const bio=$('#stgBio',app),bioCount=$('#stgBioCount',app);
 if(bio&&bioCount){const sync=()=>bioCount.textContent=String(bio.value.length);sync();bio.addEventListener('input',sync);}
 // Avatar live client-side preview
 const avatarInput=$('#stgAvatarInput',app),avatarName=$('#stgAvatarName',app);
 let avatarPreview=$('#stgAvatarPreview',app);
 if(avatarInput&&avatarPreview){
  let previewUrl=null;
  avatarInput.addEventListener('change',()=>{
   const file=avatarInput.files?.[0];if(!file)return;
   if(previewUrl)URL.revokeObjectURL(previewUrl);
   previewUrl=URL.createObjectURL(file);
   if(avatarPreview.tagName==='IMG'){avatarPreview.src=previewUrl;}
   else{
    const img=document.createElement('img');
    img.className='stg-avatar-preview';img.id='stgAvatarPreview';img.alt='Selected avatar preview';img.src=previewUrl;
    avatarPreview.replaceWith(img);avatarPreview=img;
   }
   if(avatarName)avatarName.textContent=`Selected: ${file.name} (${(file.size/1024).toFixed(0)} KB)`;
  });
 }
 // Real playback preferences (localStorage-backed)
 const bindToggle=(id,get,set)=>{
  const el=$(id,app);if(!el)return;
  el.checked=get();
  el.addEventListener('change',()=>set(el.checked));
 };
 bindToggle('#stgPrefVideosAutoplay',()=>{try{return localStorage.getItem('pu_video_autoplay')!=='0';}catch{return true;}},v=>{try{localStorage.setItem('pu_video_autoplay',v?'1':'0');}catch{}toast(v?'Videos autoplay next ON':'Videos autoplay next OFF');});
 bindToggle('#stgPrefWatchAutoNext',()=>{try{return localStorage.getItem('auto-next')!=='off';}catch{return true;}},v=>{try{localStorage.setItem('auto-next',v?'on':'off');}catch{}toast(v?'Watch auto-next ON':'Watch auto-next OFF');});
 bindToggle('#stgPrefShortsMuted',()=>{try{return localStorage.getItem('shorts-muted')!=='false';}catch{return true;}},v=>{setShortsMuted(v,false);toast(v?'Shorts start muted':'Shorts start unmuted');});
 // Real theme preference (localStorage-backed)
 const themeBtns=$$('[data-theme-choice]',app);
 const syncTheme=()=>{const cur=document.body.classList.contains('light')?'light':'dark';themeBtns.forEach(b=>{const active=b.dataset.themeChoice===cur;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});};
 syncTheme();
 themeBtns.forEach(b=>b.addEventListener('click',()=>{
  const light=b.dataset.themeChoice==='light';
  document.body.classList.toggle('light',light);
  try{localStorage.setItem('media-theme',light?'light':'dark');}catch{}
  syncTheme();
 }));
 // Live server hardware metrics (RAM, storage, processor speed, temperature) for all signed-in users
 const fmtBytes=b=>{if(!b||b<0)return '0 B';const u=['B','KB','MB','GB','TB'];let i=0;while(b>=1024&&i<u.length-1){b/=1024;i++;}return (i>=2?b.toFixed(1):Math.round(b))+' '+u[i];};
 const fmtRate=bps=>{if(!bps||bps<1024)return Math.round(bps||0)+' B/s';if(bps<1048576)return (bps/1024).toFixed(1)+' KB/s';return (bps/1048576).toFixed(2)+' MB/s';};
 const fmtUp=s=>{const d=Math.floor(s/86400),h=Math.floor((s%86400)/3600),m=Math.floor((s%3600)/60);return (d?d+'d ':'')+(h?h+'h ':'')+m+'m';};
 const setBar=(id,p)=>{const el=document.getElementById(id);if(!el)return;el.style.width=Math.max(0,Math.min(100,p||0))+'%';el.classList.toggle('warn',p>=75&&p<90);el.classList.toggle('crit',p>=90);};
 const hwGrid=$('#stgServerHw',app);
 const sysMonitor=$('#sysMonitor',app);
 const pollHardware=()=>{
  if(!hwGrid||!document.getElementById('stgServerHw'))return;
  fetch('/api/server/hardware/',{credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(d=>{
   if(!d)return;
   const speed=d.cpu_freq_ghz!=null?(d.cpu_freq_ghz.toFixed(2)+' GHz'):'Clock unavailable';
   $('#hwCpuSpeed').textContent=`${speed} · ${d.cores} core${d.cores===1?'':'s'}`;
   $('#hwCpuPct').textContent=`${d.cpu_pct}%`;setBar('hwCpuBar',d.cpu_pct);
   $('#hwLoad').textContent=`Load ${d.load?d.load[0]:0}`;
   $('#hwCpuModel').textContent=d.cpu_model||'';
   $('#hwRamPct').textContent=`${d.mem_pct}%`;setBar('hwRamBar',d.mem_pct);
   $('#hwRamMeta').textContent=`${fmtBytes(d.mem_used)} / ${fmtBytes(d.mem_total)}`;
   $('#hwRamSwap').textContent=d.swap_total?`Swap ${fmtBytes(d.swap_used)}`:'System memory';
   $('#hwDiskPct').textContent=`${d.disk_pct}%`;setBar('hwDiskBar',d.disk_pct);
   $('#hwDiskMeta').textContent=`${fmtBytes(d.disk_used)} / ${fmtBytes(d.disk_total)}`;
   $('#hwDiskFree').textContent=`${fmtBytes(d.disk_free)} free`;
   if(d.temp_c!=null){
    $('#hwTempVal').textContent=`${d.temp_c} °C`;
    $('#hwTempStatus').textContent='CPU thermal sensor';
    setBar('hwTempBar',Math.min(100,d.temp_c));
   }else{
    $('#hwTempVal').textContent='N/A';
    $('#hwTempStatus').textContent=`Sensor unavailable on ${d.platform||'host'}`;
    setBar('hwTempBar',0);
   }
   $('#hwUptime').textContent=d.uptime_sec?`Uptime ${fmtUp(d.uptime_sec)}`:'Uptime --';
  }).catch(()=>{});
 };
 // Staff live system telemetry inside Storage tab
 const pollAdmin=()=>{
  if(!sysMonitor||!document.getElementById('sysMonitor'))return;
  fetch('/api/system/stats/',{credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(d=>{
   if(!d)return;
   $('#sysCpuVal').textContent=d.cpu_pct+'%';setBar('sysCpuBar',d.cpu_pct);
   $('#sysCpuMeta').textContent=d.cores+' CPU cores';$('#sysLoad').textContent='Load: '+(d.load?d.load[0]:0);
   $('#sysTemp').textContent=d.temp_c!=null?(d.temp_c+' °C'):'Active';
   $('#sysRamVal').textContent=d.mem_pct+'%';setBar('sysRamBar',d.mem_pct);
   $('#sysRamMeta').textContent=fmtBytes(d.mem_used)+' / '+fmtBytes(d.mem_total);$('#sysSwap').textContent='Swap: '+fmtBytes(d.swap_used);
   $('#sysNetIface').textContent=(d.ifaces&&d.ifaces.length)?d.ifaces.slice(0,2).join(', '):'LAN';
   $('#sysNetRx').textContent=fmtRate(d.net_rx_bps);$('#sysNetTx').textContent=fmtRate(d.net_tx_bps);
   $('#sysNetRxTot').textContent='Total: '+fmtBytes(d.net_rx_total);$('#sysNetTxTot').textContent='Total: '+fmtBytes(d.net_tx_total);
   $('#sysDiskVal').textContent=d.disk_pct+'%';setBar('sysDiskBar',d.disk_pct);
   $('#sysDiskMeta').textContent=fmtBytes(d.disk_used)+' / '+fmtBytes(d.disk_total);$('#sysDiskFree').textContent='Free: '+fmtBytes(d.disk_free);
   $('#sysUptime').textContent=fmtUp(d.uptime_sec||0);
  }).catch(()=>{});
 };
 if(hwGrid||sysMonitor){
  pollHardware();pollAdmin();
  settingsTimer=setInterval(()=>{
   if(!document.getElementById('stgServerHw')&&!document.getElementById('sysMonitor')){clearInterval(settingsTimer);settingsTimer=null;return;}
   pollHardware();pollAdmin();
  },3000);
 }
}
function init(){
 document.body.classList.toggle('shorts-active',Boolean($('#shortFeed')));
 $('#main').classList.toggle('shorts-view',Boolean($('#shortFeed')));
 initFavorites();
 initSearch();
 initPasswordToggles();
 initSettingsPage();
 initHomeFeed();
 $$('#sidebar nav a').forEach(a=>a.classList.toggle('active',a.pathname===location.pathname));
 const video=$('#watchVideo');if(video){
  const mediaId=video.dataset.id||'';
  const serverPos=Number(video.dataset.position)||0;
  const serverUpdated=Number(video.dataset.positionUpdated)||0;
  const localProg=mediaId?readLocalProgress(mediaId):null;
  let resumeTarget=signedIn()
   ?((localProg&&(localProg.updated>serverUpdated||serverPos<=0))?localProg.seconds:serverPos)
   :(localProg?localProg.seconds:0);
  if(!Number.isFinite(resumeTarget)||resumeTarget<0)resumeTarget=0;
  let resumeApplied=!(resumeTarget>0.5);
  let seekInProgress=false;
  let last=0;
  const canSeekTo=pos=>{
   if(!video.seekable||video.seekable.length===0)return false;
   for(let i=0;i<video.seekable.length;i++){if(pos>=video.seekable.start(i)&&pos<=video.seekable.end(i))return true;}
   return false;
  };
  const persist=(force,explicit)=>{
   if(typeof explicit==='number'){last=Date.now();saveProgress(video,explicit);return;}
   if(!resumeApplied||seekInProgress||video.readyState<1||!Number.isFinite(video.duration)||video.duration<=0)return;
   if(!force&&Date.now()-last<5000)return;
   last=Date.now();
   saveProgress(video);
  };
  const applyResume=(allowWithoutSeekable=false)=>{
   if(resumeApplied||seekInProgress||!Number.isFinite(video.duration)||video.duration<=0)return;
   if(resumeTarget>=video.duration-2){
    resumeTarget=0;resumeApplied=true;
    saveProgress(video,0);
    return;
   }
   const target=Math.min(resumeTarget,Math.max(0,video.duration-0.5));
   if(!canSeekTo(target)&&!allowWithoutSeekable&&video.readyState<3)return;
   seekInProgress=true;
   try{
    video.currentTime=target;
    if(Math.abs(video.currentTime-target)<=2){seekInProgress=false;resumeApplied=true;}
   }catch{
    seekInProgress=false;
   }
  };
  const onLoaded=()=>applyResume(false);
  const onCanPlay=()=>applyResume(true);
  const onSeeked=()=>{
   if(seekInProgress){seekInProgress=false;resumeApplied=true;return;}
   persist(true);
  };
  const onVisibility=()=>{if(document.visibilityState==='hidden')persist(true);};
  const onLeave=()=>persist(true);
  const toggle=$('#autoNext');if(toggle){toggle.checked=localStorage.getItem('auto-next')!=='off';toggle.onchange=()=>localStorage.setItem('auto-next',toggle.checked?'on':'off');}
  video.addEventListener('loadedmetadata',onLoaded);
  video.addEventListener('durationchange',onLoaded);
  video.addEventListener('canplay',onCanPlay);
  video.addEventListener('seeked',onSeeked);
  video.addEventListener('play',()=>audio.pause());
  video.addEventListener('pause',()=>persist(true));
  video.addEventListener('timeupdate',()=>persist(false));
  video.addEventListener('ended',()=>{
   resumeTarget=0;resumeApplied=true;seekInProgress=false;
   persist(true,0);
   if(toggle?.checked&&video.dataset.next)navigate(video.dataset.next).catch(()=>toast('Could not load the next video.'));
  });
  video.addEventListener('error',()=>toast('Playback unavailable. Your browser may not support this codec. Download the file or convert it offline.'));
  document.addEventListener('visibilitychange',onVisibility);
  window.addEventListener('pagehide',onLeave);
  window.addEventListener('beforeunload',onLeave);
  watchCleanup=shouldSave=>{
   if(shouldSave)persist(true);
   document.removeEventListener('visibilitychange',onVisibility);
   window.removeEventListener('pagehide',onLeave);
   window.removeEventListener('beforeunload',onLeave);
  };
  if(video.readyState>=1)applyResume(false);
  if(resumeApplied)video.play().catch(()=>toast('Your browser blocked autoplay. Press play to start.'));
  const speed=$('#videoSpeed');if(speed)speed.onchange=e=>video.playbackRate=Number(e.target.value);
 }
 const feed=$('#shortFeed');if(feed){
 const videos=$$('video',feed);let active=null;
 setShortsMuted(shortsMuted,false);
 const playShort=v=>{v.muted=shortsMuted;v.play().catch(e=>{if(active===v&&e.name==='NotAllowedError')toast('Tap the Short to start playback with your chosen sound setting.');});};
 observer=new IntersectionObserver(entries=>{
 const visible=entries.filter(e=>e.isIntersecting&&e.intersectionRatio>.65).sort((a,b)=>b.intersectionRatio-a.intersectionRatio)[0];
 if(visible){const v=visible.target;active=v;audio.pause();videos.forEach(other=>{if(other!==v)other.pause();});if(!v.hasAttribute('src')){v.src=v.dataset.src;v.load();}playShort(v);
 const index=videos.indexOf(v);videos.forEach((other,i)=>{if(Math.abs(i-index)>1&&other.hasAttribute('src')){other.pause();other.removeAttribute('src');other.load();}});
 }else entries.forEach(e=>{if(e.intersectionRatio<=.65){e.target.pause();if(active===e.target)active=null;}});
 },{root:feed,threshold:[0,.65]});
 videos.forEach(v=>{
 observer.observe(v);
 const progressBar=$('.short-progress',v.closest('.short-card'));
 let scrubbing=false;
 const updateShortProgress=()=>{
  if(!progressBar)return;
  const ready=Number.isFinite(v.duration)&&v.duration>0;
  progressBar.disabled=!ready;
  if(!scrubbing)progressBar.value=ready?Math.min(100,100*v.currentTime/v.duration):0;
  progressBar.style.setProperty('--played',progressBar.value+'%');
 };
 if(progressBar){
  progressBar.addEventListener('pointerdown',e=>{scrubbing=true;e.stopPropagation();});
  progressBar.addEventListener('click',e=>e.stopPropagation());
  progressBar.addEventListener('input',e=>{
   e.stopPropagation();
   if(Number.isFinite(v.duration)&&v.duration>0){v.currentTime=v.duration*Math.max(0,Math.min(100,Number(progressBar.value)))/100;progressBar.style.setProperty('--played',progressBar.value+'%');}
  });
  ['pointerup','pointercancel','lostpointercapture','change','blur'].forEach(event=>progressBar.addEventListener(event,()=>{scrubbing=false;updateShortProgress();}));
 }
 ['timeupdate','loadedmetadata','durationchange','emptied','ended'].forEach(event=>v.addEventListener(event,updateShortProgress));
 updateShortProgress();
 const playButton=$('.short-play',v.closest('.short-card'));
 const updatePlayIcon=()=>{if(!playButton)return;playButton.textContent=v.paused?'▶':'⏸';playButton.setAttribute('aria-label',v.paused?'Play Short':'Pause Short');playButton.title=v.paused?'Play Short':'Pause Short';};
 if(playButton){playButton.onclick=()=>{if(v!==active)return;if(v.paused)playShort(v);else v.pause();};v.addEventListener('play',updatePlayIcon);v.addEventListener('pause',updatePlayIcon);updatePlayIcon();}
 const toggle=()=>{if(v!==active)return;setShortsMuted(!shortsMuted);if(v.paused)playShort(v);};
 v.onclick=toggle;v.onkeydown=e=>{if(e.key===' '||e.key==='Enter'){e.preventDefault();toggle();}};
 v.addEventListener('play',()=>{if(v!==active){v.pause();return;}audio.pause();videos.forEach(other=>{if(other!==v)other.pause();});});
 v.addEventListener('error',()=>toast('This Short cannot play in this browser.'));
 });
 $$('.short-sound',feed).forEach(button=>button.onclick=()=>{setShortsMuted(!shortsMuted);if(active&&active.paused)playShort(active);});
 let advancing=false;const next=$('#shortNext');
 if(next){const more=document.createElement('div');more.className='short-more';more.textContent='Scroll for more Shorts ↓';feed.append(more);
 feed.addEventListener('scroll',()=>{if(!advancing&&feed.scrollTop+feed.clientHeight>=feed.scrollHeight-40){advancing=true;navigate(next.href).catch(()=>{advancing=false;toast('Could not load more Shorts. Use Next to retry.');});}});}
 feed.onkeydown=e=>{if(e.target!==feed&&e.target.tagName!=='ARTICLE')return;if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();feed.scrollBy({top:(e.key==='ArrowDown'?1:-1)*feed.clientHeight,behavior:'smooth'});}};feed.tabIndex=0;
 }
 if($('#uploader'))initUploader();
}
function initUploader(){
 uploadJobs=[];const input=$('#fileInput'),drop=$('#dropzone');
 input.onchange=()=>addFiles(input.files);
 drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragover');};drop.ondragleave=()=>drop.classList.remove('dragover');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('dragover');addFiles(e.dataTransfer.files);};
 $('#startUploads').onclick=()=>pump();$('#clearUploads').onclick=()=>{uploadJobs=uploadJobs.filter(j=>!['done','cancelled'].includes(j.state));renderUploads();};renderUploads();
}
function detectUploadKind(name,selected){
 const ext=(name.includes('.')?'.'+name.split('.').pop():'').toLowerCase();
 const sets={
  video:['.mp4','.webm','.mov','.mkv','.m4v'],
  short:['.mp4','.webm','.mov','.mkv','.m4v'],
  music:['.mp3','.m4a','.ogg','.wav','.flac','.aac'],
  photo:['.jpg','.jpeg','.png','.webp','.gif'],
  app:['.apk','.aab','.xapk','.apkm','.exe','.msi','.msix','.dmg','.pkg','.deb','.rpm','.appimage','.flatpak','.ipa','.jar','.zip','.7z','.tar','.gz','.xz','.bin','.run','.sh','.bat']
 };
 if(selected&&selected!=='auto'&&(selected==='file'||(sets[selected]&&sets[selected].includes(ext))))return selected;
 if(sets.video.includes(ext))return selected==='short'?'short':'video';
 if(sets.music.includes(ext))return 'music';
 if(sets.photo.includes(ext))return 'photo';
 if(['.apk','.aab','.xapk','.apkm','.exe','.msi','.msix','.dmg','.pkg','.deb','.rpm','.appimage','.flatpak','.ipa','.jar','.bin','.run'].includes(ext))return 'app';
 return 'file';
}
function addFiles(files){if(!files.length)return;
 const selected=$('#uploadKind').value,isPublic=$('#uploadVisibility')?$('#uploadVisibility').value==='public':false;
 for(const file of files)uploadJobs.push({file,kind:detectUploadKind(file.name,selected),folder:$('#uploadFolder').value,public:isPublic,state:'waiting',percent:0,message:'Waiting',id:null,cancelled:false});renderUploads();
}
function renderUploads(){const container=$('#uploadQueue');if(!container)return;
 const uploading=[],failed=[],waiting=[],finished=[];
 uploadJobs.forEach(job=>{
  if(job.state==='uploading')uploading.push(job);
  else if(job.state==='failed')failed.push(job);
  else if(job.state==='waiting')waiting.push(job);
  else finished.push(job);
 });
 const doneCount=finished.filter(j=>j.state==='done').length;
 const visible=[...uploading,...failed,...waiting.slice(0,50),...finished.slice(-25)];
 const frag=document.createDocumentFragment();
 visible.forEach(job=>{const row=document.createElement('div');row.className='upload-row';const info=document.createElement('div'),name=document.createElement('strong'),small=document.createElement('small');name.textContent=job.file.name;small.textContent=`${(job.file.size/1024/1024).toFixed(1)} MB · ${job.kind}${job.public?' · Public':' · Private'}`;info.append(name,small);const bar=document.createElement('progress');bar.max=100;bar.value=job.percent;const state=document.createElement('span');state.className='upload-state';state.textContent=job.message;const b=document.createElement('button');b.className='quiet';
 if(job.state==='failed'){b.textContent='Retry';b.onclick=()=>{job.state='waiting';job.cancelled=false;job.percent=0;job.id=null;pump();};}
 else if(['waiting','uploading'].includes(job.state)){b.textContent='Cancel';b.onclick=()=>{job.cancelled=true;if(job.state==='waiting'){job.state='cancelled';job.message='Cancelled';}renderUploads();};}
 else{b.textContent=job.state==='done'?'Uploaded':'Cancelled';b.disabled=true;}row.append(info,bar,state,b);frag.append(row);});
 const hiddenCount=uploadJobs.length-visible.length;
 if(hiddenCount>0){const note=document.createElement('p');note.className='muted';note.textContent=`Showing ${visible.length} of ${uploadJobs.length} files (${waiting.length} waiting · ${failed.length} failed · ${doneCount} uploaded).`;frag.append(note);}
 container.replaceChildren(frag);
 $('#queueSummary').textContent=`${doneCount} / ${uploadJobs.length} uploaded · ${activeUploads} active${failed.length?` · ${failed.length} failed`:''}`;
}
function pump(){while(activeUploads<2){const job=uploadJobs.find(j=>j.state==='waiting'&&!j.cancelled);if(!job)break;job.state='uploading';activeUploads++;runUpload(job).finally(()=>{activeUploads--;renderUploads();pump();});}renderUploads();}
async function runUpload(job){
 try{
 let start;
 for(;;){if(job.cancelled)throw new Error('Cancelled');try{start=await api('/api/uploads/start/',{name:job.file.name,size:job.file.size,kind:job.kind,folder:job.folder});break;}catch(e){if(e.status!==429)throw e;job.message='Waiting for server slot';renderUploads();await new Promise(r=>setTimeout(r,2500));}}
 job.id=start.id;let offset=0;
 while(offset<job.file.size){if(job.cancelled)throw new Error('Cancelled');const part=job.file.slice(offset,offset+start.chunk_size);let result;
 for(let attempt=0;attempt<3;attempt++){try{result=await api(`/api/uploads/${job.id}/chunk/?offset=${offset}`,part,true);break;}catch(e){if(e.status===409&&Number.isFinite(e.data.offset)){result={offset:e.data.offset};break;}if(attempt===2)throw e;await new Promise(r=>setTimeout(r,1000));}}
 offset=result.offset;job.percent=Math.round(offset/job.file.size*100);job.message=`Uploading ${job.percent}%`;renderUploads();}
 if(job.cancelled)throw new Error('Cancelled');
 let finished;for(let attempt=0;attempt<3;attempt++){try{finished=await api(`/api/uploads/${job.id}/finish/`,{public:Boolean(job.public)});break;}catch(e){if(attempt===2)throw e;await new Promise(r=>setTimeout(r,1000));}}job.state='done';job.message=finished.status==='ready'?(finished.public?'Ready · posted on Home':'Ready · private'):'Uploaded · queued for processing';job.processed=finished.status==='ready';job.id=null;job.media=finished.id;
 }catch(e){if(job.id)await api(`/api/uploads/${job.id}/cancel/`).catch(()=>{});job.state=job.cancelled?'cancelled':'failed';job.message=e.message;}
}
init();
// Processing uses an independent server queue and survives closing this browser.
setInterval(async()=>{
 if(!$('#uploadQueue'))return;
 const pending=uploadJobs.filter(j=>j.state==='done'&&j.media&&!j.processed).slice(0,20);
 if(!pending.length)return;
 let changed=false;
 for(const job of pending){
  try{const r=await fetch(`/api/media/${job.media}/status/`);if(!r.ok)continue;const data=await r.json();const msg=data.status==='ready'?(data.public?'Ready · posted on Home':'Ready · private'):data.status==='failed'?'Processing failed · retry in My Library':`Uploaded · ${data.status}`;if(msg!==job.message){job.message=msg;changed=true;}if(['ready','failed'].includes(data.status)){job.processed=true;changed=true;}}catch{}
 }
 if(changed)renderUploads();
},6000);
