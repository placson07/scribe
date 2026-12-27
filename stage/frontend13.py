from pathlib import Path
from shutil import copyfile
old=Path('work/prev12/ui');ui=Path('work/handy/nova/ui')
s=(old/'app.js').read_text('utf8')
s=s[:s.index('async function poll()')]+s[s.index('async function test()'):]
s=s.replace("state=next;$('library')","state=next;updateDesktop(next,msg);$('library')")
s=s.replace("if(token!=='outside'&&","if(token!=='outside'&&token!=='review'&&")
s=s.replace("ready('Discarded · Microphone off');","ready('Discarded · Microphone off');badge(6);")
s=s.replace("const t=now();abort=false;","const t=now();abort=false;badge(3);")
s=s.replace("ready('Inserted in the original editor');","ready('Inserted in the original editor');badge(4);")
s=s.replace("hold(result.text,result.id);","hold(result.text,result.id);badge(token==='review'?12:5);")
s=s.replace("ready('Inserted in your draft · '+result.seconds+' s of speech')","ready('Inserted in your draft · '+result.seconds+' s of speech');badge(4)")
s=s.replace(" }catch{await recover()}\n}\nlet stopRequested"," }catch{await recover();badge(14)}\n}\nlet stopRequested")
s=s.replace('async function begin(outside=false){',"async function begin(kind='draft',toggle=true){\n const outside=kind==='outside'")
s=s.replace("pendingId=null;token=outside?'outside':target();","pendingId=null;toggleTake=toggle;token=kind==='draft'?target():kind;")
s=s.replace("try{await call(outside?'external':'start');show","try{await badge(1);await call(outside?'external':'start');badge(2);show")
s=s.replace("}catch{await call('reset');await recover();","}catch{badge(7);await call('reset');await recover();")
s=s.replace("token==='outside'?null:token","typeof token==='string'?null:token")
s=s.replace("if(!activeKey||","if(paused||!activeKey||")
s=s.replace("if(!r.conflict)draft.focus()","if(!r.conflict){updateDesktop(state,'Ready');draft.focus()}")
s=s.replace("if(!dest||!cur||","if(!dest||typeof dest==='string'||!cur||")
s=s.replace("if(cmd==='finish')","if(cmd==='finish')")
(ui/'app.js').write_text(s,'utf8')
s=(old/'library.js').read_text('utf8').replace("reflect(await call('settings'));","await desktopInit();reflect(await call('settings'));")
s=s.replace("await call('load');ready();draft.focus()","await call('load');ready();if(!await native('startup'))draft.focus()")
s=s.replace("await refresh();await recover();poll()","await refresh();await recover()").replace(" }catch{show('error','Startup failed.","  poll()\n }catch{badge(14);show('error','Startup failed.")
(ui/'library.js').write_text(s,'utf8')
s=(old/'index.html').read_text('utf8').replace('Phase 1.2','Phase 1.3')
s=s.replace('</style>',"""#system{display:flex;align-items:center;gap:8px}#hide,#pause,#quit{background:transparent;color:#245558;padding:8px 10px}button:hover:enabled{filter:brightness(.94)}#hide:hover,#pause:hover,#quit:hover{background:#e1ecea}
#deviceName{max-width:265px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#micline{display:flex;align-items:center;gap:12px;margin-bottom:10px;flex-wrap:wrap}
#modeLabel{background:#dbeae7;color:#12564b;padding:4px 10px;border-radius:20px}
#routing{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:16px}
#routing label{display:grid;gap:5px;color:#2a474f;font-weight:600;min-width:0}
#routing select{width:100%;max-width:100%;padding:9px}
#routing .wide{grid-column:1/-1}
#routing .check{display:flex;align-items:center;font-weight:400}
.check input{width:auto;accent-color:#096d63}
#help{display:block;min-height:36px;color:#45636a;margin:12px 0 0}
#saveControls{background:#096d63;color:white}#deviceInfo{display:block;margin:7px 0}
#controls section{flex-wrap:wrap;margin:8px 0}
#exitPanel{max-width:410px}
#exitPanel h2{margin:0 0 10px}
#status{min-height:21px}
#leave{background:#8c4233;color:white}
#other{display:none}
#desktopFooter{border-top:1px solid #d5dfdc;display:flex;align-items:center;justify-content:space-between;gap:10px;padding-top:8px}
main{padding-top:20px}h1{font-size:27px;margin-top:18px}#draft{height:126px}#controls{scroll-margin-top:10px}
@media(max-width:540px){#routing{grid-template-columns:1fr}#system{flex-wrap:wrap}}
</style>""")
s=s.replace('<header>◈ &nbsp;Nova <small>On this laptop &nbsp;·&nbsp; Phase 1.3</small></header>',"""<header>◈ &nbsp;Nova <div id="system"><small>Local · 1.3</small><button id="hide" title="Keep Nova running in the Windows notification area">Hide to tray</button></div></header>""")
s=s.replace('Hold <b id="combo">your shortcut</b> in the draft, or click Record. Esc cancels.', '<span id="verb">Hold</span> <b id="combo">your shortcut</b> in the draft. <span id="hint">Release to finish.</span> Esc cancels.').replace('<textarea id="draft"',"""<div id="micline"><small id="modeLabel">Push to talk</small><small id="deviceName">Windows default</small></div>
<textarea id="draft" """)
s=s.replace('<details id="settings">',"""<details id="controls"><summary>Microphone, recording &amp; tray</summary>
<div id="routing">
<label class="wide">Microphone<select id="device" data-tip="Automatic uses the Windows default input. A missing manual selection stops recording instead of silently switching."></select></label>
<label>Shortcut behavior<select id="mode" data-tip="Hold to talk, or tap once to start and again to finish. Both use your saved shortcut. Esc cancels."><option value="hold">Push to talk</option><option value="toggle">Tap to start and stop</option></select></label>
<label>Overlay position<select id="position" data-tip="Place the indicator on the screen with the active window. Bottom center is the default."><option value="0">Bottom center</option><option value="1">Top center</option><option value="2">Bottom right</option></select></label>
<label>Indicator size<select id="size" data-tip="Use a compact indicator or increase text and button size. Standard is the default."><option value="85">Compact</option><option value="100">Standard</option><option value="120">Large</option></select></label>
<label class="check"><input type="checkbox" id="sounds" data-tip="Optional Windows sounds play when capture starts or ends. Off by default. Speakers can bleed into recordings.">Recording sounds</label>
<label class="check wide"><input type="checkbox" id="review" data-tip="Outside the draft, always hold text for review without reading or pasting into another app. Off by default.">Dictate anywhere for review only</label>
<label class="check wide"><input type="checkbox" id="startup" data-tip="Launch to the tray at Windows sign-in. Uses local memory for speech. The mic stays off until you start. Default off.">Start in the tray when I sign in</label>
</div>
<small id="help">Automatic follows the Windows default. Refresh after connecting a new device. Wake listening stays off.</small>
<section><button id="saveControls">Save controls</button><button id="refreshDevices">Refresh inputs</button><button id="previewOverlay">Preview indicator</button></section>
<small id="deviceInfo" role="status"></small></details><details id="settings">""")
s=s.replace('Draft and supported plain Notepad fields only.','<span id="deliveryLabel">Other apps · Verified Notepad only</span>').replace('id="other"', 'id="other" style="display:inline-block"')
s=s.replace('Closing the window clears the draft.','Closing hides Nova in the tray. Quitting clears the draft.')
s=s.replace('</main>',"""<div id="desktopFooter"><button id="pause">Pause shortcut</button><button id="quit">Quit Nova</button></div>
</main><dialog id="exitPanel"><h2>Quit Nova?</h2><p>The current draft will be cleared. Saved history and pending takes stay on this laptop.</p><section><button id="stay">Keep open</button><button id="leave">Discard draft and quit</button></section></dialog>""")
s=s.replace('<script src="library.js">','<script src="desktop.js"></script><script src="library.js">')
s=s.replace('id="mods"','id="mods" data-tip="Choose one modifier or None for a standalone function key. Windows may reserve some combinations."').replace('id="key"','id="key" data-tip="Choose a key beside your modifier. Alt and Z are the default."').replace('id="phrase"','id="phrase" data-tip="Saves the phrase locally for Phase 2. No wake listening is active."')
(ui/'index.html').write_text(s,'utf8')

