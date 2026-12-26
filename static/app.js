const $=id=>document.getElementById(id)
const el=(parent,tag,text='',cls='')=>{
 const node=document.createElement(tag);node.className=cls;node.textContent=text;parent.append(node);return node
}
const btn=(parent,title,action,cls='')=>{
 const b=el(parent,'button',title,cls);b.type='button';b.onclick=async()=>{b.disabled=true;try{await action()}catch(e){notify(e.message)}finally{b.disabled=false}};return b
}
let token=sessionStorage.token,profile,sid,cart,busy=false,toast,lastOrder=''
function notify(text){clearTimeout(toast);$('toast').textContent=text;$('toast').hidden=false;toast=setTimeout(()=>$('toast').hidden=true,5000)}
async function api(path,body,method=body?'POST':'GET'){
 const res=await fetch('/api/'+path,{method,headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:JSON.stringify(body)})
 const type=(res.headers.get('content-type')||'').split(';')[0].trim().toLowerCase()
 if(res.ok&&['chat','events'].includes(path)){
  if(type!=='text/event-stream')throw Error('Could not open the live connection. Please refresh.')
  return res
 }
 const data=type==='application/json'||type.endsWith('+json')?await res.json().catch(()=>null):null
 if(!res.ok){
  if(res.status===401&&token&&path!=='login'){sessionStorage.clear();location.assign('/login')}
  if(typeof data?.detail==='string')throw Error(data.detail)
  const message=path==='eval/token'?'Twiggy could not start your guest session':'Twiggy could not complete your request'
  throw Error(message+' (HTTP '+res.status+'). Please try again shortly.')
 }
 if(data===null)throw Error('Twiggy returned an unexpected response. Please refresh.')
 return data
}
function modal(title){
 $('title').textContent=title;$('content').replaceChildren();$('modal').showModal();return $('content')
}
$('close').onclick=()=>$('modal').close()
function auth(mode){
 const title={profile:'Your profile',signup:'Create your account',login:'Welcome back'}[mode]
 const root=modal(title),form=el(root,'form')
 if(mode!=='profile'){
  for(const name of ['email','password']){
   const input=el(el(form,'label',name==='email'?'Email':'Password (8+ characters)'),'input')
   input.name=input.type=name;input.required=true;if(name==='password')input.minLength=8
  }
 }
 if(mode!=='login'){
  form.append($('profileFields').content.cloneNode(true))
  for(const [k,v] of Object.entries(profile))form.elements[k].value=v??''
  const {city,address,allergens}=form.elements
  const cityHint=el(form,'p','','error'),allergyHint=el(form,'p')
  function hints(){
   const match=Array.from(city.options).find(o=>o.value.toLowerCase()===address.value.trim().toLowerCase())
   cityHint.hidden=!match||match.value===city.value
   cityHint.textContent=cityHint.hidden?'':'Your address says '+match.value+', but Explore and delivery use '+city.value+'. Check the City dropdown.'
   allergyHint.hidden=!allergens.value.split(',').some(a=>/^soya?[ _-]+sauce$/i.test(a.trim()))
   allergyHint.textContent=allergyHint.hidden?'':'Soy sauce filters out dishes marked soy. Menus don’t list sauces separately. Enter any other allergies separately.'
  }
  address.oninput=allergens.oninput=hints
  city.onchange=()=>{form.elements.lat.value=form.elements.lng.value='';hints()}
  hints()
  if(mode==='profile')el(form,'p','Saving clears your cart and any outstanding approval.')
 }
 const error=el(form,'p','','error')
 const submit=el(form,'button',{profile:'Save preferences',login:'Log in',signup:'Sign up'}[mode],'primary')
 form.onsubmit=async e=>{
  e.preventDefault();submit.disabled=true
  const data=Object.fromEntries(new FormData(form)),{email,password,...p}=data
  try{
   if(mode!=='login'){
    p.budget=Number(p.budget);p.allergens=p.allergens.split(',').map(a=>a.trim()).filter(Boolean)
    for(const key of ['lat','lng'])p[key]=p[key]?Number(p[key]):null
   }
   if(mode==='profile')await api('profile',p,'PUT')
   else{
    const result=await api(mode,mode==='login'?{email,password}:{email,password,profile:p})
    const guestToken=token
    const transfer=sessionStorage.guest==='1'&&cart?.items.length
    token=sessionStorage.token=result.token;sessionStorage.guest='0'
    if(transfer){
     try{
      await api('cart/claim',{guest_token:guestToken,revision:cart.revision})
      sessionStorage.reviewCart='1'
     }catch(err){sessionStorage.cartNotice='Guest cart not transferred. '+err.message}
    }
   }
   location.assign('/')
  }catch(e){error.textContent=e.message;submit.disabled=false}
 }
 if(sessionStorage.guest==='1'){
  el(root,'p','Log in or sign up to place an order. Eligible guest items move to an empty account cart. Existing account carts stay unchanged.')
  if(mode!=='login')btn(root,'Log in',()=>auth('login'))
  if(mode!=='signup')btn(root,'Create account',()=>auth('signup'))
 }else btn(root,'Sign out',()=>{sessionStorage.clear();location.assign('/login')})
}
for(const key of ['account','edit','address'])$(key).onclick=()=>auth('profile')
function tab(name){
 for(const [id,view] of [['genie','chat'],['explore','browse'],['orders','history']]){
   $(id).classList.toggle('active',id===name);$(view).hidden=id!==name
 }
 document.querySelector('aside').classList.remove('open')
}
$('genie').onclick=()=>tab('genie')
$('mobile').onclick=()=>document.querySelector('aside').classList.add('open')
$('closeCart').onclick=()=>document.querySelector('aside').classList.remove('open')
function renderCart(c){
 if(cart&&c.revision<cart.revision)return
 cart=c
 const root=$('cart');root.replaceChildren()
 if(c.pending_allergens?.length){
   el(root,'p','Temporary exclusions · '+c.pending_allergens.join(', '))
   btn(root,'Review allergies',()=>ask('review allergies'))
 }
 const n=c.items.reduce((n,d)=>n+d.quantity,0)
 $('qty').textContent=n;$('count').textContent=n+(n===1?' item':' items')
 if(!n){
  const box=el(root,'div','','empty')
  box.innerHTML='<svg viewBox="0 0 140 130" aria-hidden="true"><circle fill="#fff3e4" cx="70" cy="65" r="61"/><path d="M34 42h71l9 69H26z" fill="#ffd599" stroke="#cd7434" stroke-width="3"/><path d="M49 52V36a21 21 0 0 1 42 0v16M57 81q13 14 26 0M48 69v5m44-5v5" stroke="#79451f" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M20 13q1 12 13 14-12 1-13 14-1-12-13-14 12-1 13-14M119 30q1 12 13 14-12 1-13 14-1-12-13-14 12-1 13-14" fill="#ec8838"/></svg>'
  el(box,'h3','Your cart is empty');el(box,'p','Ask Genie for a recommendation or explore nearby restaurants.')
  return
 }
 for(const d of c.items){
  const line=el(root,'div','','line');el(line,'strong',d.name);el(line,'p',d.restaurant+' · '+d.eta+' min')
  const row=el(line,'div','','row');el(row,'b','₹'+d.price*d.quantity)
  const controls=el(row,'div','','row')
  async function change(delta){renderCart(await api('add_to_cart',{dish_id:d.id,set_quantity:true,quantity:d.quantity+delta}))}
  btn(controls,'−',()=>change(-1));el(controls,'b',d.quantity);btn(controls,'+',()=>change(1))
 }
 const total=el(root,'div','','row line');el(total,'b','Total');el(total,'b','₹'+c.total)
 btn(root,'Preview order',()=>ask('Preview order'),'primary')
}
function dishCard(root,d,action,label='Add to cart',qty=1){
 const card=el(root,'article','','card')
 el(card,'strong',(qty>1?qty+' × ':'')+d.name+' · ₹'+d.price*qty)
 el(card,'p',d.restaurant+' · ★ '+d.rating+' · '+d.distance_km+' km · '+d.eta+' min')
 el(card,'p',d.veg_type+(d.jain_friendly?' · Jain':'')+' · Spice '+d.spice_level+'/5')
 el(card,'p','Listed allergens: '+(d.allergens.join(', ')||'none'))
 btn(card,label,action)
}
let request=0
async function browse(){
 const id=++request,root=$('results'),query=$('query').value.trim()
 root.textContent='Finding open restaurants…'
 try{
 const data=await api('search_restaurants',query?{query}:{})
 if(id!==request)return
 root.replaceChildren()
 for(const r of data.restaurants){
  const card=el(root,'article','','card')
  el(card,'small',r.cuisine+' · ★ '+r.rating);el(card,'h3',r.name)
  if(r.description)el(card,'p',r.description)
  el(card,'p',r.dishes[0].distance_km+' km · '+r.open_hours)
  el(card,'p',r.dishes.slice(0,2).map(d=>d.name).join(' · '))
  btn(card,'View menu',async()=>{
   const menu=modal(r.name)
   const result=await api('get_menu',{restaurant_id:r.id})
   if(result.description)el(menu,'p',result.description)
   el(menu,'p','Filtered for your profile')
   for(const d of result.dishes) dishCard(menu,d,async()=>{
     try{renderCart(await api('add_to_cart',{dish_id:d.id}));$('modal').close();notify('Added '+d.name)}catch(e){el(menu,'p',e.message,'error');menu.lastChild.scrollIntoView()}
   })
  })
 }
 if(!root.children.length){
  const box=el(root,'article','','card')
  if(data.unsupported_allergens?.length){
   el(box,'h3','We can’t verify a listed allergy')
   el(box,'p','Menus don’t track “'+data.unsupported_allergens.join(', ')+'”. We’ve hidden dishes for safety. If you have no allergies, leave the field blank. Keep any real allergies listed.')
  }else if(query){
   el(box,'h3','No matches for “'+query+'” in '+profile.city)
   el(box,'p','Search another dish or cuisine, or see all open restaurants that match your profile.')
   btn(box,'Clear search',()=>{$('query').value='';return browse()})
  }else{
   el(box,'h3','No matching menus in '+profile.city)
   el(box,'p','No open restaurant currently matches your diet and allergy settings.')
  }
  btn(box,'Review profile',()=>auth('profile'))
 }
 }catch(e){if(id===request)root.textContent=e.message}
}
$('explore').onclick=()=>{tab('explore');browse()}
let debounce
$('query').oninput=()=>{request++;clearTimeout(debounce);debounce=setTimeout(browse,250)}
async function orders(){
 const root=$('receipts');root.textContent='Loading…'
 try{
 const rows=await api('orders');root.replaceChildren()
 for(const o of rows){
  const card=el(root,'article','','card');el(card,'small',o.status.replaceAll('_',' '))
  el(card,'strong',o.items.map(i=>i.quantity+' × '+i.name).join(', '))
  el(card,'p','₹'+o.total+' · '+new Date(o.created).toLocaleString())
  const log=el(card,'details');el(log,'summary','Tracking history')
  for(const h of o.history)el(log,'p',h.status+' · '+new Date(h.at).toLocaleTimeString())
  if(['PLACED','ACCEPTED'].includes(o.status))btn(card,'Cancel order',async()=>{await api('cancel_order',{order_id:o.order_id});await orders()})
 }
 if(!rows.length)root.textContent='Your orders will appear here after checkout.'
 }catch(e){root.textContent=e.message}
}
$('orders').onclick=()=>{tab('orders');orders()}
async function read(response,callback){
 let buffer=''
 for await(const chunk of response.body.pipeThrough(new TextDecoderStream())){
  const parts=(buffer+chunk).split('\n\n');buffer=parts.pop()
  for(const chunk of parts){
   if(!chunk.startsWith('event: '))continue
   const [name,data]=chunk.split('\n')
   callback(name.slice(7),JSON.parse(data.slice(6)))
  }
 }
}
function scroll(){$('feed').scrollTop=$('feed').scrollHeight}
async function ask(message){
 if(busy||!message.trim())return
 busy=$('send').disabled=$('reset').disabled=true;tab('genie');$('welcome').hidden=true;$('question').value=''
 const root=$('messages')
 for(const b of root.querySelectorAll('button'))b.disabled=true
 el(root,'div',message,'bubble user')
 const trace=el(root,'div'),reply=el(root,'div','Checking…','bubble')
 let words='',approval=false,loginRequired=false
 scroll()
 try{
  await read(await api('chat',{message,session_id:sid}),(kind,value)=>{
    if(kind==='session')sid=value.id
    if(kind==='group_invite'){
      const link=location.origin+'/#join='+value.code
      const input=el(trace,'input')
      input.readOnly=true;input.value=link;input.setAttribute('aria-label','Private group link')
      btn(trace,'Copy invite link',async()=>{await navigator.clipboard.writeText(link);notify('Invite copied')})
    }
    if(kind==='keep_choices'){
      const last=root.querySelectorAll('.choices')
      last[last.length-1]?.querySelectorAll('button').forEach(b=>b.disabled=false)
    }
    if(kind==='waiting')reply.textContent='Waiting for xKiro · '+Math.ceil(value.seconds)+'s…'
    if(kind==='tool')reply.textContent='Checking…'
    if(kind==='tool'){
      const details=el(trace,'details','','trace');el(details,'summary',value.name.replaceAll('_',' '));el(details,'code',JSON.stringify(value.args))
    }
    if(kind==='fallback')el(trace,'p',value.message)
    if(kind==='preview'){
      const p=el(trace,'article','','preview');el(p,'h3','Review your order')
      for(const d of value.items){
        el(p,'b',d.quantity+' × '+d.name+' · ₹'+d.price*d.quantity)
        el(p,'p',d.restaurant+' · '+d.veg_type+' · Spice '+d.spice_level+'/5')
        el(p,'p','Listed allergens: '+(d.allergens.join(', ')||'none'))
      }
      el(p,'strong','₹'+value.total+' total · '+value.eta+' min')
      el(p,'p',value.address+', '+value.city)
      if(value.requires_second_confirmation)el(p,'p','Above ₹2,000 · two approvals required')
      loginRequired=value.login_required
      approval=!loginRequired
    }
    if(kind==='login_required')loginRequired=true
    if(kind==='choices'){
      const box=el(trace,'div','','choices')
      value.items.forEach((d,i)=>dishCard(box,d,()=>ask('Option '+(i+1)),'Choose '+(i+1),value.quantity))
    }
    if(kind==='text')reply.textContent=words+=value
    if(kind==='failure'){approval=false;reply.textContent=value}
    if(kind==='order')lastOrder=value.order_id+value.status
    scroll()
  })
  if($('voice').getAttribute('aria-pressed')==='true'&&words){
    const speech=new SpeechSynthesisUtterance(words)
    speech.lang='en-IN';speechSynthesis.speak(speech)
  }
  if(loginRequired){
    const row=el(reply,'div','','row')
    btn(row,'Log in to continue',()=>auth('login'),'primary')
    btn(row,'Create account',()=>auth('signup'),'outline')
  }else if(approval||words.includes('confirm a second')){
    const row=el(reply,'div','','row')
    btn(row,approval?'Yes, confirm':'Confirm again',()=>ask('Yes'),'primary')
    btn(row,'No',()=>ask('No'),'outline')
  }
  await refreshProfile()
  renderCart(await api('view_cart',{}))
 }catch(e){reply.textContent=e.message}
 finally{busy=$('send').disabled=$('reset').disabled=false;scroll()}
}
$('compose').onsubmit=e=>{e.preventDefault();ask($('question').value)}
$('reset').onclick=()=>{sid=null;$('messages').replaceChildren();$('welcome').hidden=false}
for(const b of document.querySelectorAll('[data-prompt]'))b.onclick=()=>ask(b.dataset.prompt)
const Speech=window.SpeechRecognition||window.webkitSpeechRecognition
if(!window.speechSynthesis)$('voice').hidden=true
$('voice').onclick=()=>{
 const enabled=$('voice').getAttribute('aria-pressed')==='true'
 $('voice').setAttribute('aria-pressed',String(!enabled))
 if(enabled)speechSynthesis.cancel()
}
if(!Speech)$('mic').hidden=true
$('mic').onclick=()=>{
 const rec=new Speech();rec.lang='en-IN';rec.onresult=e=>{$('question').value=e.results[0][0].transcript}
 rec.onerror=()=>notify('Speech input unavailable');rec.onend=()=>$('mic').style.color=''
 rec.start();$('mic').style.color='orange'
}
async function watch(){
 while(true){
  try{await read(await api('events'),(kind,v)=>{
   if(kind==='cart')renderCart(v)
   if(kind==='order'&&lastOrder!==v.order_id+v.status){
    if(lastOrder||!['DELIVERED','CANCELLED'].includes(v.status)){
     const msg='Order '+v.order_id.slice(0,6)+' · '+v.status.replaceAll('_',' ')
     if(!$('welcome').hidden){el($('messages'),'div',msg,'bubble');scroll()}else notify(msg)
    }
    lastOrder=v.order_id+v.status
    if(!$('history').hidden)orders()
   }
  })}catch{}
  await new Promise(r=>setTimeout(r,3500))
 }
}
async function refreshProfile(){
 profile=await api('profile')
 $('city').textContent=profile.city
 $('tags').replaceChildren()
 for(const t of [profile.diet==='veg'?'Vegetarian':profile.diet,...profile.allergens.map(a=>'No '+a),'₹'+profile.budget+' budget'])el($('tags'),'span',t)
}
async function joinGroup(code){
 const root=modal('Add to a group order')
 const menu=await api('group/menu',{code})
 el(root,'p','Delivery in '+menu.city+' · Each click adds one portion to the host’s cart. Only the host can check out.')
 if(!menu.items.length)el(root,'p','No shared dishes match your preferences.')
 for(const d of menu.items){
   const card=el(root,'article','','card')
   el(card,'strong',d.name+' · ₹'+d.price)
   el(card,'p',d.restaurant+' · '+d.veg_type+' · Listed allergens: '+(d.allergens.join(', ')||'none'))
   btn(card,'Add to group',async()=>{
     await api('group/add',{code,dish_id:d.id})
     el(card,'p','Added one portion to the group cart.')
   })
 }
}
try{
 if(!token){
  token=(await api('eval/token',{diet:'veg',city:'Bengaluru',allergens:[],budget:500})).token
  sessionStorage.token=token;sessionStorage.guest='1'
 }
 await refreshProfile()
 renderCart(await api('view_cart',{}))
 if(document.body.dataset.page!=='/')auth(document.body.dataset.page.slice(1))
 watch()
 if(sessionStorage.cartNotice){
   el(modal('Review your account cart'),'p',sessionStorage.cartNotice)
   delete sessionStorage.cartNotice
 }else if(sessionStorage.reviewCart){
   delete sessionStorage.reviewCart
   await ask('Preview order')
 }
 if(/^#join=[\w-]{43}$/.test(location.hash)){
   const code=location.hash.slice(6)
   history.replaceState(null,'','/')
   await joinGroup(code)
 }
}catch(e){notify(e.message)}
