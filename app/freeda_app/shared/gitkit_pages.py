"""gitkit pages — split out of gitkit.py (see AGENTS.md 700-line rule)."""
from __future__ import annotations

import time

def now() -> int:
    return int(time.time())


# ---------------------------------------------------------------------------------- shared page fragments
GRAPH_CSS = r"""
.rf{flex:0 1 auto;max-width:92px;overflow:hidden;text-overflow:ellipsis;font-style:normal;font-size:10px;line-height:1;padding:2px 6px;border-radius:999px;border:1px solid var(--line);color:var(--dim);margin-right:4px;white-space:nowrap;font-family:var(--mono)}
.rf.h{color:#06101f;background:var(--acc);border-color:var(--acc)}
.rf.b{color:var(--acc);border-color:rgba(138,180,255,.4)}.rf.r{color:#c4b5fd;border-color:rgba(196,181,253,.35)}.rf.t{color:#fcd34d;border-color:rgba(252,211,77,.35)}
.gkw{position:relative}
.gkw svg{position:absolute;left:0;top:0;pointer-events:none;overflow:visible}
.gkw svg path{fill:none;stroke-width:1.5;stroke-linecap:round}
.gkr{display:flex;align-items:center;gap:7px;height:24px;cursor:pointer;white-space:nowrap;border-radius:6px;padding-right:6px;min-width:0}
.gkr:hover,.gkr.on{background:rgba(138,180,255,.09)}
.gkr{overflow:hidden}.gkr .sj{overflow:hidden;text-overflow:ellipsis;color:var(--text);min-width:64px;flex:1}
.gkr .sh{font:10px var(--mono);color:var(--faint)}.gkr .au{font-size:10px;color:var(--faint)}.gkr .ts{font-size:10px;color:var(--faint);min-width:22px;text-align:right}
"""

