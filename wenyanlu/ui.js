"use strict";
const defaults=JSON.parse(document.getElementById("model-defaults").textContent);
const el=id=>document.getElementById(id);
let search=null;
function message(text,error=false){el("message").textContent=text;el("message").dataset.error=String(error)}
function clearSearch(){
  search=null;el("choices").hidden=true;el("list").replaceChildren();el("report").hidden=true;message("");
}
let active={provider:"offline"};
const profiles=new Map();
let profilesLoaded=false;
let loadingProfiles=false;
let canRememberKey=false;

function route(){
  const api=location.hash==="#api";
  el("research").hidden=api; el("api").hidden=!api;
  el("nav-report").setAttribute("aria-current",api?"false":"page");
  el("nav-api").setAttribute("aria-current",api?"page":"false");
  document.title=(api?"模型 API 接入":"导师调研")+" · 问研录";
  if(api && !profilesLoaded) loadProfiles();
}
function connectionStatus(text,error=false){
  el("test-status").textContent=text;el("test-status").dataset.error=String(error);
}
function renderProfiles(selectedId){
  const picker=el("saved-profile");
  picker.replaceChildren(new Option("新建配置",""));
  for(const item of profiles.values()){
    picker.add(new Option(item.label+" · "+item.model,item.id));
  }
  picker.value=selectedId;
  el("delete-profile").hidden=!picker.value;
  el("save-profile").textContent=picker.value?"更新本机配置":"保存到本机";
}
async function loadProfiles(){
  if(loadingProfiles) return;
  loadingProfiles=true;
  try{
    const response=await fetch("/api/profiles",{cache:"no-store"});
    if(!response.ok) throw new Error();
    const result=await response.json();
    canRememberKey=result.can_remember_key===true;
    el("remember-key").disabled=!canRememberKey;
    for(const item of result.profiles) profiles.set(item.id,item);
    renderProfiles(el("saved-profile").value);
    profilesLoaded=true;
    updateKeyHint();
  }catch{
    connectionStatus("暂时无法读取本机配置。仍可填写本次使用的接口。",true);
  }finally{loadingProfiles=false;}
}
function selectedProfile(){
  return profiles.get(el("saved-profile").value);
}
function sameTarget(item){
  return item && item.provider===el("provider").value && item.protocol===el("protocol").value
    && item.base===el("base").value.trim();
}
function updateKeyHint(){
  const saved=selectedProfile();
  const reusable=sameTarget(saved) && saved.has_key;
  el("hint").textContent=reusable?"留空即可使用该配置的钥匙串密钥。取消勾选并更新配置可移除已存密钥。":
    profilesLoaded && !canRememberKey ? "此设备仅保存配置。密钥可在使用时填写，本机免鉴权服务可留空。" :
    "密钥默认仅在本次使用。本机免鉴权服务可留空。";
  el("key").placeholder=reusable?"使用钥匙串中保存的密钥":"";
}
function settings(){
  const provider=el("provider").value, offline=provider==="offline";
  el("api-fields").hidden=offline;el("test-model").hidden=offline;
  el("model").required=!offline;el("base").required=!offline;
  el("key").value="";
  el("model").value=defaults[provider]?.model||"";
  el("base").value=defaults[provider]?.base||"";
  el("protocol").value=provider==="anthropic"?"messages":"chat";
  el("protocol").disabled=provider!=="custom";
  el("remember-key").checked=false;
  el("remember-key").disabled=!canRememberKey;
  updateKeyHint();
  connectionStatus("");
}
function selectProfile(){
  const item=selectedProfile();
  el("provider").value=item?.provider||"custom";
  settings();
  el("profile-label").value=item?.label||"";
  if(item){
    el("base").value=item.base;
    el("model").value=item.model;
    el("protocol").value=item.protocol;
    el("remember-key").checked=canRememberKey && item.has_key;
  }
  renderProfiles(item?.id||"");
  updateKeyHint();
}
function modelInputs(){
  const saved=selectedProfile();
  return {provider:el("provider").value,model:el("model").value.trim(),
    protocol:el("protocol").value,base:el("base").value.trim(),key:el("key").value.trim(),
    profile_id:sameTarget(saved)?saved.id:""};
}
function validateConnection(saving=false){
  const value=modelInputs(), offline=value.provider==="offline", saved=selectedProfile();
  for(const id of ["key","base","model","profile-label"]) el(id).setCustomValidity("");
  if(!offline){
    if(!value.model) el("model").setCustomValidity("请输入模型 ID。");
    if(saving && !el("profile-label").value.trim()) el("profile-label").setCustomValidity("请为配置命名。");
    try{
      const u=new URL(value.base);
      const local=["localhost","127.0.0.1","[::1]"].includes(u.hostname);
      if(u.username||u.password||u.search||u.hash||!(u.protocol==="https:"||(u.protocol==="http:"&&local)))
        throw new Error();
      const hasKey=value.key || (value.profile_id && saved.has_key);
      const needsKey=saving ? el("remember-key").checked : !(local && value.provider==="custom");
      if(needsKey && !hasKey) el("key").setCustomValidity("请填写此接口的 API Key。");
    }catch{el("base").setCustomValidity("请输入 HTTPS 接口地址，本机服务也支持 HTTP。");}
  }
  return el("api-form").reportValidity();
}
function applyModel(value){
  active=value;
  const saved=profiles.get(value.profile_id);
  const label=saved?.label || el("provider").selectedOptions[0].textContent;
  el("applied-model").textContent=value.provider==="offline"?"基础报告（无需模型）":label+" · "+value.model;
}
async function apiAction(work){
  const fields=Array.from(el("api-form").elements).filter(f=>!f.disabled);
  fields.forEach(f=>f.disabled=true);
  try{await work();}
  catch(error){connectionStatus(error.message||"无法连接本地服务。",true);}
  finally{
    fields.forEach(f=>f.disabled=false);
    el("protocol").disabled=el("provider").value!=="custom";
    el("remember-key").disabled=!canRememberKey;
  }
}

