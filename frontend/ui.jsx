import {Composer} from "./voice"
import {Account,Connections,Preferences,api} from "./account"
import React,{useEffect,useState,useRef,useMemo} from "react"
import {Maximize2,Minimize2,Store,ArrowLeft,ChevronRight} from "lucide-react"
import {createRoot} from "react-dom/client"
import {ShoppingBag,MapPin,ChevronDown,Clock3,Sparkles,Search,SlidersHorizontal,ArrowUp,Plus,Minus,ArrowRight,X,Settings2,Leaf,Flame,Star,Utensils,ReceiptText,Workflow,ShieldCheck,Trash2,RefreshCw,Check,MessageCircle,ChefHat} from "lucide-react"
import {Food} from "./food"

const money=n=>"₹"+n.toLocaleString("en-IN")
const diets={any:"All food",veg:"Vegetarian",jain:"Jain",egg:"Eggetarian",nonveg:"Non-veg inclusive",meat_only:"Non-veg only"}
const names=a=>a.map(x=>x.replace("_"," ")).join(", ")
const initial={q:"",sort:"recommended",spicy:false,cuisine:"",rid:"",limit:4}
// One city in this dataset contains at most 20 restaurants × 25 dishes.
// Reuse the eligible city menu until its revision changes, then paginate whole restaurants.

function byRestaurant(dishes,sort="recommended"){
 const groups=new Map()
 for(const d of dishes){
   const id=d.restaurant_id
   if(!groups.has(id))groups.set(id,{id,name:d.restaurant,cuisine:d.cuisine,dishes:[]})
   groups.get(id).dishes.push(d)
 }
 const list=[...groups.values()]
 if(sort==="price"||sort==="eta"){
   for(const g of list)g.dishes.sort((a,b)=>a[sort]-b[sort])
   list.sort((a,b)=>a.dishes[0][sort]-b.dishes[0][sort])
 }
 return list
}
function results(menu,f){
 const words=f.q.trim().toLowerCase().split(/\s+/)
 const pool=menu.filter(d=>(!f.rid||f.rid===d.restaurant_id)&&(!f.cuisine||f.cuisine===d.cuisine)&&(!f.spicy||d.spice_level>=4))
 const match=(...fields)=>{const text=fields.join(" ").toLowerCase();return words.every(w=>text.includes(w))}
 const dishes=pool.filter(d=>match(d.name,d.id))
 // A dish search such as “dosa” must not include unrelated food from Dosa Co.
 if(f.rid||dishes.length)return byRestaurant(dishes,f.sort)
 return byRestaurant(pool.filter(d=>match(d.name,d.id,d.restaurant,d.restaurant_id,d.cuisine)),f.sort)
}
const welcome={text:"Hi, I’m Genie! Ask in English or Hinglish. Try “Abhi kya khaun?” for meal ideas based on the time in India."}
const brand=<div className="flex items-center gap-2"><Logo/><strong className="brand">Twiggy<span> Genie</span></strong></div>
const samples=["What should I eat now?","Veg dinner for 3 within ₹600","Spicy veg under ₹300, no peanuts","Jain lunch without gluten","Mujhe veg dosa 300 rupaye ke andar dikhao"]

function Logo({small=false}){
 return <svg aria-hidden="true" width={small?35:42} viewBox="0 0 50 50">
   <path d="M7 30C4 13 14 7 25 8S46 20 43 34Q40 44 27 44C16 44 11 36 2 42Q8 37 7 30" fill="#f26734"/>
   <path d="M22 9Q22 0 14 2Q13 9 22 9M24 8Q26-1 36 1Q34 9 24 8" fill="#197454"/>
   <ellipse cx="18" cy="25" rx="2.1" ry="3.3" fill="#fff"/><ellipse cx="32" cy="25" rx="2.1" ry="3.3" fill="#fff"/>
   <path d="M21 31Q25 36 29 31" stroke="white" strokeWidth="2.4" fill="none" strokeLinecap="round"/>
   <path d="M42 4Q42 11 49 12Q42 13 42 20Q41 13 35 12Q41 11 42 4" fill="#f8a023"/>
 </svg>
}
function Modal({title,close,children}){
 const ref=useRef(null)
 useEffect(()=>{ref.current.showModal();return ()=>ref.current?.close()},[])
 return <dialog ref={ref} onCancel={close} onClick={e=>{if(e.target===ref.current)close()}} aria-label={title}>
   <div className="pad"><div className="row mb-5"><h2>{title}</h2><button aria-label="Close" className="circle" onClick={close}><X/></button></div>{children}</div>
 </dialog>
}