GRAPH_JS = r"""
const GK_COLORS=['#8ab4ff','#c4b5fd','#67e8f9','#86efac','#fcd34d','#f9a8d4','#fdba74','#a5b4fc'];
const gkColor=i=>GK_COLORS[i%GK_COLORS.length];
function gkLayout(commits){
 const rows=[];let lanes=[],max=1;
 for(const c of commits){
  const prev=lanes.slice(),mid=lanes.slice();
  let col=mid.indexOf(c.sha);
  if(col<0){col=mid.indexOf(null);if(col<0){col=mid.length;mid.push(null)}}
  const after=mid.slice(),merges=[];
  for(let i=0;i<after.length;i++){if(i!==col&&after[i]===c.sha){merges.push(i);after[i]=null}}
  after[col]=c.parents[0]||null;
  const links=[];
  if(c.parents[0])links.push({to:col,p:c.parents[0]});
  for(let k=1;k<c.parents.length;k++){const p=c.parents[k];let j=after.indexOf(p);
   if(j<0){j=after.indexOf(null);if(j<0){j=after.length;after.push(null)}after[j]=p}
   links.push({to:j,p})}
  while(after.length&&after[after.length-1]===null)after.pop();
  rows.push({c,col,before:prev,merges,links,after});
  lanes=after;max=Math.max(max,prev.length,after.length,col+1);
 }
 return{rows,max};
}
function gkSvg(L,o){
 o=o||{};const H=o.h||24,LW=o.lw||13,PAD=9,ML=o.maxLanes||7;
 const X=i=>PAD+Math.min(i,ML)*LW,W=PAD*2+Math.min(L.max-1,ML)*LW+4;
 const ln=(a,b,c,d,col)=>'<path d="M'+a+' '+b+'L'+c+' '+d+'" stroke="'+col+'"/>';
 const cv=(a,b,c,d,col,top)=>top?'<path d="M'+a+' '+b+'C'+a+' '+(b+H/2)+' '+c+' '+b+' '+c+' '+d+'" stroke="'+col+'"/>'
   :'<path d="M'+a+' '+b+'C'+a+' '+d+' '+c+' '+b+' '+c+' '+d+'" stroke="'+col+'"/>';
 let p='',d='';
 L.rows.forEach((r,k)=>{const y0=k*H,ym=y0+H/2,y1=y0+H,xc=X(r.col);
  r.before.forEach((s,i)=>{if(s==null)return;const x=X(i),col=gkColor(i);
   if(i===r.col&&s===r.c.sha)p+=ln(x,y0,x,ym,col);
   else if(r.merges.includes(i))p+=cv(x,y0,xc,ym,col,true);
   else p+=ln(x,y0,x,y1,col)});
  r.links.forEach(lk=>{const x=X(lk.to),col=gkColor(lk.to);p+=lk.to===r.col?ln(xc,ym,x,y1,col):cv(xc,ym,x,y1,col,false)});
  const col=gkColor(r.col),isHead=(r.c.refs||[]).some(f=>f.head),merge=r.c.parents.length>1;
  if(isHead)d+='<circle cx="'+xc+'" cy="'+ym+'" r="7" fill="none" stroke="'+col+'" stroke-opacity=".45"/>';
  d+='<circle cx="'+xc+'" cy="'+ym+'" r="4" fill="'+(merge?'#08101f':col)+'" stroke="'+(merge?col:'#08101f')+'" stroke-width="'+(merge?1.6:1.5)+'"/>';
 });
 return{svg:'<svg width="'+W+'" height="'+L.rows.length*H+'">'+p+d+'</svg>',w:W};
}
function gkRel(ts){if(!ts)return'';const s=Math.max(0,Date.now()/1000-ts);
 if(s<60)return'now';if(s<3600)return Math.floor(s/60)+'m';if(s<86400)return Math.floor(s/3600)+'h';
 if(s<604800)return Math.floor(s/86400)+'d';if(s<2592000)return Math.floor(s/604800)+'w';
 if(s<31536000)return Math.floor(s/2592000)+'mo';return Math.floor(s/31536000)+'y'}
function gkRefs(refs,esc,max){const all=(refs||[]).filter(f=>f.kind!=='head'),m=max||2;
 return all.slice(0,m).map(f=>'<i class="rf '+(f.head?'h':f.kind==='remote'?'r':f.kind==='tag'?'t':'b')+'" title="'+esc(f.name)+'">'+esc(f.name)+'</i>').join('')+(all.length>m?'<i class="rf" title="'+esc(all.slice(m).map(f=>f.name).join(', '))+'">+'+(all.length-m)+'</i>':'')}
function gkGraphHTML(commits,esc,o){
 o=o||{};const L=gkLayout(commits),g=gkSvg(L,o),H=o.h||24;
 return'<div class="gkw" style="min-height:'+commits.length*H+'px">'+g.svg+commits.map((c,i)=>
  '<div class="gkr" data-sha="'+c.sha+'" style="padding-left:'+(g.w+6)+'px">'+gkRefs(c.refs,esc,o.maxRefs)+'<span class="sj">'+esc(c.subject)+'</span>'+(o.sha===false?'':'<span class="sh">'+c.short+'</span>')
  +(o.author?'<span class="au">'+esc((c.author||'').split(' ')[0])+'</span>':'')+'<span class="ts">'+gkRel(c.ts)+'</span></div>').join('')+'</div>';
}
"""


