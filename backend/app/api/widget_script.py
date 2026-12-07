"""Self-contained vanilla JS floating Thai chat bubble served by /widget/{id}/embed.js."""

import json
from uuid import UUID

_WIDGET_TEMPLATE = """(function(){
  var CFG=__CFG__;
  var KEY="shopai_visitor_"+CFG.channelId;
  var vid=localStorage.getItem(KEY)||("web_"+Math.random().toString(36).slice(2,12));
  localStorage.setItem(KEY,vid);
  var root=document.createElement("div");
  root.id="shopai-widget-root";
  root.style.cssText="position:fixed;bottom:20px;right:20px;z-index:99999;font-family:sans-serif;";
  var btn=document.createElement("button");
  btn.textContent="แชทกับ "+CFG.shopName;
  btn.style.cssText="background:"+CFG.accent+";color:#fff;border:none;border-radius:999px;"
    +"padding:12px 18px;cursor:pointer;font-size:14px;box-shadow:0 6px 20px rgba(0,0,0,.18);";
  var box=document.createElement("div");
  box.style.cssText="display:none;width:340px;height:460px;background:#fff;border-radius:16px;"
    +"border:1px solid #e2e8f0;box-shadow:0 12px 32px rgba(0,0,0,.18);flex-direction:column;"
    +"overflow:hidden;margin-bottom:10px;";
  var hdr=document.createElement("div");
  hdr.style.cssText="background:"+CFG.accent+";color:#fff;padding:12px 14px;font-weight:600;"
    +"display:flex;justify-content:space-between;align-items:center;";
  var ttl=document.createElement("span");ttl.textContent=CFG.shopName;hdr.appendChild(ttl);
  var cls=document.createElement("button");cls.textContent="X";
  cls.style.cssText="background:none;border:none;color:#fff;font-size:16px;cursor:pointer;";
  hdr.appendChild(cls);
  var log=document.createElement("div");
  log.style.cssText="flex:1;overflow-y:auto;padding:12px;background:#f8fafc;display:flex;"
    +"flex-direction:column;gap:8px;font-size:13px;";
  var frm=document.createElement("form");
  frm.style.cssText="display:flex;gap:6px;padding:10px;border-top:1px solid #e2e8f0;";
  var inp=document.createElement("input");inp.placeholder="พิมพ์คำถามที่นี่...";
  inp.style.cssText="flex:1;padding:8px 10px;border:1px solid #cbd5e1;border-radius:8px;";
  var snd=document.createElement("button");snd.type="submit";snd.textContent="ส่ง";
  snd.style.cssText="background:"+CFG.accent+";color:#fff;border:none;border-radius:8px;"
    +"padding:0 14px;cursor:pointer;";
  frm.appendChild(inp);frm.appendChild(snd);
  box.appendChild(hdr);box.appendChild(log);box.appendChild(frm);
  root.appendChild(box);root.appendChild(btn);document.body.appendChild(root);
  function addMsg(role,text){
    var d=document.createElement("div");d.textContent=text;
    d.style.cssText=role==="customer"
      ?"align-self:flex-end;background:"+CFG.accent+";color:#fff;padding:8px 12px;"
        +"border-radius:12px;max-width:80%;"
      :"align-self:flex-start;background:#fff;border:1px solid #e2e8f0;color:#0f172a;"
        +"padding:8px 12px;border-radius:12px;max-width:85%;";
    log.appendChild(d);log.scrollTop=log.scrollHeight;
  }
  function poll(){
    var u=CFG.apiBase+"/widget/"+CFG.channelId+"/messages?visitor_id="+encodeURIComponent(vid);
    fetch(u).then(function(r){return r.ok?r.json():null;}).then(function(data){
      if(!data||!data.items)return;
      log.innerHTML="";
      if(!data.items.length){addMsg("bot",CFG.greeting);return;}
      data.items.forEach(function(m){addMsg(m.role,m.content);});
    }).catch(function(){});
  }
  var timer=null;
  btn.onclick=function(){
    box.style.display="flex";btn.style.display="none";poll();timer=setInterval(poll,4000);
  };
  cls.onclick=function(){
    box.style.display="none";btn.style.display="inline-block";if(timer)clearInterval(timer);
  };
  frm.onsubmit=function(e){
    e.preventDefault();var t=inp.value.trim();if(!t)return;inp.value="";addMsg("customer",t);
    fetch(CFG.apiBase+"/widget/"+CFG.channelId+"/messages",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({visitor_id:vid,text:t})
    }).then(function(){poll();}).catch(function(){});
  };
})();
"""


def render_widget_embed_js(
    *,
    api_base_url: str,
    channel_id: UUID,
    shop_name: str,
    greeting: str,
    accent_color: str,
) -> str:
    """Render an embeddable vanilla JS chat widget script with zero external dependencies."""
    cfg_json = json.dumps(
        {
            "apiBase": api_base_url.rstrip("/"),
            "channelId": str(channel_id),
            "shopName": shop_name,
            "greeting": greeting,
            "accent": accent_color or "#0f766e",
        },
        ensure_ascii=False,
    )
    return _WIDGET_TEMPLATE.replace("__CFG__", cfg_json)
