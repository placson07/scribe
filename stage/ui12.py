from pathlib import Path
ui=Path('work/handy/nova/ui')
p=ui/'index.html'
s=p.read_text('utf8').replace('Phase 1.1','Phase 1.2').replace('Dictation lab','Dictation')
s=s.replace('</style>',"""dialog{width:min(92vw,820px);max-height:92vh;border:none;border-radius:18px;padding:22px;color:#173b40;background:#f6f9f8}dialog::backdrop{background:#09262f80}dialog header{font-size:20px}dialog button{padding:9px 12px}dialog section{flex-wrap:wrap;margin:10px 0}dialog select,#search{border:1px solid #c6dad7;background:white;font:14px 'Segoe UI';border-radius:8px;padding:8px}
#entries{max-height:285px;overflow:auto;display:flex;flex-direction:column;gap:6px;font-size:14px}
#entries button{text-align:left;background:white;border:1px solid #dbe4e3;flex-shrink:0}
#entries .selected{border:1px solid #168d80;background:#e0f4ee}
#entries strong{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;max-width:100%}
#panes{display:grid;grid-template-columns:minmax(0,42%) minmax(0,1fr);gap:16px;margin:14px 0}
#search{margin-bottom:8px}#editor{font-size:15px;padding:10px}#empty{padding:12px}#dbNote{color:#07695d}#deleteRecord,#discard{color:#973928}#confirmRow{padding:10px;background:#ffedcd;border-radius:10px}
#saveEdit,#confirmNow,#resolved{color:white;background:#096d63}#library{padding:8px 12px}#held{max-height:150px;overflow:auto}#recovery button{padding:8px}
@media(max-width:590px){#panes{display:block}#entries{max-height:140px}section,header,footer{flex-wrap:wrap}main{padding:18px}}
</style>""")
s=s.replace('<button id="discard">','<button id="resolved">Mark complete</button> <button id="later">Keep for later</button> <button id="discard">')
s=s.replace('<details id="settings">','<section><button id="library">History &amp; recovery</button><small id="privacy"></small></section><details id="settings">')
s=s.replace('Unfinished takes stay on this PC until recovered or discarded. No completed history. Saved clips are replayed from your private test set.', 'Pending takes stay on this PC until resolved or discarded. Saved clip previews bypass history. Closing the window clears the draft.')
s=s.replace('</main><script src="app.js"></script>',"""</main>
<dialog id="panel" aria-label="History and recovery"><header>History &amp; recovery<button id="closePanel">Close</button></header>
<section><label for="retention">Keep completed text</label>
<select id="retention" aria-describedby="policy"><option value="0">Off</option><option value="1">24 hours</option><option value="7">7 days</option><option value="30">30 days</option><option value="90">90 days</option><option value="-1">Until deleted</option></select>
<button id="applyDays">Apply</button></section>
<small id="policy">Text stays in a local SQLite file. Off by default. Changing the period can delete older versions. Pending items stay until resolved. Audio is removed after transcription is saved.</small>
<div id="panes"><div><input id="search" placeholder="Filter previews" aria-label="Filter previews"><div id="entries"></div></div>
<div><p id="empty">Choose a pending take or saved dictation to review its versions.</p>
<div id="detail" hidden><small id="stamp"></small>
<div id="textTools"><section><select id="version" aria-label="Text version"></select></section>
<textarea id="editor" aria-label="Edit as a new version" spellcheck="false"></textarea>
<section><button id="saveEdit">Save version</button><button id="undoEdit">Undo edit</button></section>
<small>Cleaned text only normalizes spacing. Saving creates a new version and leaves the draft unchanged.</small></div>
<section><button id="review">Review</button><button id="deleteRecord">Delete</button></section></div></div></div>
<div id="confirmRow" hidden><span id="confirmText"></span> <button id="confirmNow">Confirm</button> <button id="back">Cancel</button></div>
<p id="dbNote" role="status"></p></dialog>
<script src="app.js"></script><script src="library.js"></script>""")
p.write_text(s,'utf8')
p=ui/'app.js';s=p.read_text('utf8')
s=s[:s.index(';(async()=>{if(await call(')]
s=s.replace("state=next;$('status')","state=next;$('library').disabled=!['ready','held','error'].includes(next);$('status')")
s=s.replace("function hold(text){","""function hold(text,id=null,reason=''){
 pendingId=id
 $('later').hidden=!id
 $('resolved').hidden=!text||!id
 $('retry').disabled=false""").replace("'Unfinished recording. Retry or discard it.'","(reason?reason+' · ':'')+'Unfinished recording. Retry or discard it.'")
s=s.replace('hold(x.held);else','hold(x.held,x.id,x.reason);else')
s=s.replace("try{await call('discard');ready", "try{if(pendingId)await db('delete',pendingId);else await call('discard');pendingId=null;await refresh();ready")
s=s.replace("const result=await call(cmd)","const result=cmd==='retry'?await db('retry',pendingId):await call(cmd)")
s=s.replace("if(result.delivered){ready","if(result.delivered){pendingId=null;await refresh();ready")
s=s.replace('hold(result.text);return','hold(result.text,result.id);await refresh();return')
s=s.replace("if(cmd==='finish')await call('discard')","if(result.id){await db('ack',result.id);pendingId=null;await refresh()}")
s=s.replace("token=outside?'outside':target();","pendingId=null;token=outside?'outside':target();")
s=s.replace("if(state==='working'&&token==='outside')return","if(state==='working'&&cancelBtn.disabled)return")
s=s.replace("$('retry').onclick=()=>run('finish',null)","$('retry').onclick=()=>{token=null;run('retry',null)}")
s=s.replace("if(cmd==='outside')cancelBtn.disabled=true","if(['outside','retry'].includes(cmd))cancelBtn.disabled=true")
s=s.replace("if(state==='ready'&&(r.external||target()))","if(state==='ready'&&!$('panel').open&&(r.external||target()))")
s=s.replace("if(heldKey)","if(heldKey)")
p.write_text(s,'utf8')
