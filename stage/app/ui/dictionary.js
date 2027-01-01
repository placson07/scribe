'use strict'
function renderDictionary(terms){
 const list=$('dictionaryList')
 if(!list)return
 list.replaceChildren()
 if(!terms||!terms.length){
  const empty=document.createElement('li')
  empty.textContent='No saved words yet.'
  list.append(empty)
  return
 }
 for(const row of terms){
  const item=document.createElement('li')
  const label=document.createElement('span')
  label.textContent=row.text+(row.n>1?' · '+row.n:'')
  const remove=document.createElement('button')
  remove.type='button'
  remove.textContent='Remove'
  remove.onclick=async()=>{
   try{
    const data=await call('dictionary-remove:'+JSON.stringify({text:row.text}))
    renderDictionary(data.terms)
    $('dictionaryNote').textContent='Removed '+row.text+'.'
   }catch{$('dictionaryNote').textContent='Could not update the dictionary.'}
  }
  item.append(label, document.createTextNode(' '), remove)
  list.append(item)
 }
}
async function refreshDictionary(){
 try{renderDictionary((await call('dictionary')).terms)}
 catch{}
}
async function addDictionaryWord(){
 const input=$('dictionaryInput')
 const text=(input.value||'').trim()
 if(!text)return
 try{
  const data=await call('dictionary-add:'+JSON.stringify({text}))
  const saved=(data.terms||[]).some(row=>(row.text||'').toLowerCase()===text.toLowerCase())
  if(data.added&&data.added.length){
   input.value=''
   $('dictionaryNote').textContent='Added '+data.added.join(', ')+'.'
  }else if(saved){
   $('dictionaryNote').textContent=text+' is already saved.'
  }else{
   $('dictionaryNote').textContent='Use a word or name.'
  }
  renderDictionary(data.terms)
 }catch{$('dictionaryNote').textContent='Could not add that word.'}
}
$('dictionaryAdd').onclick=()=>{void addDictionaryWord()}
$('dictionaryInput').addEventListener('keydown',e=>{
 if(e.key==='Enter'){e.preventDefault();void addDictionaryWord()}
})
$('dictionaryPanel').addEventListener('toggle',()=>{if($('dictionaryPanel').open)refreshDictionary()})