function MealPlans({plans,active,busy,send,openMenu}){
 const [index,select]=useState(0)
 const plan=plans[index]||plans[0]
 const guests=plan.items.reduce((total,item)=>total+item.qty,0)
 return <section className="meal" aria-label="Group meal options">
   <div className="mealTabs" role="group" aria-label="Compare plans">
     {plans.map((p,k)=><button key={p.id} aria-pressed={k===index} onClick={()=>select(k)}>{p.labels[0]}<span>{money(p.total)} · {p.minutes}m</span></button>)}
   </div>
   <div className="mealBody" data-restaurant={plan.restaurant_id}>
    <button className="menuLink" onClick={()=>openMenu(plan.restaurant_id)}>{plan.restaurant}<ChevronRight/></button>
    <small>{guests} portions · {plan.minutes} min{plan.labels.slice(1).map(label=>" · "+label)}</small>
    <div className="mealLines">
     {plan.items.map(d=><div className="mealLine" key={d.id} data-dish={d.id}>
      <span>{d.qty}×</span><div>{d.name}<small>{({veg:"Veg",nonveg:"Non-veg",egg:"Egg"})[d.veg_type]||d.veg_type} · {money(d.price)} each</small>{d.allergens.length>0&&<small>Contains {names(d.allergens)}</small>}</div>
      <strong>{money(d.qty*d.price)}</strong>
     </div>)}
    </div>
    <div className="row"><strong>Total</strong><strong>{money(plan.total)}</strong></div>
    {plan.remaining!=null&&<div className="mealBudget">
      <progress max={plan.total+plan.remaining} value={plan.total} aria-label="Budget used"/>
      <span>{money(plan.remaining)} left of {money(plan.total+plan.remaining)}</span>
    </div>}
    {active?<button className="solid wide" disabled={busy} onClick={()=>send("Add plan "+(index+1),plan.id)}><ShoppingBag/>Add plan {index+1} · {money(plan.total)}</button>:<small>Previous suggestion</small>}
   </div>
 </section>
}

function Activity({chat}){
 const turns=chat.map(m=>m.activity).filter(Boolean).reverse()
 return <div className="events">{!turns.length&&<p>Send a message to see how Genie handles it.</p>}
 {turns.map((a,i)=><details key={i} open={i===0}>
  <summary>{a.intent.replaceAll("_"," ")} · {a.status} · {a.ms} ms</summary>
  <p>{a.request}</p><small>{a.mode} · {a.guard}</small>
  {a.objective&&<><small>Tool selection {a.selection} · Execution {a.execution}</small><small>Objective {a.objective}</small></>}
  <p>{[...a.constraints.diets,...a.constraints.allergies.map(x=>"Exclude "+x),a.constraints.budget!=null&&"Limit "+money(a.constraints.budget),a.constraints.minutes!=null&&a.constraints.minutes+" min",a.constraints.unverified_restriction&&"Ordering paused"].filter(Boolean).join(" · ")||"No active filters"}</p>
  {a.calls.map((call,k)=><div className="box" key={k}><strong>{call.tool}</strong> · {call.status} · {call.ms} ms
   <small>{JSON.stringify(call.parameters)}</small>{call.count!=null&&<small>{call.count} results</small>}</div>)}
  {!a.calls.length&&<small>No tool invoked</small>}
  <p>{a.result}</p><strong>Cart {money(a.total)}{a.remaining!=null&&" · "+money(a.remaining)+" remaining"}</strong>
 </details>)}</div>
}

