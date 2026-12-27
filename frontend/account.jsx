import React,{useState} from "react"
import {ArrowRight,ShieldCheck,MapPin,Mail,KeyRound} from "lucide-react"
import {Food} from "./food"

export async function api(path,method="GET",body){
 const r=await fetch("/api/v1/"+path,{method,headers:{"Content-Type":"application/json","X-Twiggy":"web"},
  body:body===undefined?undefined:JSON.stringify(body)})
 const data=await r.json().catch(()=>({}))
 if(!r.ok){
   if(r.status===401&&!path.startsWith("auth/")&&path!=="state")location.reload()
   const detail=data.detail
   const err=new Error(typeof detail==="string"?detail:detail?.[0]?.msg||"Unable to reach the service. Please retry.")
   err.status=r.status;throw err
 }
 return data
}

export function Account({brand}){
 const [page,setPage]=useState("login"),[name,setName]=useState(""),[email,setEmail]=useState("")
 const [pass,setPass]=useState(""),[code,setCode]=useState(""),[local,setLocal]=useState(false)
 const [note,setNote]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false)
 const labels={login:"Sign in",register:"Create account",verify:"Verify email",resend:"Send verification code",forgot:"Get reset code",reset:"Reset password"}
 const verification=["verify","reset"].includes(page)
 function show(v){setPage(v);setNote("");setError("");setCode("");if(v!=="verify")setPass("")}
 async function tryDemo(){
   setBusy(true);setError("")
   try{await api("auth/demo","POST");location.reload()}
   catch(e){setError(e.message)}
   finally{setBusy(false)}
 }
 async function submit(e,action=page){
   e.preventDefault();setBusy(true);setError("");setNote("")
   try{
    const r=await api("auth/account/"+action,"POST",{name,email,password:pass,code})
    if(r.authenticated){location.reload();return}
    if(r.reset){show("login");setNote("Your password changed. Sign in again.");return}
    setLocal(r.local);show(action==="forgot"?"reset":"verify")
    setNote("If the account is eligible, a code is ready. It expires in 15 minutes.")
   }catch(e){setError(e.message)}finally{setBusy(false)}
 }
 return <main className="entry">
   <div className="entryLogo">{brand}</div>
   <div className="entryBody">
    <section className="cover">
     <div className="label"><MapPin/> SIX CITIES · 120 RESTAURANTS</div>
     <h1>Your next meal,<br/><i>your way.</i></h1>
     <p>Find a dish that fits your taste, your budget and your schedule.</p>
     <Food hero/>
    </section>
    <section className="login pad">
     <h2>{page==="login"?"Welcome back":labels[page]}</h2>
     {["login","register"].includes(page)&&<div className="tabs">{["login","register"].map(k=><button key={k} aria-pressed={k===page} onClick={()=>show(k)}>{labels[k]}</button>)}</div>}
     <form onSubmit={submit} className="space-y-4 mt-5">
       {page==="register"&&<label>Your name<input required maxLength="60" autoComplete="name" value={name} onChange={e=>setName(e.target.value)}/></label>}
       <label>Email address<input autoComplete="email" type="email" required maxLength="254" readOnly={verification} placeholder="you@example.com" value={email} onChange={e=>setEmail(e.target.value)}/></label>
       {note&&<p role="status">{note}</p>}
       {verification&&<>
          {local&&<div className="box text-sm">Local inbox · Open <b>.local/mailbox.txt</b> in your Twiggy-Genie folder to find the latest code.</div>}
          <label>Verification code<input required autoComplete="one-time-code" value={code} onChange={e=>setCode(e.target.value)}/></label></>}
       {!["forgot","resend"].includes(page)&&<label>{page==="reset"?"New password":"Password"}<input type="password" minLength={page==="login"?1:15} required maxLength="128" autoComplete={page==="login"?"current-password":"new-password"} value={pass} onChange={e=>setPass(e.target.value)}/>{page!=="login"&&<small>Use a passphrase of at least 15 characters.</small>}</label>}
       {error&&<p role="alert" className="warn">{error}</p>}
       <button className="solid wide" disabled={busy}>{busy?"Please wait…":labels[page]}<ArrowRight/></button>
     </form>
     <div className="row mt-3">
       {page==="login"?<><button className="textlink" onClick={()=>show("forgot")}>Forgot password?</button><button className="textlink" onClick={()=>show("resend")}>Verify email</button></>:<button className="textlink" onClick={()=>show("login")}>Back to sign in</button>}
       {verification&&<button className="textlink" disabled={busy} onClick={e=>submit(e,page==="verify"?"resend":"forgot")}>Resend code</button>}
     </div>
     {page==="login"&&<div className="demoEntry">
       <button className="bordered wide" disabled={busy} onClick={tryDemo}>Try a live demo <ArrowRight/></button>
       <small>Private 1-hour demo · No email needed · Use sample details only</small>
     </div>}
     <div className="trust"><ShieldCheck size={18}/>You review every order before checkout.</div>
    </section>
   </div>
   <p className="text-xs text-stone-500 mt-5">Twiggy Genie · India AI Open · Simulated checkout and delivery</p>
 </main>
}