PANEL_CSS = r"""
.gs{font:10px var(--mono);width:14px;text-align:center;flex:none;color:var(--dim)}
.gs.M{color:#fcd34d}.gs.A{color:#86efac}.gs.D{color:#f87171}.gs.R,.gs.C,.gs.T{color:#c4b5fd}.gs.U{color:#67e8f9}.gs.X{color:#f87171}
.gdot{width:6px;height:6px;border-radius:50%;background:#fcd34d;flex:none;margin-left:4px}
.gtag{font:10px var(--mono);padding:1px 6px;border-radius:999px;border:1px solid var(--line);color:var(--dim);margin-left:4px;white-space:nowrap}
.gtag.on{color:var(--acc);border-color:rgba(138,180,255,.4)}.gtag.bad{color:#fca5a5;border-color:rgba(248,113,113,.4)}
.gempty{padding:14px 10px;color:var(--faint);font-size:11.5px;line-height:1.6}
.gb{padding:3px 10px;border-radius:999px;border:1px solid var(--line);color:var(--dim);font-size:11px;white-space:nowrap;cursor:pointer;background:none}
.gb:hover{color:var(--text);border-color:var(--hi);background:rgba(138,180,255,.1)}
.gb.pri{color:#06101f;background:var(--acc);border-color:var(--acc)}.gb.pri:hover{filter:brightness(1.1)}
.gb.ai{color:#c4b5fd;border-color:rgba(196,181,253,.35)}.gb.ai:hover{background:rgba(196,181,253,.12);border-color:rgba(196,181,253,.6)}
.gb[disabled]{opacity:.45;pointer-events:none}
.gdf{margin:0;font:11.5px/1.6 var(--mono);color:#cfdcff;overflow:auto;-webkit-user-select:text;user-select:text}
.gdf span{display:block;padding:0 12px;white-space:pre}
.gdf .a{color:#86efac;background:rgba(134,239,172,.07)}.gdf .d{color:#fca5a5;background:rgba(248,113,113,.07)}.gdf .h{color:#c4b5fd;background:rgba(196,181,253,.06)}.gdf .m{color:var(--faint)}
.gbh{margin:10px 8px 3px;font-size:11px;color:var(--faint)}
.gbt{position:relative}
.gbt::before{content:'';position:absolute;left:12px;top:8px;bottom:8px;width:1px;background:linear-gradient(rgba(90,140,230,.35),rgba(90,140,230,.06))}
.gbi{position:relative;display:flex;align-items:center;gap:7px;height:26px;padding:0 8px 0 30px;border-radius:7px;cursor:pointer;white-space:nowrap;min-width:0}
.gbi:hover{background:rgba(138,180,255,.09)}
.gbi .dt{position:absolute;left:8px;top:8px;width:9px;height:9px;border-radius:50%;border:1.5px solid #6a80b8;background:#08101f}
.gbi.rem .dt{border-style:dashed}
.gbi.cur .dt{background:var(--acc);border-color:var(--acc);box-shadow:0 0 0 3px rgba(138,180,255,.18)}
.gbi .bn{overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1;color:var(--text)}.gbi.rem .bn{color:var(--dim)}
.gbi .bt{font:10px var(--mono);color:var(--faint)}.gbi .bt.up{color:#86efac}.gbi .bt.dn{color:#fcd34d}.gbi .bt.gone{color:#fca5a5}
.gbi .ts{font-size:10px;color:var(--faint);min-width:22px;text-align:right}
.gwt{display:flex;align-items:center;gap:6px;height:26px;padding:0 8px;border-radius:7px;cursor:pointer;white-space:nowrap;min-width:0;font-size:12px}
.gwt:hover{background:rgba(138,180,255,.09)}
.gwg{font:12px var(--mono);color:#4a5b86;white-space:pre;flex:none}.gwt.cur .gwg{color:var(--acc)}
.gwn{color:var(--text);overflow:hidden;text-overflow:ellipsis;min-width:0}
.gwb{font:11px var(--mono);color:var(--dim);overflow:hidden;text-overflow:ellipsis;min-width:0}
.aic{margin:8px 10px;border:1px solid rgba(196,181,253,.3);border-radius:10px;background:rgba(196,181,253,.05)}
.aih{display:flex;align-items:center;gap:4px;padding:5px 6px 5px 10px;border-bottom:1px solid rgba(196,181,253,.18);font-size:11px;color:#c4b5fd}
.aih span{flex:1}.aih button{padding:1px 7px;border-radius:6px;color:var(--dim);font-size:11px}.aih button:hover{color:var(--text);background:rgba(138,180,255,.12)}
.aib{padding:8px 10px;font-size:11.5px;line-height:1.55;color:var(--text);max-height:260px;overflow:auto;-webkit-user-select:text;user-select:text;white-space:pre-wrap}
.aib code{font:11px var(--mono);background:rgba(0,0,0,.3);border:1px solid var(--line);border-radius:5px;padding:0 4px;color:#9fd3ff}
.cks{display:inline-flex;align-items:center;gap:2px;vertical-align:middle}
.ck{display:inline-block;width:6px;height:6px;border-radius:50%}.ck.p{background:#86efac}.ck.f{background:#f87171}.ck.q{background:#fcd34d}
.cks small{font:9px var(--mono);color:var(--faint);margin-left:2px}
.fs{display:inline-flex;gap:5px;font:10.5px var(--mono)}.fs .a{color:#86efac}.fs .d{color:#fca5a5}
.gsec{display:flex;align-items:center;gap:6px;margin:10px 6px 3px;font-size:11px;color:var(--faint)}
.gsec b{font-weight:500;color:var(--dim)}.gsec .sp{flex:1}.gsec button{color:var(--dim);font-size:10.5px;padding:1px 6px;border-radius:6px}.gsec button:hover{color:var(--text);background:rgba(138,180,255,.1)}
.gf{display:flex;align-items:center;gap:6px;height:24px;padding:0 4px 0 6px;border-radius:7px;cursor:pointer;font-size:12px;min-width:0}
.gf:hover{background:rgba(138,180,255,.09)}
.gf .gn{color:var(--text);flex:none;max-width:62%;overflow:hidden;text-overflow:ellipsis}.gf .gp{color:var(--faint);font-size:10.5px;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1}
.gf .ga{display:none;margin-left:auto}.gf:hover .ga{display:flex}.gf .fs{margin-left:auto}
.gf .ga button{width:20px;height:20px;border-radius:6px;color:var(--dim);font-size:13px;line-height:1}.gf .ga button:hover{color:var(--text);background:rgba(138,180,255,.2)}
.gca{display:flex;align-items:center;gap:6px;margin-top:7px;flex-wrap:wrap}.gca .sp{flex:1}
.gb.wide{display:block;width:100%;margin-top:8px;padding:6px 10px;text-align:center;font-size:12px}
.gcd{margin:6px 4px 8px;border:1px solid var(--line);border-radius:10px;background:var(--card);padding-bottom:4px}
.gch{display:flex;align-items:center;gap:8px;padding:6px 6px 2px 10px;font-size:11px;color:var(--dim)}.gch b{font:11px var(--mono);color:var(--acc);font-weight:400}.gch span{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gcm{padding:2px 10px 8px;font-size:12px;line-height:1.5;white-space:pre-wrap;color:var(--text);-webkit-user-select:text;user-select:text}
.gcd .gca{padding:4px 8px 4px;margin-top:2px}
"""

