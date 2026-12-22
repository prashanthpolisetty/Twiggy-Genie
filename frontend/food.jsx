import React from "react"

// Original, deterministic food illustrations. Each icon is representative of a dish family.
function Sprinkle({n=34,seed=1,colors=["#276635","#568a34","#ac301a","#fff1b3"],rice=false}){
  let v=seed+9
  const rand=()=> (v=v*16807%2147483647)/2147483647
  return Array.from({length:n},(_,i)=>{
    const a=rand()*6.283, r=Math.sqrt(rand())*70
    return <rect key={i} x={-4} y={-2} width={rice?12:4+rand()*6} height={rice?4:3+rand()*3} rx="2"
      fill={colors[i%colors.length]} transform={'translate('+Math.cos(a)*r+' '+Math.sin(a)*r*.82+') rotate('+rand()*360+')'}/>
  })
}
function Mint({x,y,a=0}){
  return <g transform={'translate('+x+' '+y+') rotate('+a+')'}>
    {[0,105,238].map(i=><g key={i} transform={'rotate('+i+')'}>
      <path d="M0 0 Q-11 -14 4 -23 Q16 -8 0 0" fill={i===105?"#3d822d":"#246535"}/>
      <path d="M0 0 L4 -17" stroke="#9db448" strokeWidth="1.5"/></g>)}
  </g>
}
function Side({x,y,c}){
  return <g transform={'translate('+x+' '+y+')'}>
    <circle cy="5" r="27" fill="#472c1e" opacity=".24"/><circle r="27" fill="#fffcf1"/>
    <circle r="23" fill={c}/><circle r="21" fill="none" stroke="#682307" opacity=".19" strokeWidth="3"/>
    <Mint x={0} y={0} a={-20}/><path d="M-16 2 Q-10 19 9 13" stroke="#ffeaba" strokeWidth="2" fill="none"/>
  </g>
}

