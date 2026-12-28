(function(){
var stem=function(p){return (p.split('#')[0].split('/').pop()||'index').replace(/\.html$/,'')};
var here=stem(location.pathname); if(here==='phone')here='ihsan_phone_app';
var get=function(k){try{return sessionStorage.getItem(k)}catch(e){return null}},set=function(k,v){try{sessionStorage.setItem(k,v)}catch(e){}};
if(here==='ihsan_phone_app'){set('ihsan-home','/phone');set('ihsan-ceo','1');return}
if(here==='index'){set('ihsan-home','/');set('ihsan-ceo','1')}else if(here!=='ihsan_board_portal'&&here!=='demos')set('ihsan-ceo','1');
var home=get('ihsan-home')||'/',portal=here==='ihsan_board_portal';
/* The board portal is the members' view: only show the way back to someone who came from the CEO workspace */
if(portal&&!get('ihsan-ceo'))return;
var IA='ihsan_investment_analyst_pages.html',CS='ihsan_chief_of_staff_pages.html',EA='ihsan_executive_assistant_pages.html';
var P=[['Home',home],['Needs you','/#needs'],['Activity log','/#log'],['Files and documents','/#files'],
['Investments: tasks',IA+'#tasks'],['Projects in pipeline',IA+'#pipeline'],['Performance and impact',IA+'#performance'],['Capital raising',IA+'#cr'],
['Governance: tasks',CS+'#main'],['Compliance',CS+'#3'],['Board and committees',CS+'#8'],['People and HR',CS+'#34'],
['My office: tasks',EA+'#tasks'],['Calendar',EA+'#cal-week'],['Meetings and minutes',EA+'#mm-upcoming'],['Email',EA+'#em-needs'],['Commitments and follow-ups',EA+'#commitments'],['Travel and expenses',EA+'#tr-trips'],
['Record a meeting','ihsan_recording_meetings.html#s2'],['Board portal','ihsan_board_portal.html'],['Settings','ihsan_settings_page.html'],['All demos','demos.html']];
/* Repair menu items that led nowhere or to a placeholder */
var FIX={'#gov':CS,'#office':EA,'#files':'/#files','#log':'/#log','#needs':'/#needs','#dashboard':home};
document.addEventListener('click',function(e){var a=e.target.closest('a[href^="#"]');if(!a||here==='index'||portal)return;
 var h=a.getAttribute('href'),to=FIX[h];
 if(h==='#x')to=/Investments/.test(a.textContent)?IA:EA;
 if(to){e.preventDefault();e.stopPropagation();location.href=to}},true);
var css=document.createElement('style');
css.textContent='#igo{position:fixed;right:14px;bottom:calc(14px + env(safe-area-inset-bottom));z-index:50;background:#111827;color:#fff;border:2px solid #fff;border-radius:99px;padding:11px 18px;font:600 14px Inter,system-ui,sans-serif;box-shadow:0 4px 16px #0004;cursor:pointer}@media(max-width:760px){body.ibar #igo{bottom:calc(88px + env(safe-area-inset-bottom))}}#ipal{border:0;border-radius:14px;padding:14px;width:min(420px,94vw);max-height:80vh;box-shadow:0 20px 60px #0006;font:14px/1.4 Inter,system-ui,sans-serif;color:#111827;background:#fff}#ipal::backdrop{background:#11182780}#ipal input{width:100%;box-sizing:border-box;padding:12px;border:1px solid #cfd6e2;border-radius:9px;font:inherit}#ipal .r{display:flex;gap:8px;margin-bottom:8px}#ipal .r button{flex:1;padding:9px;border:1px solid #cfd6e2;background:#fff;color:#111827;border-radius:8px;font:600 13px Inter,system-ui,sans-serif;cursor:pointer}#ipal a{display:block;padding:10px;border-radius:8px;color:#111827;text-decoration:none;font-weight:500}#ipal a:hover,#ipal a:focus{background:#eef0f4}#ipal a[aria-current]{background:#e4eefa;font-weight:700}';
document.head.appendChild(css);
if(document.querySelector('nav.bar'))document.body.classList.add('ibar');
var b=document.createElement('button');b.id='igo';b.type='button';b.textContent=portal?'Back to workspace':'Go to…';
document.body.appendChild(b);
if(portal){b.onclick=function(){location.href=home};return}
var d=document.createElement('dialog');d.id='ipal';d.setAttribute('aria-label','Go to a page');
d.innerHTML='<div class="r"><button type="button" data-h>Home</button><button type="button" data-b>Back</button><button type="button" data-c>Close</button></div><input type="search" placeholder="Type a page name" aria-label="Find a page"><div></div>';
document.body.appendChild(d);
var q=d.querySelector('input'),list=d.lastChild;
function draw(){var t=q.value.toLowerCase();list.textContent='';P.forEach(function(p){if(p[0].toLowerCase().indexOf(t)<0)return;var a=document.createElement('a');a.href=p[1];a.textContent=p[0];
 var u=new URL(p[1],location.href);if(stem(u.pathname)===here&&(u.hash===location.hash))a.setAttribute('aria-current','page');list.appendChild(a)});
 if(!list.children.length)list.textContent='No page by that name.'}
function open(){q.value='';draw();d.showModal();if(matchMedia('(pointer:fine)').matches)q.focus()}
b.onclick=open;q.oninput=draw;
q.onkeydown=function(e){var a=list.querySelector('a');if(e.key==='Enter'&&a)a.click()};
d.addEventListener('click',function(e){e.stopPropagation();var t=e.target;if(t===d||t.hasAttribute('data-c')||t.closest('a'))d.close();if(t.hasAttribute('data-h'))location.href=home;if(t.hasAttribute('data-b'))history.back()});
document.addEventListener('keydown',function(e){if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();d.open?d.close():open()}});
})();