function App(){
 const [large,enlarge]=useState(false)
 const [phase,setPhase]=useState(false)
 useEffect(()=>{if(!large)return
   const escape=e=>{if(e.key==="Escape"&&!document.querySelector("dialog[open]"))enlarge(false)}
   document.addEventListener("keydown",escape)
   return ()=>document.removeEventListener("keydown",escape)
 },[large])

 const [s,S]=useState(),[filters,F]=useState(initial),[modal,M]=useState("")
 const [chat,H]=useState([welcome]),[prompt,T]=useState(""),[mobile,B]=useState(false),[toast,N]=useState(""),[failure,E]=useState("")
 const [focus,D]=useState(null),[busy,U]=useState(false),[thinking,setThinking]=useState(false)
 const cachedMenu=useRef()
 const messages=useRef(),previous=useRef(initial),timeout=useRef(),queue=useRef(Promise.resolve())
 const groups=useMemo(()=>results(s?.menu||[],filters),[s?.menu,filters])
 const [expanded,expand]=useState({})
 function notify(msg){clearTimeout(timeout.current);N(msg);timeout.current=setTimeout(()=>N(""),4300)}
 function close(){M("");N("")}
 function run(action="state",params={}){
    const exec=async()=>{
      if(action!=="state") U(true)
      try{
       const {dish_id,quantity,id,step,external,order_id}=params
       const route={
        add_to_cart:["cart/items","POST",params],update_cart_item:["cart/items/"+dish_id,"PATCH",{quantity}],
        clear_cart:["cart","DELETE"],chat:["chat","POST",params],reset_search:["chat","DELETE"],reset_filters:["chat/filters","DELETE"],
        request_confirmation:["confirmations","POST"],discard:["confirmations","DELETE"],
        approve:["confirmations/"+id+"/approve","POST",{step,external}],
        cancel_order:["orders/"+order_id+"/cancel","POST"]
       }[action]
       const data=route?await api(...route):{}
       const cached=cachedMenu.current
       const state=await api(cached?"state?menu_key="+cached.key:"state")
       if(cached&&state.menu_key===cached.key&&!state.menu)state.menu=cached.items
       cachedMenu.current=state.menu_key?{key:state.menu_key,items:state.menu}:null
       S(state)
       if(["chat","reset_search","reset_filters"].includes(action))H([welcome,...state.messages])
       return {...state,...data}
      }catch(e){
       if(e.status===401){cachedMenu.current=null;S(null)}
       else {notify(e.message);E(e.message);if(action!=="state")api("state").then(S).catch(()=>{})}
       return {error:e.message}
      }
      finally{U(false)}
    }
    return queue.current=queue.current.then(exec,exec)
 }
 function filter(delta){F(f=>({...f,limit:initial.limit,...delta}));if(!delta.limit)expand({})}
 function openMenu(rid){enlarge(false);
   if(!filters.rid)previous.current={...filters,scroll:window.scrollY}
   filter({...initial,rid,sort:filters.sort});close();B(false);window.scrollTo(0,0)
 }
 function back(){
   const {scroll,...saved}=previous.current
   filter(saved);requestAnimationFrame(()=>window.scrollTo(0,scroll||0))
 }
 useEffect(()=>{run().then(r=>{
   if(r.messages)H([welcome,...r.messages])
   if(r.pending&&new URLSearchParams(location.search).has("review"))M("Cart")
 })},[])
 useEffect(()=>{const i=setInterval(()=>{if(!document.hidden&&!busy&&["Orders","Cart","My account"].includes(modal))run()},4000);return ()=>clearInterval(i)},[modal,busy])
 useEffect(()=>{if(messages.current){const el=messages.current,last=el.querySelector(".genie:last-child");el.scrollTop=last&&last.clientHeight>el.clientHeight?el.scrollTop+last.getBoundingClientRect().top-el.getBoundingClientRect().top-8:el.scrollHeight}},[chat,mobile])
 if(s===null)return <Account brand={brand}/>
 if(!s)return <div className="p-10">{failure||"Opening the kitchen…"}</div>
 const cfg=s
 async function logout(){await api("auth/logout","POST");location.replace("/")}
 function prefs(){M("Preferences")}
 async function saved(){const r=await run();if(r.error)return;H([welcome,...(r.messages||[])]);filter(initial);expand({});close();notify("Delivery preferences saved.")}
 if(s.onboarding)return <main className="setup"><div className="mb-5">{brand}</div><section className="pad login"><h2>Welcome, {s.account.name}</h2><p>Where would you like to order?</p><Preferences s={s} onSaved={saved} logout={logout}/></section></main>
 const count=s.items.reduce((a,x)=>a+x.qty,0),pending=s.pending,limit=s.limits
 async function send(t,plan_id){
   if(!t.trim()||busy)return
   T("");setThinking(true);H(h=>[...h,{user:true,text:t}])
   const delay=setTimeout(()=>setPhase(true),1200)
   const r=await run("chat",{text:t,plan_id,request_id:crypto.randomUUID()})
   clearTimeout(delay);setPhase(false)
   setThinking(false)
   if(r.error)H(h=>[...h,{text:r.error}])
   if(r.action==="review")M("Cart")
 }
 async function add(d,quantity=1){
   const r=await run("add_to_cart",{dish_id:d.id,quantity})
   if(!r.error){if(modal==="Dish details")close();if(modal!=="Cart")notify(d.name+" added to cart")}
 }
 function resetChat(){run("reset_search");T("")}
 const controls=(d,quantity=1)=>{
   const n=s.items.find(i=>i.id===d.id)?.qty||0
   return n?<div className="counter"><button aria-label={"Decrease "+d.name} onClick={()=>run("update_cart_item",{dish_id:d.id,quantity:n-1})}><Minus/></button>{n}
    <button aria-label={"Increase "+d.name} onClick={()=>add(d)}><Plus/></button></div>:
    <button className="add" aria-label={"Add "+d.name} onClick={()=>add(d,quantity)}><Plus/> Add{quantity>1?" ×"+quantity:""}</button>
 }
 function detail(d){D(d);M("Dish details")}
 const bag=<button className="solid bag" onClick={()=>{run();M("Cart")}}><ShoppingBag/><span>Cart</span><em>{count}</em></button>
 const alert=toast&&<div role="status" className="toast" onClick={()=>N("")}>{toast}</div>
 const label={Cart:pending?"Review order":"Your cart",Orders:"My orders","Dish details":focus?.restaurant}
 const activeRestaurant=s.menu.find(d=>d.restaurant_id===filters.rid)
 const searching=filters.q.trim()||filters.spicy||filters.cuisine
 const stickyLimits=[...limit.diets.map(d=>diets[d]),...limit.allergies.map(a=>"No "+a.replace("_"," ")),limit.budget!=null&&("Max "+money(limit.budget)),limit.minutes!=null&&(limit.minutes+" min")].filter(Boolean)
 const actions=<><button onClick={()=>{run();M("Orders")}}><ReceiptText/>My orders</button><button onClick={()=>{run();M("My account")}}><Workflow/>My account</button></>
 return <>
 <header><div className="wrap row">
   <div className="flex items-center gap-2"><Logo/><strong className="brand">Twiggy<span> Genie</span></strong></div>
   <button className="loc" onClick={prefs}><MapPin/><span>{s.address} · {s.city}</span><ChevronDown/></button>
   <nav>{actions}</nav>
   <div className="flex gap-2 items-center"><button className="circle" aria-label="Preferences" title="Preferences" onClick={prefs}><Settings2/></button>{bag}</div>
 </div></header>
 <div className="phoneNav">{actions}</div>
 <main className="wrap">
  <section className="min-w-0">
    <div className="hero">
      <Food hero/>
      <div className="relative"><div className="label"><Sparkles/> FIND YOUR NEXT MEAL</div>
        <h1>What’s cooking,<br/><i>{s.city}?</i></h1>
        <div className="search"><Search/><input aria-label="Search dishes or restaurants" placeholder={filters.rid?"Search this menu":"Search dishes or restaurants"} value={filters.q} onChange={e=>filter({q:e.target.value})}/>{filters.q&&<button aria-label="Clear query" onClick={()=>filter({q:""})}><X/></button>}</div>
      </div>
    </div>
    {filters.rid&&<button className="textlink mt-4" onClick={back}><ArrowLeft/>Back to restaurants</button>}
    <div className="row mt-6 mb-4 gap-2"><h2>{filters.rid?"Restaurant menu":searching?"Search results":"Restaurants near you"}</h2>
      <label className="sort"><SlidersHorizontal/><select aria-label="Sort" value={filters.sort} onChange={e=>filter({sort:e.target.value})}>
         <option value="recommended">Recommended</option><option value="price">Price: low first</option><option value="eta">Fastest first</option></select><ChevronDown/></label>
    </div>
    <div className="chips">
      <button className={!searching?"on":""} onClick={()=>filter({...initial,rid:filters.rid})}><Utensils/>{filters.rid?"All dishes":"All restaurants"}</button>
      <button className={filters.spicy?"on":""} onClick={()=>filter({spicy:!filters.spicy})}><Flame color={filters.spicy?"white":"#e95529"}/>Spicy</button>
      <button onClick={prefs}><Leaf color="#257653"/>{s.diet==="any"?"Diet & allergies":diets[s.diet]}</button>
      {!filters.rid&&<select aria-label="Cuisine" className="chip" value={filters.cuisine} onChange={e=>filter({cuisine:e.target.value})}><option value="">All cuisines</option>{cfg.cuisines.map(c=><option key={c}>{c}</option>)}</select>}
      {searching&&<button onClick={()=>filter({...initial,rid:filters.rid})}>Clear <X/></button>}
    </div>
    {(stickyLimits.length>0||limit.unverified_restriction)&&<div className="hint mb-4"><ShieldCheck/>{limit.unverified_restriction?"Ordering paused. Verify your restriction with the restaurant before resetting chat limits.":stickyLimits.join(" · ")} {Object.keys(s.extra).length>0&&<button onClick={()=>run("reset_filters")}>Reset chat limits</button>}</div>}
    {groups.slice(0,filters.limit).map(g=>{
     const all=filters.rid||expanded[g.id]||groups.length===1
     const n=g.dishes.length
     return <section key={g.id} className="venue" data-restaurant={g.id} aria-label={g.name}>
      <div className="venueHead">
       <div className="storeIcon"><Store/></div>
       <div className="flex-1 min-w-0">
        <h3>{filters.rid?g.name:<button onClick={()=>openMenu(g.id)}>{g.name}</button>}</h3>
        <small>{g.cuisine} · {n} {searching?(n===1?"match":"matches"):(n===1?"dish":"dishes")} · From {Math.min(...g.dishes.map(d=>d.eta))} min</small>
       </div>
       {!filters.rid&&<button className="menuLink" onClick={()=>openMenu(g.id)}>View menu <ChevronRight/></button>}
      </div>
      <div className="cards">{g.dishes.slice(0,all?n:3).map((d,i)=><article key={d.id} data-dish={d.id}>
       <button className={"art tone"+(i%6)} onClick={()=>detail(d)} aria-label={"View "+d.name}><Food dish={d}/><span className="rate"><Star size={13} fill="#ed9f19" stroke="#ed9f19"/>{d.rating.toFixed(1)}</span></button>
       <div className="info">
         <button className="title" onClick={()=>detail(d)}><b className={"dot "+d.veg_type}/><span>{d.name}</span></button>
         <div className="row mt-2 text-xs text-stone-500"><span className="inline-flex items-center gap-1"><Clock3 size={14}/>{d.eta} min</span><span>{d.veg_type==="nonveg"?"Non-veg":d.veg_type==="egg"?"Egg":d.jain_friendly?"Jain friendly":"Veg"}</span></div>
         <div className="row mt-4"><strong className="text-lg">{money(d.price)}</strong>{controls(d)}</div>
       </div>
    </article>)}</div>
     {!filters.rid&&groups.length>1&&n>3&&<button className="showItems" aria-expanded={!!all} onClick={e=>{
       const section=e.currentTarget.closest(".venue")
       expand({...expanded,[g.id]:!all})
       if(all)requestAnimationFrame(()=>section.scrollIntoView({block:"start"}))
     }}>{all?"Show fewer":("Show all "+n+(searching?" matches":" dishes"))}<ChevronDown/></button>}
    </section>})}
    {!groups.length&&<div className="empty"><ChefHat/><h3>No matches {filters.rid?"at "+(activeRestaurant?.restaurant||"this restaurant"):"in "+s.city}</h3><p>Try a different dish or check your current filters.</p><button className="bordered" onClick={()=>filter(initial)}>Show all restaurants</button></div>}
    {groups.length>filters.limit&&<button className="bordered mx-auto mt-6" onClick={()=>filter({limit:filters.limit+4})}>More restaurants · {filters.limit} of {groups.length}<ChevronDown/></button>}
    <p className="my-6 text-center text-xs text-stone-500">Illustrations represent dish types. Prices and menu labels come from the challenge dataset.</p>
  </section>
  <aside aria-label="Genie chat" className={(mobile?"mobile ":"")+(large?"expandedChat":"")}>
    <div className="row chatHead"><div className="flex gap-3 items-center"><div className="avatar"><Logo small/></div><div><h3>Ask Genie</h3><small>{s.model?"Gemini + LangGraph":"LangGraph · Offline mode"}</small></div></div>
     <div className="flex"><button aria-label={large?"Shrink chat":"Expand chat"} onClick={()=>enlarge(!large)}>{large?<Minimize2/>:<Maximize2/>}</button>
     <button aria-label="Reset chat" title="New conversation · clears temporary limits and messages" disabled={busy} onClick={resetChat}><RefreshCw/></button><button aria-label="Close chat" className="hideChat" onClick={()=>{enlarge(false);B(false)}}><X/></button></div>
    </div>
    <div className="chatLimits">
     <div className="row"><button onClick={resetChat} disabled={busy}>New chat</button><button aria-label="Edit saved preferences" onClick={prefs}>Preferences</button>
     <button disabled={busy||!Object.keys(s.extra).length} onClick={()=>run("reset_filters")}>Reset filters</button></div>
     {stickyLimits.length>0&&<div>{stickyLimits.join(" · ")}</div>}
     {limit.budget!=null&&<b>{money(limit.budget-s.quote.total)} remaining</b>}
     {limit.unverified_restriction&&<b>Ordering paused · unverified restriction</b>}
    </div>
    <div className="messages" ref={messages} aria-live="polite">
      {chat.map((m,i)=><div className={m.user?"user":"genie"} key={i}>
        <div className="bubble">{m.text}</div>
        {!!m.plans?.length&&<MealPlans key={m.plans[0].id} plans={m.plans} send={send} openMenu={openMenu} busy={busy}
          active={!count&&chat.at(-1)?.memory?.plan_ids?.[0]===m.plans[0].id&&s.quote.version===m.plans[0].version}/>}
        {m.picks&&byRestaurant(m.picks).map(g=><section className="chatVenue" key={g.id} data-restaurant={g.id}>
          <button className="menuLink" onClick={()=>openMenu(g.id)}>{g.name}<ChevronRight/></button>
          {g.dishes.map(d=><div className="pick" key={d.id} data-dish={d.id}>
          <button className="text-left" onClick={()=>detail(d)}><strong>{m.picks.indexOf(d)+1}. {d.name}</strong><small>{money(d.price)} · ★ {d.rating} · {d.eta} min · {d.id}</small>
          <small>{d.veg_type}{d.jain_friendly?" · Jain friendly":""} · Spice {d.spice_level}/5</small>
          <small>Allergens · {names(d.allergens)||"None listed, check first"}</small>
          {m.memory?.limits?.budget!=null&&<small>{money(m.memory.limits.budget-d.price*(m.search?.quantity||1))} left at this quantity</small>}</button>
          {m.search?.replace_id?<button className="add" disabled={busy||i!==chat.length-1||s.quote.version!==m.search.version}
            onClick={()=>send("Replace "+m.search.replace_id+" with "+d.id)}>Replace</button>:controls(d,m.search?.quantity)}</div>)}
        </section>)}
      </div>)}
      {thinking&&<div className="genie" role="status"><div className="bubble">{phase?"Still working on your request…":"Checking your preferences…"}</div></div>}
      {chat.length===1&&<><div className="try">TRY ASKING</div>{samples.map(x=><button className="suggest" disabled={busy} key={x} onClick={()=>send(x)}>{x}<ArrowUp/></button>)}</>}
    </div>
    <div className="chatFoot">
      {count>0&&<button className="solid wide mb-3" onClick={()=>M("Cart")}><ShoppingBag/>{count} in cart · {money(s.quote.total)}<ArrowRight/></button>}
      <Composer text={prompt} setText={T} send={send} busy={busy||thinking} active={!modal&&(mobile||large||!window.matchMedia("(max-width: 940px)").matches)}
        reply={chat.at(-1)?.user?"":chat.at(-1)?.text||""}/>
      <button className="footlink" onClick={()=>M("Tool activity")}><ShieldCheck/>View tool activity <ArrowRight/></button>
    </div>
  </aside>
 </main>
 <button className="solid chatOpen" onClick={()=>B(true)}><MessageCircle/>Ask Genie</button>
 {modal?<Modal title={label[modal]||modal} close={close}>
   {modal==="Preferences"&&<Preferences s={s} onSaved={saved} logout={logout}/>}
   {modal==="Dish details"&&<><div className="art tone2 rounded-2xl"><Food dish={focus}/></div>
     <h3 className="mt-4">{focus.name} · {money(focus.price)}</h3><p>{focus.cuisine} · {focus.id} · {focus.eta} min</p>
     <div className="box"><p>Diet · {focus.veg_type}{focus.jain_friendly?" · Jain friendly":""}</p><p>Spice · {focus.spice_level}/5</p><p>Listed allergens · {names(focus.allergens)||"None listed"}</p><p>Prep {focus.prep_minutes} min + travel {focus.eta-focus.prep_minutes} min</p></div>
     <div className="row"><button className="bordered" onClick={()=>openMenu(focus.restaurant_id)}>See menu</button>{controls(focus)}</div></>}
   {modal==="Cart"&&(!count?<div className="empty"><ShoppingBag/><h3>Your cart is empty</h3><button className="bordered" onClick={close}>Browse dishes</button></div>:<>
    <div className="row"><h3>{s.items[0].restaurant}</h3><button aria-label="Clear cart" onClick={()=>run("clear_cart")}><Trash2/></button></div>
    {s.items.map(d=><div key={d.id} className="row line"><div><b>{d.name}</b><small>{money(d.price)} each · {d.id}</small><small>Allergens · {names(d.allergens)||"None listed"}</small></div>{controls(d)}</div>)}
    <button className="textlink" onClick={()=>openMenu(s.items[0].restaurant_id)}>Add more from this restaurant <ArrowRight/></button>
    <div className="box"><div className="row"><span>{s.address} · {s.city}</span><span>{s.quote.minutes??"—"} min</span></div><div className="row mt-3"><h3>Total</h3><h3>{money(s.quote.total)}</h3></div></div>
    {s.blocked&&<p className="warn">{s.blocked}</p>}
    {pending?<><p>{pending.required===2?"Above ₹2,000. Two separate approvals required. ":""}Review valid until {new Date(pending.expires*1000).toLocaleTimeString()}.</p>
      <button className="solid wide my-3" disabled={busy||!!s.blocked||pending.approvals===pending.required} onClick={async()=>{const r=await run("approve",{id:pending.id,step:pending.approvals+1});if(r.placed){M("Orders");notify("Order placed.")}else if(r.error)await run("discard")}}>
       {pending.approvals===pending.required?"Approved for MCP":pending.required===2&&!pending.approvals?"Approve total · 1 of 2":pending.required===2?"Confirm order · 2 of 2":"Confirm order"}</button>
      {pending.approvals+1===pending.required&&<button className="textlink mx-auto" onClick={()=>run("approve",{id:pending.id,step:pending.approvals+1,external:true})}>Approve for external MCP client only</button>}
      <button className="textlink mx-auto mt-3" onClick={()=>run("discard")}>Discard review</button>
    </>:<button className="solid wide" disabled={!!s.blocked} onClick={()=>run("request_confirmation")}>Review order <ArrowRight/></button>}
    <small className="mt-3 text-center">Simulation only. No payment or delivery.</small></>)}
   {modal==="Orders"&&<><p>Delivery times are simulated. You can cancel within two minutes of placing an order.</p>
     {!s.orders.length&&<div className="empty"><ReceiptText/>No orders yet</div>}{s.orders.map(o=><div key={o.id} className="box">
       <div className="row gap-2"><h3>{o.items[0].restaurant}</h3><strong className="text-emerald-800">{o.status}</strong></div>
       <small>{o.id} · {o.address} · {o.city} · {money(o.total)} · {o.minutes} min</small>
       {o.items.map(i=><p key={i.id}>{i.qty} × {i.name}</p>)}
       {["Placed","Confirmed"].includes(o.status)&&<button className="textlink mt-3" onClick={()=>run("cancel_order",{order_id:o.id})}>Cancel order</button>}</div>)}</>}
   {modal==="Tool activity"&&<Activity chat={chat}/>}
   {modal==="My account"&&<Connections s={s} chat={chat} logout={logout}/>}
   {alert}
 </Modal>:alert}
 </>
}
createRoot(document.getElementById("root")).render(<App/>)