export function Preferences({s,onSaved,logout}){
 const [form,set]=useState({diet:s.diet||"any",allergens:s.allergens||[],budget:s.budget??"",
   city:s.city||"Bengaluru",address:s.address||"",lat:s.lat??s.centres.Bengaluru[0],lng:s.lng??s.centres.Bengaluru[1]})
 const [error,E]=useState(""),[saving,S]=useState(false)
 const update=patch=>set(v=>({...v,...patch}))
 async function save(e){
   e.preventDefault();S(true)
   try{
    await api("profile","PUT",{...form,lat:Number(form.lat),lng:Number(form.lng),budget:form.budget===""?null:Number(form.budget)})
    await onSaved()
   }catch(e){E(e.message)}finally{S(false)}
 }
 return <form className="space-y-4" onSubmit={save}>
  <label>Delivery city<select value={form.city} onChange={e=>{let city=e.target.value;update({city,lat:s.centres[city][0],lng:s.centres[city][1],address:""})}}>{s.cities.map(c=><option key={c}>{c}</option>)}</select></label>
  <label>Address or landmark<input value={form.address} required maxLength={160} placeholder="Home, office or a nearby landmark" onChange={e=>update({address:e.target.value})}/></label>
  <details><summary>Delivery coordinates</summary>
    <div className="grid grid-cols-2 gap-3">{["lat","lng"].map(k=><label key={k}>{k==="lat"?"Latitude":"Longitude"}<input type="number" step="any" required value={form[k]} onChange={e=>update({[k]:e.target.value})}/></label>)}</div>
  </details>
  <small>ETA uses the city centre until you set coordinates. An address label alone does not set your location.</small>
  <label>Diet<select value={form.diet} onChange={e=>update({diet:e.target.value})}>
    <option value="any">All food</option><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="egg">Eggetarian</option><option value="nonveg">Non-vegetarian inclusive</option>
  </select></label>
  <fieldset><legend>Exclude listed allergens</legend><div className="chips mt-2">{s.allergensList.map(a=>{
    const on=form.allergens.includes(a)
    return <button type="button" key={a} className={on?"on":""} aria-pressed={on} onClick={()=>update({allergens:on?form.allergens.filter(x=>x!==a):[...form.allergens,a]})}>{a.replace("_"," ")}</button>
  })}</div></fieldset>
  <label>Maximum order total (₹)<input type="number" min="1" max="1000000" value={form.budget} placeholder="No limit" onChange={e=>update({budget:e.target.value})}/></label>
  <small>Only declared allergens can be checked. Confirm ingredients and cross-contact with the restaurant.</small>
  {error&&<p role="alert" className="warn">{error}</p>}
  <button className="solid wide" disabled={saving}>{s.onboarding?"Start exploring":"Save preferences"}</button>
  <button type="button" className="textlink mx-auto" onClick={logout}>Sign out of {s.account.email.endsWith("@guest.twiggy.invalid")?"demo":s.account.email}</button>
 </form>
}

export function Connections({s,chat,logout}){
 const [token,K]=useState(""),[scope,Q]=useState("read"),[note,N]=useState("")
 async function manage(create){
    K("")
    try{
        const result=await api("auth/mcp-token"+(create?"?scope="+scope:""),create?"POST":"DELETE")
        K(result.token||"");N(create?"Expires in one hour. Copy it now and keep it private.":"All tool credentials revoked.")
    }catch(e){N(e.message)}
 }
 return <>
  <h3>{s.account.name}</h3><p>{s.account.email.endsWith("@guest.twiggy.invalid")?"Temporary demo · 1 hour":s.account.email}</p>
  <div className="box"><b>Chat → MCP tools → Commerce checks</b>
    <p>{s.model?"Gemini extracts preferences from chat text. Keep personal details out of messages.":"Local language rules are active. Add a Gemini API key on the server to enable model-assisted search."}</p>
    <p>Totals, listed allergens and approval are checked by FastAPI. Orders simulate delivery without payment.</p>
  </div>
  <details><summary>Connect an MCP client</summary>
   <p>Use Streamable HTTP at {location.origin}/mcp. Select the minimum access you need. External checkout always needs your approval in the cart.</p>
   <label>Permission<select value={scope} onChange={e=>{Q(e.target.value);K("");N("")}}>
    <option value="read">Read menus, profile, cart and orders</option>
    <option value="cart">Read and manage cart</option>
    <option value="order">Manage cart, place approved orders and cancel</option>
   </select></label>
   <div className="row my-4"><button className="bordered" onClick={()=>manage(true)}>Create token</button><button className="textlink" onClick={()=>manage(false)}>Revoke all</button></div>
   <small>{note}</small>{token&&<code className="break-all select-all">Bearer {token}</code>}
  </details>
  <button className="solid wide mt-4" onClick={logout}>Sign out</button>
 </>
}
