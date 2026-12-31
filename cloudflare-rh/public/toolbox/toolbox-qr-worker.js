// Pinned local decoder, loaded only for the browser fallback. No image upload.
importScripts('/static/ocr/jsqr.js');
self.onmessage=({data})=>{
 try{
  const {pixels,w,h}=data;
  if(!(pixels instanceof Uint8ClampedArray)||!Number.isInteger(w)||!Number.isInteger(h)||w<1||h<1||w>1600||h>1600||pixels.length!==4*w*h)throw Error('输入图片尺寸无效');
  const hit=self.jsQR(pixels,w,h);
  self.postMessage({ok:true,values:hit?[hit.data]:[]});
 }catch(e){self.postMessage({ok:false,error:String(e.message||'识别失败').slice(0,200)})}
};
