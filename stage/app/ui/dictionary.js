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
$('dictionaryAdd').onclick=async()=>{
 const text=$('dictionaryInput').value.trim()
 if(!text)return
 try{
  const data=await call('dictionary-add:'+JSON.stringify({text}))
  $('dictionaryInput').value=''
  renderDictionary(data.terms)
  $('dictionaryNote').textContent=data.added&&data.added.length?'Added '+data.added.join(', ')+'.':text+' is already saved.'
 }catch{$('dictionaryNote').textContent='Could not add that word.'}
}
$('dictionaryPanel').addEventListener('toggle',()=>{if($('dictionaryPanel').open)refreshDictionary()})
