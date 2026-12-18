const mobile = matchMedia('(max-width: 760px)');
const toggle = () => document.body.classList.toggle('collapsed');
document.querySelectorAll('.toggle').forEach(button=>button.onclick=toggle);
if(mobile.matches) toggle();
document.querySelector('main').addEventListener('click',e=>{
  if(mobile.matches && !document.body.classList.contains('collapsed') && !e.target.closest('.toggle')) toggle();
});
const form = document.querySelector('#ask');
const select = form.elements.mode;
const modelPicker = document.querySelector('#modelSize');
if(modelPicker){
  const savedSize=localStorage.getItem('searchlight-model-v2');
  if([...modelPicker.options].some(o=>o.value===savedSize)) modelPicker.value=savedSize;
  const showModel=()=>document.querySelector('#modelName').textContent=modelPicker.selectedOptions[0].text;
  modelPicker.onchange=()=>{
    localStorage.setItem('searchlight-model-v2',modelPicker.value);
    showModel();
  };
  showModel();
}
select.onchange = () => document.querySelector('#method').textContent=select.selectedOptions[0].text;
select.onchange();
const field = form.elements.question;
field.onkeydown=e=>{
  if(e.key==='Enter' && !e.shiftKey && !e.isComposing){
    e.preventDefault();
    if(!form.querySelector('.submit').disabled) form.requestSubmit();
  }
};
const picker = document.querySelector('#fileInput');
const statusBox = document.querySelector('#uploadStatus');
function showStatus(message){
  statusBox.textContent=message;
  statusBox.hidden=false;
  statusBox.scrollIntoView({block:'nearest'});
}
const receipt = sessionStorage.getItem('upload:'+location.pathname);
if(receipt){
  sessionStorage.removeItem('upload:'+location.pathname);
  const {message,draft,mode} = JSON.parse(receipt);
  field.value=draft;
  select.value=mode;
  select.onchange();
  showStatus(message);
}
picker.onchange=async()=>{
  if(!picker.files.length) return;
  if(mobile.matches && !document.body.classList.contains('collapsed')) toggle();
  const data = new FormData(picker.form);
  const send = form.querySelector('.submit');
  picker.disabled=send.disabled=true;
  showStatus('Обрабатываю файлы · '+picker.files.length);
  try{
    const response=await fetch(location.pathname,{method:'POST',body:data,headers:{Accept:'application/json'}});
    if(!response.ok) throw new Error(response.status===413?'Выберите меньше файлов за один раз.':'Ошибка загрузки. Попробуйте ещё раз.');
    const {url,added,errors}=await response.json();
    const message=['Добавлено файлов: '+added,...errors].join('\n');
    if(!added){showStatus(message);return;}
    sessionStorage.setItem('upload:'+url,JSON.stringify({message,draft:field.value,mode:select.value}));
    location.replace(url);
  }catch(error){
    showStatus(error.message);
  }finally{
    picker.value='';
    picker.disabled=false;
    send.disabled=field.disabled;
  }
};
const lastTurn = document.querySelectorAll('.turn');
if(lastTurn.length){
  lastTurn[lastTurn.length-1].scrollIntoView({block:'start'});
  document.querySelector('main').scrollBy(0,-20);
}
document.querySelector('.chat.active')?.scrollIntoView({block:'nearest'});
window.addEventListener('pageshow',()=>{
  if(!field.disabled) form.querySelector('.submit').disabled=false;
  document.querySelector('#progress').textContent='';
});

const live = document.querySelector('#live');
const output = live.querySelector('article');
const section = form.closest('section');
const mainPane = document.querySelector('main');
const sendButton = form.querySelector('.submit');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

function followAnswer(){
  const bottom = output.getBoundingClientRect().bottom;
  const top = form.getBoundingClientRect().top;
  if(bottom > top-16 && bottom < innerHeight+100) mainPane.scrollBy(0,bottom-top+24);
}

// A network packet can contain part of a line or several complete events.
async function readReply(response, append){
  if(!response.ok) throw new Error('HTTP '+response.status);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer='';
  while(true){
    const {value,done}=await reader.read();
    if(done) throw new Error('Incomplete response');
    buffer+=value;
    const lines=buffer.split('\n');
    buffer=lines.pop();
    for(const line of lines){
      const event=JSON.parse(line);
      if(event.done) return;
      if(event.parts){
        const list=document.querySelector('#subqueries');
        list.replaceChildren(...event.parts.map(part=>{
          const li=document.createElement('li');
          li.textContent=part;
          return li;
        }));
        list.hidden=false;
        document.querySelector('#phase').textContent='Сопоставляю источники…';
      }
      if(event.text) append(event.text);
    }
  }
}

