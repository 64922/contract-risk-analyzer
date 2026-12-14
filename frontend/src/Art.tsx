const seq = (n:number) => Array.from({length:n},(_,i)=>i)

function Court(){
  return <g fill="#f0eee5" stroke="currentColor" strokeWidth="1.1">
    {seq(7).map(i=><g key={i} transform={'translate('+(42+i*55)+' 0)'}>
      <path d="M-17 124h34v6H13l3 111h4v7h-40v-7h4l3-111h-4z"/>
      {seq(10).map(j=><path key={j} strokeWidth={j<4?1.6:.7} d={'M'+(j*2.6-12)+' 131l'+(j*.55-2.6)+' 109'}/>)}
      <path d="M-16 135h32m-32 101h32M-21 118h42v6h-42z"/>
    </g>)}
    <path d="M10 90L207 8l197 82v10H10zM16 100h382v18H16zM14 248h386v8H14zm-7 8h400v9H7z"/>
    <path d="M6 92L207 14l201 78zM36 87l171-65 171 65zM14 104h383M14 115h383"/>
    {seq(47).map(i=><path key={i} d={'M'+(23+i*8)+' 106v7h3v-7z'}/>)}
    {seq(30).map(i=><path key={i} opacity=".48" d={'M'+(49+i*5.25)+' '+(85-i*2)+'h'+(316-i*10.5)}/>)}
    <circle cx="207" cy="61" r="21"/><path d="M207 46v29m-12-19h24m-17 19h10M195 56l-6 11h12zM219 56l-6 11h12z"/>
  </g>
}
function Scan(){
  return <g transform="translate(212 136)" fill="none" stroke="currentColor">
    {seq(6).map(i=><circle key={i} r={46+i*22} opacity={.8-i*.11} strokeDasharray={i%2?'3 6':'none'}/>)}
    {seq(90).map(i=><path key={i} transform={'rotate('+i*4+')'} d="M0 -115v6" opacity=".65"/>)}
    <g className="sweep"><path d="M0 0L-86 -86A122 122 0 0 1 0 -122Z" fill="url(#beam)" stroke="none"/><path d="M0 0V-122"/></g>
    <path d="M0-58L47-40V0Q45 37 0 57Q-45 37-47 0V-40Z" fill="#0e3648" strokeWidth="2"/>
    <path d="M-20-2l14 15 26-28" strokeWidth="5"/>
    {[[94,24],[-73,-59],[-50,87]].map(([x,y])=><circle key={x} cx={x} cy={y} r="4" fill="currentColor"/>)}
  </g>
}
function Folder(){
 return <g transform="translate(76 42) rotate(-10 122 97)">
  <path fill="#6851de" d="M0 40Q0 22 18 22H88L110 43H225Q246 43 246 60V195H0Z"/>
  {[14,-2].map(a=><g key={a} transform={'rotate('+a+' 125 120)'}>
   <rect x="39" y="2" width="172" height="176" rx="12" fill={a>0?'#b9c8fe':'white'}/>
   <path stroke="#a6ade7" strokeWidth="7" strokeLinecap="round" d="M62 28h45m-45 20h127M62 67h94"/>
  </g>)}
  <path fill="url(#glass)" stroke="white" d="M0 87Q0 70 18 70H236Q254 70 252 88L243 191Q242 206 224 206H16Q0 206 0 190Z"/>
  <path stroke="white" strokeWidth="7" fill="none" strokeLinecap="round" d="M105 137l14 14 29-32"/>
  <path fill="white" d="M270 0q0 27 26 27-26 0-26 27 0-27-27-27 27 0 27-27"/>
 </g>
}
export function Art({mode}:{mode:string}){
 return <svg aria-hidden="true" viewBox="0 0 420 270" className="art">
  <defs>
   <linearGradient id="glass" x2="1" y2="1"><stop stopColor="#90d9ff" stopOpacity=".9"/><stop offset=".65" stopColor="#8c89ff"/><stop offset="1" stopColor="#6652de"/></linearGradient>
   <linearGradient id="beam"><stop stopColor="#50eaff" stopOpacity="0"/><stop offset="1" stopColor="#50eaff" stopOpacity=".45"/></linearGradient>
  </defs>
  {mode==='A'?<Court/>:mode==='B'?<Scan/>:<Folder/>}
 </svg>
}