el("api-form").noValidate=true;
el("api-form").onsubmit=event=>{
  event.preventDefault();
  if(!validateConnection()) return;
  applyModel(modelInputs());
  location.hash="research";
};
el("api-form").oninput=()=>connectionStatus("");
el("saved-profile").onchange=selectProfile;
for(const id of ["base","protocol"]) el(id).addEventListener("input",()=>{
  el("key").value="";
  el("remember-key").checked=Boolean(canRememberKey && sameTarget(selectedProfile()) && selectedProfile().has_key);
  updateKeyHint();
});
el("test-model").onclick=async ()=>{
  if(!validateConnection()) return;
  const value=modelInputs();
  await apiAction(async ()=>{
    connectionStatus("正在发送一条简短的模型测试请求…");
    connectionStatus((await post("/api/test-model",value)).message);
  });
};
el("save-profile").onclick=async ()=>{
  if(!validateConnection(true)) return;
  const id=el("saved-profile").value;
  const {profile_id,...value}=modelInputs();
  const remember=el("remember-key").checked;
  await apiAction(async ()=>{
    const {profile}=await post("/api/profiles/save",{...value,id,label:el("profile-label").value.trim(),remember_key:remember});
    profiles.set(profile.id,profile);
    renderProfiles(profile.id);
    selectProfile();
    if(!remember) el("key").value=value.key;
    if(id && active.profile_id===id) applyModel({provider:"offline"});
    connectionStatus("已保存「"+profile.label+"」。点击「应用到报告」即可使用。");
  });
};
el("delete-profile").onclick=async ()=>{
  const item=selectedProfile();
  if(!item || !confirm("删除本机配置「"+item.label+"」及其已保存的密钥？")) return;
  await apiAction(async ()=>{
    await post("/api/profiles/delete",{id:item.id});
    profiles.delete(item.id);renderProfiles("");selectProfile();
    if(active.profile_id===item.id) applyModel({provider:"offline"});
    connectionStatus("已删除本机配置。");
  });
};
window.addEventListener("hashchange",route);
route();
async function post(path,data){
  const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  const result=await response.json();
  if(!response.ok) throw new Error(result.error||"请求失败，请重试。");
  return result;
}
function showCandidates(items){
  el("list").replaceChildren();
  items.forEach((item,index)=>{
    const row=document.createElement("label");row.className="option";
    const input=document.createElement("input");input.type="radio";input.name="candidate";input.value=index;input.required=true;
    row.append(input,document.createTextNode(item.label));
    if(/^A\d+$/.test(item.id)){
      const a=document.createElement("a");a.href="https://openalex.org/"+item.id;a.target="_blank";a.rel="noreferrer";a.textContent="资料";row.append(a);
    }
    el("list").append(row);
  });
  el("choices").hidden=false;el("list").querySelector("input")?.focus();
}
for(const id of ["school","name"]) el(id).addEventListener("input",clearSearch);
el("provider").onchange=settings;
el("form").onsubmit=async event=>{
  event.preventDefault();
  const school=el("school").value.trim(),name=el("name").value.trim();
  if(!school||!name){message("请填写学校和导师姓名。",true);return}
  const controls=Array.from(el("form").elements);
  controls.forEach(c=>c.disabled=true);el("report").hidden=true;
  try{
    if(!search){
      message("正在按学校和姓名核对导师资料…");
      search=await post("/api/search",{school,name});
      if(!search.automatic){
        showCandidates(search.candidates);message("请选择一条作者记录，再点击生成。");return;
      }
    }
    const index=search.automatic?0:Number(el("list").querySelector(":checked").value);
    message("正在整理书目并生成报告，请保持页面打开…");
    const file=el("scholar-file").files[0];
    if(file && file.size>5*1024*1024) throw new Error("导入文件请小于 5 MB。");
    const result=await post("/api/report",{search:search.search,index,...active,
      scholar_profile:el("scholar-profile").value.trim(),scholar_html:file?await file.text():""});
    el("key").value="";el("report").href=result.url;el("report").hidden=false;
    message("已保存："+result.filename);location.assign(result.url);
  }catch(error){clearSearch();message(error.message||"无法连接本地服务。",true)}
  finally{controls.forEach(c=>c.disabled=false)}
};
window.addEventListener("pagehide",()=>{
  el("key").value="";active={provider:"offline"};el("applied-model").textContent="基础报告（无需模型）";
  connectionStatus("");
});
settings();
