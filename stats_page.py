"""Builds the frown stats page: one local HTML file, rebuilt from the log each time it's opened."""
import json
from datetime import date, datetime, timedelta


def build(episodes, photos, watch, out, reliable_from=""):
    """Days before reliable_from (YYYY-MM-DD) are drawn paler, as logged by an earlier version.

    episodes: [(start, end, seconds)], photos: {datetime: Path}, watch: {"since", "hours": {"YYYY-MM-DDTHH": s}}"""
    since = watch.get("since")
    days = {}
    today = date.today()
    first = min([s.date() for s, _, _ in episodes] + [today])
    d = max(first, today - timedelta(days=89))
    while d <= today:
        days[d.isoformat()] = {"date": d.isoformat(), "eps": [], "watched": 0, "tracked": 0}
        d += timedelta(days=1)
    for start, end, secs in episodes:
        day = days.get(start.date().isoformat())
        if day is None:
            continue
        photo = next((p.as_uri() for t, p in photos.items() if start <= t <= end), None)
        day["eps"].append({"t": f"{start:%H:%M}", "h": start.hour, "s": secs, "photo": photo})
        if since and start.isoformat() >= since:
            day["tracked"] += 1
    for hour, secs in watch.get("hours", {}).items():
        if hour[:10] in days:
            days[hour[:10]]["watched"] += secs
    data = {"days": list(days.values()), "reliableFrom": reliable_from,
            "built": f"{datetime.now():%H:%M}"}
    payload = json.dumps(data).replace("</", "<\\/")
    out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
    return out


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Frown stats</title>
<style>
:root{color-scheme:light;--page:#f6f6f5;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e6e6e4;--bar:#257de0;--old:#9dc8f7}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#111;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--bar:#338ced;--old:#1757ac}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.45 -apple-system,BlinkMacSystemFont,sans-serif}
main{max-width:920px;margin:0 auto;padding:32px 20px 56px}
h1{font-size:24px;margin:0}h2{font-size:16px;margin:0}
.sub{color:var(--ink2);margin:2px 0 0;font-size:13px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:20px 0 12px}
.card{background:var(--surface);border-radius:10px;padding:16px 18px}
.card+.card{margin-top:12px}.tiles .card{margin:0}
.tile .v{font-size:30px;font-weight:600;line-height:1.25}.tile .l,.tile .n{color:var(--ink2);font-size:13px}
svg{display:block;width:100%;height:auto;margin-top:12px;overflow:visible}
svg text{fill:var(--ink2);font-size:12px}svg text.val{fill:var(--ink);font-weight:600}
.hit{fill:transparent;cursor:default}.hit.pick{cursor:pointer}.hit:focus-visible{outline:2px solid var(--bar)}
.legend{display:flex;flex-wrap:wrap;gap:16px;color:var(--ink2);font-size:13px;margin-top:8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--surface);border-radius:6px;padding:7px 10px;font-size:13px;white-space:pre-line;display:none;z-index:2}
.photos{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin-top:12px}
.photos a{color:var(--ink2);text-decoration:none;font-size:13px}
.photos img{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:6px;display:block;margin-bottom:4px}
details{margin-top:12px}summary{cursor:pointer;color:var(--ink2);font-size:13px}
table{border-collapse:collapse;width:100%;margin-top:8px;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:6px 8px;border-bottom:1px solid var(--grid);font-size:13px}th:first-child,td:first-child{text-align:left}th{color:var(--ink2);font-weight:500}
</style></head><body><main>
<h1>Frown stats</h1><p class="sub" id="built"></p>
<div class="tiles" id="tiles"></div>
<section class="card"><h2>Frowns per day</h2><p class="sub">Frowns held for 5 seconds or more, last 14 days. Click a day to see it below.</p>
<div id="daily"></div><div class="legend" id="legend"></div>
<details><summary>Show as a table</summary><div id="table"></div></details></section>
<section class="card"><h2 id="hourTitle"></h2><p class="sub">Frowns by hour of the day</p><div id="hourly"></div></section>
<section class="card"><h2 id="photoTitle"></h2><p class="sub">To remove a wrong one, use Not a frown in the preview window, then open stats again.</p><div class="photos" id="photos"></div></section>
</main><div id="tip" role="status"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);
const parse=s=>new Date(s+'T12:00:00'),fmt=(s,o)=>parse(s).toLocaleDateString('en-NZ',o);
const dur=s=>s<60?Math.round(s)+' s':Math.floor(s/60)+' min '+Math.round(s%60)+' s';
const total=d=>d.eps.reduce((a,e)=>a+e.s,0),plural=(n,w)=>n+' '+w+(n===1?'':'s');
const today=D.days[D.days.length-1],isOld=d=>d.date<D.reliableFrom;
const rate=d=>d.watched>=1800?d.tracked/(d.watched/3600):null;
const hrs=s=>(s/3600).toFixed(1)+' h';
const last=[];for(let i=13;i>=0;i--){const x=parse(today.date);x.setDate(x.getDate()-i);
  const k=x.getFullYear()+'-'+String(x.getMonth()+1).padStart(2,'0')+'-'+String(x.getDate()).padStart(2,'0');
  last.push(D.days.find(d=>d.date===k)||{date:k,eps:[],watched:0,tracked:0,none:true})}
