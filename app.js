'use strict';
const $ = id => document.getElementById(id);
let rows = [], filtered = [], page = 0, controller, token, sessionKey = '', scannedChannel = '', complete = false;
const pageSize = 100;
const configReady = fetch('/config').then(r => r.json()).then(c => {token=c.token;if(c.hasKey)$('key').placeholder='Using YOUTUBE_API_KEY from environment';}).catch(()=>{$('status').textContent='Cannot connect to the local app. Restart the launcher.';});
function render(){
 const q=$('query').value.toLocaleLowerCase(), kind=$('kind').value, from=$('from').value, to=$('to').value, min=$('minViews').value;
 filtered=rows.filter(r=>(!q||`${r.title} ${r.description} ${r.video_id}`.toLocaleLowerCase().includes(q))&&(!kind||r.type===kind)&&(!from||r.published_at.slice(0,10)>=from)&&(!to||(r.published_at&&r.published_at.slice(0,10)<=to))&&(min===''||(r.views!==null&&r.views>=Number(min))));
 const sort=$('sort').value;
 filtered.sort((a,b)=>sort==='title'?a.title.localeCompare(b.title):sort==='views'?(b.views??-1)-(a.views??-1):sort==='old'?a.published_at.localeCompare(b.published_at):b.published_at.localeCompare(a.published_at));
 page=Math.max(0,Math.min(page,Math.ceil(filtered.length/pageSize)-1));
 const body=$('results');body.replaceChildren();
 for(const r of filtered.slice(page*pageSize,(page+1)*pageSize)){
  const tr=document.createElement('tr'), title=document.createElement('td'), a=document.createElement('a'), small=document.createElement('small');
  a.href=r.url;a.target='_blank';a.rel='noopener';a.textContent=r.title||'(Untitled)';small.textContent=r.url;title.append(a,small);tr.append(title);
  for(const value of [r.published_at.slice(0,10)||'—',r.views===null?'—':r.views.toLocaleString(),r.type,r.duration_seconds===null?'—':`${Math.floor(r.duration_seconds/60)}:${String(r.duration_seconds%60).padStart(2,'0')}`]){const td=document.createElement('td');td.textContent=value;tr.append(td);}body.append(tr);
 }
 $('count').textContent=`${filtered.length.toLocaleString()} of ${rows.length.toLocaleString()} videos${complete?'':' • partial / not scanned'}`;
 $('empty').hidden=filtered.length>0;$('empty').textContent=rows.length?'No videos match these filters.':'No videos loaded.';
 $('export').disabled=!filtered.length;$('prev').disabled=page===0;$('next').disabled=(page+1)*pageSize>=filtered.length;$('page').textContent=`Page ${page+1} of ${Math.max(1,Math.ceil(filtered.length/pageSize))}`;
}
for(const id of ['query','kind','from','to','minViews','sort'])$(id).addEventListener('input',()=>{page=0;render();});
$('prev').onclick=()=>{page--;render();};$('next').onclick=()=>{page++;render();};
$('cancel').onclick=()=>controller?.abort();
$('scanForm').onsubmit=async event=>{
 event.preventDefault();await configReady;if(!token)return;
 const scanChannel=$('channel').value, scanMode=$('mode').value;scannedChannel='';$('watchAdd').disabled=true;
 rows=[];complete=false;page=0;render();$('channelTitle').textContent='Your inventory';
 sessionKey=$('key').value.trim()||sessionKey;controller=new AbortController();$('scan').disabled=true;$('cancel').disabled=false;$('status').textContent='Resolving channel…';
 try{
  const response=await fetch('/scan',{method:'POST',headers:{'Content-Type':'application/json','X-Inventory-Token':token},body:JSON.stringify({channel:scanChannel,key:sessionKey,mode:scanMode}),signal:controller.signal});
  $('key').value='';if(sessionKey)$('key').placeholder='Using key entered this session';
  if(!response.ok){const err=await response.json();throw Error(err.error||'Local request rejected. Restart the app.');}
  const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
  while(true){const {value,done}=await reader.read();buffer+=decoder.decode(value,{stream:!done});let newline;
   while((newline=buffer.indexOf('\n'))>=0){const line=buffer.slice(0,newline);buffer=buffer.slice(newline+1);if(!line)continue;const data=JSON.parse(line);
    if(data.event==='progress')$('status').textContent=data.message;
    if(data.event==='channel')$('channelTitle').textContent=data.title;
    if(data.event==='batch'){rows.push(...data.rows);$('status').textContent=`Scanning… ${data.count} public videos loaded; ${data.unavailable} unavailable or non-public entries skipped.`;render();}
    if(data.event==='done'){complete=true;if(scanMode==='nokey'){scannedChannel=scanChannel;$('watchAdd').disabled=!rows.length;}$('status').textContent=`Scan complete: ${data.count} public videos; ${data.unavailable} unavailable or non-public entries skipped. Snapshot: ${new Date(data.collected_at).toLocaleString()}.${scanMode==='nokey'?' No-key mode: dates/views may be unknown; skipped entries are not countable.':''}`;render();}
    if(data.event==='error')throw Error(data.message);
   }if(done)break;
  }
  if(!complete)throw Error('Connection ended before the scan finished.');
 }catch(error){complete=false;$('status').textContent=(error.name==='AbortError'?'Scan stopped.':error.message)+' Results are partial; you can export them or start a new scan.';render();}
 finally{$('scan').disabled=false;$('cancel').disabled=true;controller=null;}
};
function csvCell(value){let text=value==null?'':String(value);if(/^[\s]*[=+@-]/.test(text)||/^[\t\r\n]/.test(text))text="'"+text;return '"'+text.replaceAll('"','""')+'"';}
$('export').onclick=()=>{
 const fields=['title','url','published_at','views','type','duration_seconds','video_id','description','collected_at'];
 const content='\uFEFF'+[fields,...filtered.map(r=>fields.map(f=>r[f]))].map(row=>row.map(csvCell).join(',')).join('\r\n');
 const url=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download=`youtube-inventory-${complete?'complete':'partial'}-${new Date().toISOString().slice(0,10)}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};

$('mode').onchange=()=>{$('keyLabel').hidden=$('mode').value!=='api';};
async function action(path, body={}){
 await configReady;
 const result=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Inventory-Token':token},body:JSON.stringify(body)});
 const data=await result.json();if(!result.ok)throw Error(data.error||'Request failed');return data;
}
let knownAlerts=null;
async function refreshWatches(){
 try{
  const response=await fetch('/watch');if(!response.ok)throw Error('Cannot read watchlists.');const state=await response.json();
  $('watches').replaceChildren();
  for(const [url,c] of Object.entries(state.channels)){
   const card=document.createElement('article'),title=document.createElement('strong'),info=document.createElement('p'),button=document.createElement('button');
   title.textContent=c.title;info.textContent=`${c.enabled?'Watching':'Paused'} · ${Object.keys(c.videos).length} saved videos · Every ${c.hours} hours · Last completed: ${new Date(c.last_check).toLocaleString()} · Next due: ${new Date(c.next_check*1000).toLocaleString()}. ${c.status}`;
   button.textContent=c.enabled?'Pause':'Resume';button.className='secondary';button.onclick=async()=>{try{await action('/watch/toggle',{channel:url});await refreshWatches();}catch(e){$('watchStatus').textContent=e.message;}};
   card.append(title,info,button);$('watches').append(card);
  }
  $('checkNow').disabled=state.busy;
  if(state.error)$('watchStatus').textContent=state.error;
  else if(state.busy)$('watchStatus').textContent='Checking saved channels… Failed or blocked checks keep the previous baseline.';
  else $('watchStatus').textContent='Linux server monitoring is active while the service runs. '+(state.email_configured?(state.delivery_status||'Email alerts configured.'):'Email alerts are not configured; alerts are saved here.')+' Browser notifications need this page open.';
  $('alerts').replaceChildren();
  if(!state.alerts.length)$('alerts').textContent='No alerts yet.';
  for(const alert of [...state.alerts].reverse()){
   const card=document.createElement('article'),a=document.createElement('a'),p=document.createElement('p');
   a.href=alert.url;a.target='_blank';a.rel='noopener';a.textContent=alert.title;
   p.textContent=`${alert.channel} · ${new Date(alert.time).toLocaleString()} · ${alert.message} ${alert.reason}`;card.append(a,p);
   for(const match of alert.matches){const line=document.createElement('p'),link=document.createElement('a');link.href=match.url;link.target='_blank';link.rel='noopener';link.textContent=`Same-title candidate in ${match.channel}: ${match.title}`;line.append(link);card.append(line);}
   $('alerts').append(card);
   if(knownAlerts&&!knownAlerts.has(alert.id)&&'Notification' in window&&Notification.permission==='granted')new Notification('YouTube availability — needs review',{body:alert.title+' is missing from repeated checks. No strike confirmed.'});
  }
  knownAlerts=new Set(state.alerts.map(a=>a.id));
 }catch(e){$('watchStatus').textContent='Watch connection unavailable. Make sure the Linux service and SSH tunnel are running. '+e.message;}
}
$('watchAdd').onclick=async()=>{try{await action('/watch/add',{channel:scannedChannel,hours:Number($('interval').value)});await refreshWatches();}catch(e){$('watchStatus').textContent=e.message;}};
$('checkNow').onclick=async()=>{try{await action('/watch/check');await refreshWatches();}catch(e){$('watchStatus').textContent=e.message;}};
$('notify').onclick=async()=>{if(!('Notification' in window)){$('watchStatus').textContent='Desktop notifications are unavailable in this browser. Alerts remain in this page.';return;}const permission=await Notification.requestPermission();$('notify').textContent=permission==='granted'?'Desktop alerts enabled':'Notifications not permitted';};
refreshWatches();setInterval(refreshWatches,15000);
