export function safeSourceUrl(value:unknown):string|null{
 if(typeof value!=='string')return null
 const url=value.trim()
 if(!/^https?:\/\//i.test(url)||/[\s\x00-\x1f\x7f]/.test(url))return null
 try{
  const parsed=new URL(url)
  return parsed.protocol==='http:'||parsed.protocol==='https:'?url:null
 }catch{
  return null
 }
}