let sel=today;
$('built').textContent=fmt(today.date,{weekday:'long',day:'numeric',month:'long'})+', updated '+D.built;

function tiles(){
  const r=rate(today),longest=today.eps.reduce((a,e)=>e.s>(a?a.s:0)?e:a,null);
  const prev=[...D.days].reverse().find(d=>d!==today&&!isOld(d)&&rate(d)!==null);
  const T=[['Frowns today',today.eps.length,''],
    ['Time spent frowning',dur(total(today)),'today'],
    ['Longest frown',longest?dur(longest.s):'None',longest?'at '+longest.t:''],
    ['Frowns per hour',r===null?'Not yet':r.toFixed(1),r===null?'Needs 30 min of watching':(prev?rate(prev).toFixed(1)+' on '+fmt(prev.date,{weekday:'short',day:'numeric',month:'short'}):'over '+hrs(today.watched)+' watched')]];
  $('tiles').innerHTML=T.map(t=>`<div class="card tile"><div class="l">${t[0]}</div><div class="v">${t[1]}</div><div class="n">${t[2]||'&nbsp;'}</div></div>`).join('');
}
function bars(el,items,opt){
  const W=860,H=210,L=30,B=26,T=20,pw=W-L,ph=H-B-T,max=Math.max(...items.map(i=>i.n));
  const step=max<=4?1:max<=10?2:max<=20?5:max<=50?10:Math.ceil(max/50)*10,top=Math.max(step,Math.ceil(max/step)*step);
  const y=v=>T+ph-v/top*ph,slot=pw/items.length,bw=Math.min(24,slot-2);let s='';
  for(let v=0;v<=top;v+=step)s+=`<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${L-8}" y="${y(v)+4}" text-anchor="end">${v}</text>`;
  const best=items.findIndex(i=>i.n===max&&max>0);
  items.forEach((it,i)=>{const cx=L+slot*(i+.5),x=cx-bw/2,yy=y(it.n),r=Math.min(4,T+ph-yy);
    if(it.n)s+=`<path d="M${x} ${T+ph}V${yy+r}q0 ${-r} ${r} ${-r}h${bw-2*r}q${r} 0 ${r} ${r}V${T+ph}z" fill="${it.color}"/>`;
    if(it.n&&(i===best||it.selected))s+=`<text class="val" x="${cx}" y="${yy-6}" text-anchor="middle">${it.n}</text>`;
    if(it.label)s+=`<text x="${cx}" y="${H-8}" text-anchor="middle"${it.selected?' class="val"':''}>${it.label}</text>`;
    s+=`<rect class="hit${opt.pick&&!it.none?' pick':''}" data-i="${i}" x="${cx-slot/2}" y="${T}" width="${slot}" height="${H-T}" tabindex="0" role="${opt.pick&&!it.none?'button':'img'}" aria-label="${it.tip.replace(/\n/g,', ')}"/>`});
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}">${s}</svg>`;
  el.querySelectorAll('.hit').forEach(h=>{const it=items[+h.dataset.i],tip=$('tip');
    const show=()=>{const b=h.getBoundingClientRect();tip.textContent=it.tip;tip.style.display='block';
      const w=tip.offsetWidth;tip.style.left=Math.max(8,Math.min(innerWidth-w-8,b.left+b.width/2-w/2))+'px';tip.style.top=Math.max(8,b.top-tip.offsetHeight-4)+'px'};
    h.onmouseenter=h.onfocus=show;h.onmouseleave=h.onblur=()=>tip.style.display='none';
    if(opt.pick&&!it.none){h.onclick=()=>{tip.style.display='none';opt.pick(+h.dataset.i)};h.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();h.onclick()}}}});
}
function draw(){
  bars($('daily'),last.map(d=>({n:d.eps.length,none:d.none,selected:d.date===sel.date,color:isOld(d)?'var(--old)':'var(--bar)',label:fmt(d.date,{day:'numeric',month:'short'}),
    tip:fmt(d.date,{weekday:'short',day:'numeric',month:'short'})+'\n'+(d.none?'No data':plural(d.eps.length,'frown')+', '+dur(total(d))+(rate(d)!==null?'\n'+rate(d).toFixed(1)+' per hour':'')+(isOld(d)?'\nEarlier detector':''))})),{pick:i=>{sel=last[i];draw()}});
  $('legend').innerHTML=last.some(d=>!d.none&&isOld(d))?'<span><i style="background:var(--bar)"></i>Current detector</span><span><i style="background:var(--old)"></i>Earlier detector, not comparable</span>':'';
  const name=sel===today?'Today':fmt(sel.date,{weekday:'long',day:'numeric',month:'long'});
  const hs=sel.eps.map(e=>e.h),lo=Math.min(7,...hs),hi=Math.max(22,...hs),items=[];
  const hl=h=>(h%12||12)+(h<12?' am':' pm');
  for(let h=lo;h<=hi;h++){const e=sel.eps.filter(e=>e.h===h);items.push({n:e.length,color:isOld(sel)?'var(--old)':'var(--bar)',label:hl(h),tip:hl(h)+' to '+hl((h+1)%24)+'\n'+plural(e.length,'frown')+(e.length?', '+dur(e.reduce((a,x)=>a+x.s,0)):'')})}
  $('hourTitle').textContent=name;bars($('hourly'),items,{});
  const ph=sel.eps.filter(e=>e.photo).reverse();
  $('photoTitle').textContent=name+': '+plural(ph.length,'photo');
  $('photos').innerHTML=ph.map(e=>`<a href="${e.photo}" target="_blank"><img loading="lazy" src="${e.photo}" alt="Frown caught at ${e.t}">${e.t}, ${dur(e.s)}</a>`).join('');
}
$('table').innerHTML='<table><tr><th>Day</th><th>Frowns</th><th>Time frowning</th><th>Time watched</th><th>Per hour</th></tr>'+[...D.days].reverse().map(d=>`<tr><td>${fmt(d.date,{weekday:'short',day:'numeric',month:'short'})}${isOld(d)?' (earlier detector)':''}</td><td>${d.eps.length}</td><td>${dur(total(d))}</td><td>${d.watched?hrs(d.watched):'Not recorded'}</td><td>${rate(d)===null?'':rate(d).toFixed(1)}</td></tr>`).join('')+'</table>';
tiles();draw();
</script></body></html>
"""