export function Food({dish,hero=false}){
  const name=dish?.name || "paneer bowl"
  const roll=/dosa|roll/i.test(name), sweet=/jamun|brownie|rasmalai|custard|chikki/i.test(name)
  const balls=/vada|idli|puri|bhature/i.test(name)
  const bun=/dabeli|pav bhaji/i.test(name)
  const curry=/paneer|dal |crab|prawn|chole|butter|masala|manchurian|rogan/i.test(name) && !/biryani/i.test(name)
  const seed=Number(dish?.id.slice(1))||3
  const tone=sweet?"#b45b2b":roll?"#628846":curry?"#ca4b16":"#e39225"
  return <svg aria-hidden="true" viewBox="-155 -109 310 218" className={hero?"feast":"food"}>
    {hero&&<><path d="M-145 55Q-139 35 -117 32M-146 37L-129 24M92 -84q18 1 23 16M102 -92l20 13" stroke="#d66326" strokeWidth="4" strokeLinecap="round" fill="none"/>
      <path fill="#fff9e7" d="M-120-79q1 17 16 18-15 2-16 18-2-16-16-18 15-1 16-18M132 10q0 14 13 15-12 0-13 14-1-14-12-14 12-2 12-15"/></>}
    <g transform="rotate(-13)">
      <ellipse rx="105" ry="95" cy="9" fill="#662807" opacity=".12"/>
      <ellipse rx="105" ry="95" cy="4" fill="#e1ceb0"/>
      <ellipse rx="105" ry="95" fill="#fffdf4"/>
      <ellipse rx="96" ry="86" fill="none" stroke={hero?"#2c7163":"#dbc8a9"} strokeWidth="2"/>
      <ellipse rx="87" ry="78" fill="#f1e5cb"/>
      <ellipse rx="81" ry="72" fill={tone}/>
      {roll ? <>
        <path d="M-72-42L58-58Q88 12 63 53L-70 65Q-90 12-72-42" fill="#457b36"/>
        {[-25,20].map(y=><g key={y} transform={'translate(0 '+y+') rotate(-10)'}>
          <rect x="-79" y="-24" width="156" height="51" rx="20" fill="#91421b"/>
          <rect x="-80" y="-27" width="156" height="47" rx="16" fill="#f3aa3d"/>
          <path d="M-68-20Q-25-28 65-14L57-7 -67-6Z" fill="#ffdb73"/>
          <ellipse cx="65" cy="-1" rx="14" ry="22" fill="#ffe492"/><ellipse cx="67" rx="10" ry="16" fill="#a34318"/>
          <g transform="scale(.82 .32)"><Sprinkle colors={["#c45a17","#f9d46d","#d77520"]}/></g>
        </g>)}
      </> : sweet || balls ? <>
        <Sprinkle colors={["#ffe8aa","#ffbc50"]}/>
        {[[0,0],[-49,0],[49,0],[25,40],[-25,40],[25,-40],[-25,-40]].map(([x,y],i)=><g key={i} transform={'translate('+x+' '+y+')'}>
          <circle r="24" cy="3" fill="#71361e" opacity=".55"/><circle r="23" fill={sweet?"#822c18":/idli/i.test(name)?"#fff9dd":"#c66217"}/>
          <circle r="20" cy="-3" fill={sweet?"#ad451c":/idli/i.test(name)?"#fffdf0":"#ee9424"}/>
          <path d="M-16 -6Q-12-20 4-18" stroke="#fff3c4" strokeWidth="4" opacity=".6" fill="none" strokeLinecap="round"/>
          {/vada/i.test(name)&&<circle r="7" fill="#894721"/>}
        </g>)}
        <Sprinkle n={20} colors={["#84a02b","#ffd485"]}/>
      </> : bun ? <>
        <ellipse rx="77" ry="69" fill="#b33711"/><Sprinkle n={95}/>
        {[-38,24].map((x,i)=><g key={i} transform={'translate('+x+' '+(-10+i*20)+') rotate(16)'}>
          <rect x="-36" y="-29" rx="15" width="73" height="75" fill="#873511"/>
          <path d="M-36 22Q-12 36 37 22" stroke="#50a341" strokeWidth="9"/>
          <rect x="-37" y="-38" width="75" height="65" rx="18" fill="#ffcf76"/>
          <rect x="-34" y="-37" width="69" height="55" rx="18" fill="#cf641c"/>
          <path d="M-28 6Q-35-34 15-30" stroke="#fba241" strokeWidth="7" fill="none"/>
          <g transform="scale(.4)"><Sprinkle n={18} colors={["#fcda8f"]}/></g>
        </g>)}
      </> : <>
        {hero&&<path d="M-11-71Q-83-65-82 7Q-71 61-25 68Q22 38 36-42Z" fill="#fff1b7"/>}
        {!curry&&<Sprinkle n={206} seed={seed} rice colors={["#fff2bd","#f69a22","#ffcd59","#f5e4a2","#d15a11"]}/>}
        {curry&&<path d="M-67 20C-120-27 46-81 65-17S-27 55-34 12Q-49-33 34-20" stroke="#ffda97" strokeWidth="5" fill="none"/>}
        {(hero?[[31,-40],[8,-22],[44,-9],[20,11],[52,22],[25,43],[-10,41]]:[[-37,-31],[2,-43],[40,-29],[-51,5],[-17,0],[18,-4],[49,9],[27,37],[-12,42],[-41,34]]).map(([x,y],i)=>
          <g key={i} transform={'translate('+x+' '+y+') rotate('+(i*53)+')'}>
            <rect x="-14" y="-12" rx="5" width="28" height="28" fill="#a4360e"/>
            <rect x="-13" y="-15" rx="5" width="27" height="26" fill={curry?"#ffad35":"#d55715"}/>
            <rect x="-11" y="-13" width="19" height="20" rx="3" fill={curry?"#ffda72":"#ea8623"}/>
            <path d="M-9-5l4 -3m4 9l4-3" stroke="#ae4812" strokeWidth="3"/>
          </g>)}
        {hero&&<g transform="translate(-33 -7) scale(.65 .96)"><Sprinkle n={149} rice colors={["#fff9db","#edbd6b","#ffdc92"]}/></g>}
        <Sprinkle seed={seed} n={60} colors={["#39853d","#fbbc31","#fff7d1","#802809"]}/>
        <Mint x={1} y={-4}/><Mint x={-38} y={37} a={32}/>
      </>}
    </g>
    {!sweet&&<Side x={83} y={49} c={roll||balls?"#fcda9f":"#8fa82d"}/>}
    {hero&&<><Side x={-86} y={-46} c="#fffcdd"/><Mint x={-114} y={69}/><Mint x={112} y={-37} a={60}/>
      <g transform="translate(-76 60) rotate(36)"><path d="M-29 0A29 29 0 0 0 29 0Z" fill="#fffab7" stroke="#7c9d23" strokeWidth="4"/>
        <path d="M-15 0L0 21 14 0" stroke="#fbc043" strokeWidth="5" fill="none"/></g></>}
  </svg>
}
