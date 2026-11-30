/* Hiding or switching a workspace never closes its PTY channels. */
'use strict';
const terminalUI = {
  entries:new Map(),serial:0,ready:null,
  get entry() {return this.entries.get(workspaceUI.session().terminalId);},
  get terminal() {return this.entry?.terminal;},
  init() {
    this.ready=new Promise((resolve,reject)=>{
      if(typeof require!=='function'){reject(Error('Falta el cargador: ejecuta preparar-editor.ps1'));return;}
      require.config({paths:{xterm:'/static/vendor/xterm/lib/xterm','xterm-fit':'/static/vendor/xterm-fit/lib/addon-fit'}});
      require(['xterm','xterm-fit'],(xterm,fit)=>{this.modules={xterm,fit};resolve();},reject);
    });
    this.ready.catch(e=>toast('Terminal: '+e.message+'; ejecuta preparar-editor.ps1',true));
    this.observer=new ResizeObserver(()=>this.fit());this.observer.observe($('terminalOutput'));
    $('terminalSelect').onchange=()=>{workspaceUI.session().terminalId=$('terminalSelect').value;this.sync();this.terminal?.focus();};
    on('terminalNew',()=>safe(()=>this.connect(active(),true)));
    on('terminalClose',()=>safe(async()=>{
      const entry=this.entry;
      if(entry&&await confirmBox('Cerrar canal PTY','Solo se cierra esta terminal. Los procesos que dependan de su PTY pueden terminar; SSH, SFTP y RemoteLog permanecen abiertos.','Cerrar canal'))await this.close(entry.id);
    }));
  },
  connected(entry=this.entry) {return !!entry&&entry.ws?.readyState===1&&entry.sid===state.active;},
  input(text,entry=this.entry) {
    if(!this.connected(entry)||entry!==this.entry){toast('No hay terminal activa para este equipo',true);return;}
    if(!active()?.editing){toast('Edición deshabilitada: terminal en solo inspección',true);return;}
    for(let offset=0;offset<text.length;) {
      let end=Math.min(offset+8192,text.length),last=text.charCodeAt(end-1);
      if(end<text.length&&last>=0xD800&&last<=0xDBFF)end--;
      entry.ws.send(JSON.stringify({type:'input',text:text.slice(offset,end)}));offset=end;
    }
  },
  fit() {const box=this.entry?.host.getBoundingClientRect();if(box?.height>0&&box.width>0)this.entry.fit.fit();},
  write(text) {this.terminal?.write(text);},
  editing() {
    for(const entry of this.entries.values())entry.terminal.options.disableStdin=
      entry!==this.entry||!this.connected(entry)||!active()?.editing||entry.host.getBoundingClientRect().height===0;
  },
  sync() {
    const selected=workspaceUI.session().terminalId;
    for(const entry of this.entries.values())entry.host.classList.toggle('hidden',entry.id!==selected||entry.sid!==state.active);
    state.ws=this.entry?.ws||null;
    $('terminalSelect').replaceChildren();
    for(const entry of this.entries.values())if(entry.sid===state.active) {
      const option=document.createElement('option');option.value=entry.id;
      option.textContent='Terminal '+entry.number+(entry.ws?.readyState===1?'':' · cerrada');
      $('terminalSelect').append(option);
    }
    $('terminalSelect').value=selected||'';this.editing();this.fit();
  },
  async connect(s,additional=false) {
    if(!s)return;
    await this.ready;if(state.active!==s.session_id)return;
    let entry=this.entry;
    if(additional||!entry||entry.sid!==s.session_id) {
      const id=s.session_id+':'+(++this.serial),host=document.createElement('div');
      host.className='terminal-instance';$('terminalOutput').append(host);
      const terminal=new this.modules.xterm.Terminal({fontFamily:'Cascadia Code, Consolas, monospace',fontSize:13,
        scrollback:5000,cursorBlink:true,disableStdin:true,allowProposedApi:false,
        theme:{background:'#11171b',foreground:'#c7d5ce',cursor:'#81af82',selectionBackground:'#3b5143'}});
      const fit=new this.modules.fit.FitAddon();terminal.loadAddon(fit);terminal.open(host);
      entry={id,sid:s.session_id,number:[...this.entries.values()].filter(item=>item.sid===s.session_id).length+1,host,terminal,fit,ws:null};
      const own=entry;
      terminal.onData(text=>this.input(text,own));
      terminal.onResize(size=>{if(own.ws?.readyState===1)own.ws.send(JSON.stringify({type:'resize',cols:size.cols,rows:size.rows}));});
      this.entries.set(id,entry);workspaceUI.session().terminalId=id;
      entry.initialized=new Promise(resolve=>terminal.write('[Terminal preparada]\r\n',resolve));
    }
    this.sync();
    await entry.initialized;
    if(!this.entries.has(entry.id))return;
    if(entry.ws&&(entry.ws.readyState===0||entry.ws.readyState===1)){entry.terminal.focus();return entry;}
    entry.terminal.write('\r\n[Conectando a terminal SSH]\r\n');
    const protocol=location.protocol==='https:'?'wss:':'ws:';
    const ws=new WebSocket(`${protocol}//${location.host}/api/ws/terminal/${s.session_id}?format=binary`);
    ws.binaryType='arraybuffer';entry.ws=ws;this.sync();
    ws.onopen=()=>{
      this.sync();ws.send(JSON.stringify({type:'resize',cols:entry.terminal.cols,rows:entry.terminal.rows}));
      entry.terminal.write('[PTY conectado]\r\n');
      if(entry===this.entry&&workspaceUI.session().dockOpen)entry.terminal.focus();
    };
    ws.onmessage=e=>entry.terminal.write(e.data instanceof ArrayBuffer?new Uint8Array(e.data):e.data);
    ws.onerror=()=>toast('No se pudo abrir la terminal SSH de '+s.host,true);
    ws.onclose=()=>{entry.terminal.options.disableStdin=true;entry.terminal.write('\r\n[Canal PTY cerrado]\r\n');this.sync();};
    return entry;
  },
  async reconnect() {
    const entry=this.entry;
    if(this.connected(entry)&&!await confirmBox('Reconectar terminal','Se cerrará únicamente este canal PTY. Los procesos ligados a él podrían terminar.','Reconectar'))return;
    if(entry?.ws){entry.ws.onopen=null;entry.ws.onclose=null;entry.ws.onmessage=null;entry.ws.onerror=null;entry.ws.close();entry.ws=null;}
    await this.connect(active());
  },
  async close(id) {
    const entry=this.entries.get(id);if(!entry)return;
    if(entry.ws){entry.ws.onopen=null;entry.ws.onclose=null;entry.ws.onmessage=null;entry.ws.onerror=null;entry.ws.close();}
    this.entries.delete(id);entry.host.classList.add('hidden');
    const current=workspaceUI.session(entry.sid);
    if(current.terminalId===id)current.terminalId=[...this.entries.values()].find(item=>item.sid===entry.sid)?.id||null;
    this.sync();
    await entry.initialized;
    entry.terminal.dispose();entry.host.remove();
  },
  async closeSession(sid) {await Promise.all([...this.entries.values()].filter(entry=>entry.sid===sid).map(entry=>this.close(entry.id)));}
};