PANEL_JS = r"""
const GKON=true;
function gkE(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function gkDiffHTML(text){return String(text||'').split('\n').map(l=>{let c='';
 if(l.startsWith('+++')||l.startsWith('---')||/^(diff |index |new file|deleted file|similarity|rename |old mode|new mode|Binary)/.test(l))c='m';
 else if(l[0]==='+')c='a';else if(l[0]==='-')c='d';else if(l.startsWith('@@'))c='h';
 return'<span class="'+c+'">'+gkE(l===''?' ':l)+'</span>'}).join('')}
function gkNice(t){t=String(t||'');
 if(/Author identity unknown|unable to auto-detect email/i.test(t))return'Git does not know your name yet. Run: git config --global user.name "Your Name" and git config --global user.email you@example.com';
 const m=t.match(/already (?:used by|checked out at) worktree at '([^']+)'/i)||t.match(/is already checked out at '([^']+)'/i);
 if(m)return'That branch is open in another worktree ('+m[1].split('/').pop()+'). Open that worktree from the Worktrees tab instead.';
 if(/would be overwritten|local changes/i.test(t))return'You have changes that would be overwritten. Commit or stage them first, then switch.';
 if(/nothing to commit|no changes added/i.test(t))return'There is nothing to commit.';
 if(/index\.lock/i.test(t))return'Another git command is running. Try again in a moment.';
 if(/Could not resolve host|unable to access|Network is unreachable/i.test(t))return'Could not reach the remote. Check your connection.';
 return(t.split('\n').filter(Boolean)[0]||'Something went wrong').slice(0,200)}
function gkLetter(f){if(f.conflict)return'X';if(f.untracked)return'U';const y=f.y&&f.y!=='.'?f.y:f.x;return y&&y!=='.'?y:'M'}
function gkAIHTML(t){return gkE(t).replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>').replace(/`([^`\n]+)`/g,'<code>$1</code>')}
function gkChecks(c){if(!c||!c.total)return'';const n=Math.min(c.total,8);let p=c.pass,f=c.fail,q=c.pending,h='';
 for(let i=0;i<n;i++){let k;if(f>0){k='f';f--}else if(q>0){k='q';q--}else{k='p';p--}h+='<i class="ck '+k+'"></i>'}
 return'<span class="cks" title="'+c.pass+' passing, '+c.fail+' failing, '+c.pending+' pending">'+h+(c.total>8?'<small>+'+(c.total-8)+'</small>':'')+'</span>'}
function gkBranchesHTML(b,o){o=o||{};
 const row=(x,remote)=>'<div class="gbi'+(x.current?' cur':'')+(remote?' rem':'')+'" data-b="'+gkE(x.name)+'" data-remote="'+(remote?1:0)+'" title="'+gkE(x.subject||'')+'"><i class="dt"></i><span class="bn">'+gkE(x.name)+'</span>'
  +(x.ahead?'<span class="bt up">↑'+x.ahead+'</span>':'')+(x.behind?'<span class="bt dn">↓'+x.behind+'</span>':'')+(x.gone?'<span class="bt gone">gone</span>':'')+'<span class="ts">'+gkRel(x.ts)+'</span></div>';
 let h='<div class="gbh">Local</div><div class="gbt">'+((b.local||[]).map(x=>row(x,false)).join('')||'<div class="gempty">No branches yet</div>')+'</div>';
 if(b.remote&&b.remote.length&&o.remote!==false)h+='<div class="gbh">Remote</div><div class="gbt">'+b.remote.slice(0,o.max||40).map(x=>row(x,true)).join('')+'</div>';
 return h}
function gkWorktreesHTML(w){const items=(w&&w.worktrees)||[];if(!items.length)return'<div class="gempty">No worktrees</div>';
 const line=(x,pre,glyph)=>'<div class="gwt'+(x.current?' cur':'')+'" data-path="'+gkE(x.path)+'" title="'+gkE(x.path)+'"><span class="gwg">'+pre+glyph+'</span><span class="gwn">'+gkE(x.path.split('/').filter(Boolean).pop()||x.path)+'</span><span class="gwb">'+gkE(x.detached?'detached @ '+x.head:(x.branch||'(none)'))+'</span>'
  +(x.dirty?'<i class="gdot" title="Has uncommitted changes"></i>':'')+(x.freeda?'<span class="gtag">freeda</span>':'')+(x.locked?'<span class="gtag">locked</span>':'')+(x.prunable?'<span class="gtag bad">missing</span>':'')+(x.current?'<span class="gtag on">here</span>':'')+'</div>';
 const main=items[0],rest=items.slice(1);let h=line(main,'','◉ ');rest.forEach((x,i)=>{h+=line(x,i===rest.length-1?'└─ ':'├─ ','○ ')});return h}
"""
