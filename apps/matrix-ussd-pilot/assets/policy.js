(function(root){'use strict';
 function clean(v){return v.normalize('NFKC').replace(/[\u0660-\u0669]/g,x=>String(x.charCodeAt(0)-0x660)).replace(/[\u06f0-\u06f9]/g,x=>String(x.charCodeAt(0)-0x6f0)).replace(/[\s\u2010-\u2015\u2212-]/g,'');}
 function valid(pin,network){return /^[0-9]+$/.test(pin)&&(network==='digicel'?pin.length===13:network==='vodafone'?pin.length===15:network==='bmobile'&&pin.length>=12&&pin.length<=20);}
 function candidates(text,network){
  const names=[['digicel',/digicel/i],['vodafone',/vodafone/i],['bmobile',/bmobile|topkad/i]].filter(x=>x[1].test(text)).map(x=>x[0]);
  if(names.length===1&&names[0]!==network)throw Error('This image appears to be for '+names[0]+'. Select that network and scan again.');
  const positive=/\b(?:pin(?:\s+(?:number|no|code))?|code|voucher(?:\s+(?:number|no|code))?|recharge|top[ -]?up|security\s+code)\b/ig;
  const negative=/\b(?:serial|s\/?n|batch|expiry|expires|telephone|phone|helpline|hotline|customer|balance|mobile\s+number|reference|receipt|transaction|meter|amount)\b/ig;
  let labelled=[],unlabelled=[],previous=null;
  for(const line of text.split(/\r?\n/)){
   const marks=[...line.matchAll(positive)].map(m=>({end:m.index+m[0].length,pin:true})).concat([...line.matchAll(negative)].map(m=>({end:m.index+m[0].length,pin:false}))).sort((a,b)=>a.end-b.end);
   const matches=[...line.matchAll(/(?<![\p{L}\p{N}*#])\p{Nd}(?:[\p{Nd}\p{Zs}\t\u2010-\u2015\u2212-]*\p{Nd})?(?![\p{L}\p{N}*#])/gu)];
   for(const m of matches){const pin=clean(m[0]);if(!valid(pin,network))continue;const before=marks.filter(x=>x.end<=m.index);const marker=before.length?before[before.length-1].pin:/^[0-9]+$/.test(clean(line))?previous:null;if(marker===true)labelled.push(pin);else if(marker===null&&!marks.length)unlabelled.push(pin);}
   previous=!matches.length&&marks.length?marks[marks.length-1].pin:null;
  }
  return [...new Set(labelled.length?labelled:unlabelled)];
 }
 function command(pin,network){if(!valid(pin,network))throw Error('Check the voucher digits and network.');return '*121*'+pin+'#';}
 const networks=Object.freeze({digicel:'Digicel',vodafone:'Vodafone',telikom:'Telikom'});
 function enquiry(network,kind){
  if(!Object.hasOwn(networks,network))return null;
  if(kind==='airtime')return {label:'Check main credit',command:'*120#',network:networks[network]};
  if(kind==='bundles'&&network==='digicel')return {label:'Check data and bundles',command:'*130#',network:networks[network]};
  if(kind==='number'&&network==='vodafone')return {label:'Check your mobile number',command:'*100#',network:networks[network]};
  return null;
 }
 const api={clean,valid,candidates,command,enquiry};if(typeof module==='object')module.exports=api;else root.MxVoucher=api;
})(typeof window==='object'?window:this);