form.onsubmit=async event=>{
  event.preventDefault();
  const question=field.value.trim();
  if(!question || sendButton.disabled) return;
  const data=new FormData(form);
  sendButton.disabled=picker.disabled=select.disabled=true;
  if(modelPicker) modelPicker.disabled=true;
  field.value='';
  statusBox.hidden=true;
  section.classList.add('results','busy');
  section.querySelectorAll('details').forEach(item=>item.open=false);
  live.querySelector('.question').textContent=question;
  document.querySelector('#subqueries').hidden=true;
  live.hidden=false;
  output.hidden=true;
  output.textContent='';
  const phase=document.querySelector('#phase');
  phase.textContent='Ищу в документах…';
  mainPane.scrollTop=mainPane.scrollHeight;
  const timer=setTimeout(()=>{if(document.querySelector('#subqueries').hidden) phase.textContent='Готовлю ответ…';},1100);
  let queue=[];
  let streamed="";
  const paint=()=>{
    if(!queue.length) return;
    output.hidden=false;
    const count=reducedMotion.matches || document.hidden ? queue.length : Math.ceil(queue.length/24);
    streamed+=queue.splice(0,count).join('');
    output.textContent=paragraphs(streamed);
    followAnswer();
  };
  const frame=setInterval(paint,24);
  let saved=false;
  try{
    const response=await fetch(location.pathname,{method:'POST',body:data,headers:{Accept:'application/x-ndjson'}});
    await readReply(response,text=>{
      clearTimeout(timer);
      phase.textContent='Пишу ответ…';
      queue.push(...text);
    });
    saved=true;
    const page=await fetch(location.pathname,{cache:'no-store'});
    if(!page.ok) throw new Error('Chat unavailable');
    const doc=new DOMParser().parseFromString(await page.text(),'text/html');
    while(queue.length) await new Promise(resolve=>setTimeout(resolve,25));
    const turn=doc.querySelector('.turn:last-of-type') || [...doc.querySelectorAll('.turn')].pop();
    if(!turn) throw new Error('Missing turn');
    linkSources(turn);
    live.before(turn);
    document.querySelector('.chats').replaceWith(doc.querySelector('.chats'));
    document.querySelector('nav span').textContent=doc.querySelector('nav span').textContent;
    document.querySelector('.hint').textContent=doc.querySelector('.hint').textContent;
    select.value=doc.querySelector('select[name=mode]').value;
    select.onchange();
    section.querySelectorAll('.intro').forEach(el=>el.remove());
    live.hidden=true;
    turn.scrollIntoView({block:'nearest'});
  }catch(error){
    if(!saved && !field.value) field.value=question;
    showStatus(saved?'Ответ сохранён. Обновите страницу для просмотра.':'Связь прервалась. Проверьте историю перед повторной отправкой.');
  }finally{
    clearInterval(frame);
    clearTimeout(timer);
    section.classList.remove('busy');
    live.hidden=true;
    if(!section.querySelector('.turn')) section.classList.remove('results');
    sendButton.disabled=picker.disabled=select.disabled=false;
    if(modelPicker) modelPicker.disabled=false;
    field.focus({preventScroll:true});
  }
};

// Номер страницы и индекс должны совпадать с сохранённым источником именно этого ответа.
function paragraphs(text){
  // Сохраняем исходную разметку и не меняем код или таблицы.
  if(text.includes('```') || text.includes('|')) return text;
  return text.replace(/([:;]) +(?=(?:\d{1,2}[.)]|[•▪●])\s)/g,'$1\n\n')
    .replace(/([^\n])\n(?=(?:\d{1,2}[.)]|[•▪●*-])\s)/g,'$1\n\n')
    .split('\n').map(line=>{
      if(line.length<420 || /^\s*(?:\d+[.)]|[•▪●*-])\s/.test(line)) return line;
      let start=0;
      return line.replace(/([.!?](?: \[\d+(?: · стр\. \d+)?\])*) +(?=[А-ЯЁA-Z])/g,
        (match,end,index)=>{
          if(index-start<230 || line.length-index<90 || /(?:\b[A-Z]|[А-ЯЁ]|стр|рис|табл|г|т)\.$/.test(line.slice(0,index+1))) return match;
          start=index+match.length;
          return end+'\n\n';
        });
    }).join('\n');
}

function linkSources(turn){
  const article=turn.querySelector('article');
  if(!article) return;
  const details=turn.querySelectorAll('details');
  const body=paragraphs(article.textContent);
  const result=document.createDocumentFragment();
  let end=0;
  for(const match of body.matchAll(/\[(\d+)(?: · стр\. (\d+))?\]/g)){
    const target=details[Number(match[1])-1];
    if(!target || Number(target.dataset.page)!==Number(match[2]||0)) continue;
    result.append(body.slice(end,match.index));
    const button=document.createElement('button');
    button.className='citation';
    button.type='button';
    button.textContent=match[2]?'стр. '+match[2]:'ист. '+match[1];
    button.title=target.querySelector('summary div').textContent;
    button.onclick=()=>{
      target.open=true;
      target.scrollIntoView({block:'center',behavior:reducedMotion.matches?'instant':'smooth'});
      target.querySelector('summary').focus({preventScroll:true});
    };
    result.append(button);
    end=match.index+match[0].length;
  }
  result.append(body.slice(end));
  article.replaceChildren(result);
}
document.querySelectorAll('.turn').forEach(linkSources);
