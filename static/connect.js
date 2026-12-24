const $=id=>document.getElementById(id)
const handle=$('request')?.dataset.handle
const status=$('status')
let token=handle ? null : sessionStorage.guest==='0' && sessionStorage.token
async function api(path,method='GET',body){
 const res=await fetch('/api/'+path,{method,cache:'no-store',headers:{
  'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})
 },body:JSON.stringify(body)})
 const data=await res.json().catch(()=>null)
 if(!res.ok||!data)throw Error(data?.detail||'Could not complete the request. Please retry.')
 return data
}
function report(e){status.textContent=e.message}
async function showConnections(){
 const rows=await api('connections')
 $('login').hidden=true
 const list=$('connections')
 list.replaceChildren()
 status.textContent=rows.length?'':'No assistants are connected.'
 for(const row of rows){
  const line=document.createElement('div'),label=document.createElement('span'),button=document.createElement('button')
  line.className='connection'
  label.textContent=row.platform+' · '+new Date(row.created).toLocaleDateString()+' · '+row.redirect
  button.textContent='Disconnect'
  button.className='plain'
  button.onclick=async()=>{
   button.disabled=true
   try{await api('connections/'+row.id,'DELETE');await showConnections()}
   catch(e){report(e);button.disabled=false}
  }
  line.append(label,button);list.append(line)
 }
}
$('login').onsubmit=async e=>{
 e.preventDefault()
 const form=e.currentTarget,btn=form.querySelector('button')
 btn.disabled=true
 try{
  const data=Object.fromEntries(new FormData(form))
  token=(await api('login','POST',data)).token
  form.reset()
  if(handle){
   form.hidden=true
   status.textContent='Signed in as '+data.email
   $('approve').hidden=false
  }else await showConnections()
 }catch(e){report(e)}finally{btn.disabled=false}
}
async function decide(allow){
 $('deny').disabled=$('approve').disabled=true
 try{
  const res=await fetch('/oauth/consent',{method:'POST',headers:{
   'Content-Type':'application/json',...(allow?{Authorization:'Bearer '+token}:{})
  },body:JSON.stringify({handle,allow})})
  const result=await res.json()
  if(!res.ok)throw Error(result.detail||'Could not complete connection.')
  location.replace(result.redirect)
 }catch(e){report(e);$('deny').disabled=$('approve').disabled=false}
}
if(handle){
 $('deny').onclick=()=>decide(false)
 $('approve').onclick=()=>decide(true)
}else{
 $('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText($('endpoint').value);$('copy').textContent='Copied'}
  catch{$('endpoint').select();$('copy').textContent='Select & copy'}
 }
 if(token)showConnections().catch(report)
}
