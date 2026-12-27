import React,{useEffect,useRef,useState} from "react"
import {ArrowUp,Mic,Square,Volume2} from "lucide-react"

// Speech services vary by device. The only route to the server is an explicit
// Send from the ordinary, editable text field. Speech never approves a cart.
export function Composer({text,setText,send,busy,reply,active}){
 const [lang,setLang]=useState("en-IN")
 const [listening,listen]=useState(false),[reading,read]=useState(false)
 const [hint,notify]=useState(""),[options,show]=useState(false)
 const mic=useRef(null),speech=useRef(null),input=useRef(null)
 const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition
 const synth=window.speechSynthesis

 function stopVoice(){
   const session=mic.current
   mic.current=null
   if(session) session.abort()
   if(speech.current){speech.current=null;synth?.cancel()}
 }
 useEffect(()=>()=>{
   stopVoice()
 },[])
 useEffect(()=>{
   if(!active||busy){
     stopVoice()
     listen(false);read(false);show(false);notify("")
   }
 },[active,busy])
 useEffect(()=>{
   function onHide(){
     if(document.hidden){stopVoice();listen(false);read(false);notify("")}
   }
   document.addEventListener("visibilitychange",onHide)
   return ()=>document.removeEventListener("visibilitychange",onHide)
 },[])

 function dictate(){
   if(listening){stopVoice();listen(false);notify("Stopped. You can type instead.");return}
   if(!Recognition){notify("Voice input is unavailable in this browser. Type your request below.");return}
   stopVoice();read(false)
   try{
     const session=new Recognition()
     mic.current=session
     session.lang=lang
     session.continuous=false
     session.interimResults=false
     session.onresult=event=>{
       if(mic.current!==session)return
       const words=event.results[0][0].transcript.trim()
       const draft=(text+" "+words).trim()
       if(draft.length>400){notify("Too long. Try a shorter request.");return}
       setText(draft);notify("Check the text, then press Send.")
     }
     session.onerror=event=>{
       if(mic.current!==session)return
       notify(event.error==="not-allowed"?"Microphone access is off. You can type instead.":"Couldn’t hear you. Retry or type your request.")
       mic.current=null;listen(false)
     }
     session.onend=()=>{
       if(mic.current!==session)return
       mic.current=null;listen(false);input.current?.focus()
       notify(msg=>msg==="Listening…"?"No speech detected. Try again.":msg)
     }
     session.start();listen(true);notify("Listening…")
   }catch{
     mic.current=null;listen(false);notify("Voice input unavailable. Type your request below.")
   }
 }

 function play(){
   const wasReading=reading
   stopVoice();read(false);notify("")
   if(wasReading)return
   if(!synth||!window.SpeechSynthesisUtterance){notify("Read aloud isn’t available in this browser.");return}
   const line=new SpeechSynthesisUtterance(reply.replaceAll("₹","rupees "))
   line.lang=/[\u0900-\u097f]/.test(reply)?"hi-IN":"en-IN"
   speech.current=line
   line.onend=line.onerror=e=>{
     if(speech.current!==line)return
     speech.current=null;read(false)
     if(e.type==="error")notify("Couldn’t play the reply. You can read it above.")
   }
   read(true);synth.speak(line)
 }

 return <>
  {options&&<div className="voiceOptions">
   <small>Speech may be processed by your browser’s provider. Avoid private details.</small>
   <div className="row">
    <select aria-label="Speech language" value={lang} disabled={listening} onChange={e=>setLang(e.target.value)}>
     <option value="en-IN">English (India)</option>
     <option value="hi-IN">Hindi</option>
    </select>
    <button className="bordered" disabled={busy||!Recognition} onClick={dictate}>
     {listening?<><Square/>Stop</>:<><Mic/>Start speaking</>}
    </button>
   </div>
  </div>}
  {hint&&<small className="speechStatus" role="status">{hint}</small>}
  <form onSubmit={e=>{
    e.preventDefault()
    if(!text.trim()||busy||listening)return
    send(text);setText("");notify("");show(false)
  }}>
   <input ref={input} aria-label="Ask Genie" maxLength={400} placeholder="Ask Genie for a meal…" value={text} disabled={listening} onChange={e=>setText(e.target.value)}/>
   <button type="button" className="voiceIcon" aria-label="Voice ordering" title="Voice ordering" aria-expanded={options}
    disabled={busy} onClick={()=>{
      if(listening){stopVoice();listen(false)}
      notify(!options&&!Recognition?"Voice input is unavailable in this browser. You can still type.":"")
      show(!options)
    }}><Mic/></button>
   <button type="button" className="voiceIcon" aria-label={reading?"Stop reading":"Read latest reply aloud"}
    title="Read latest reply aloud" disabled={!reply||listening||busy} onClick={play}>{reading?<Square/>:<Volume2/>}</button>
   <button type="submit" aria-label="Send message" disabled={!text.trim()||busy||listening}><ArrowUp/></button>
  </form>
 </>
}
