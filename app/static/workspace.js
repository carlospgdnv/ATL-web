'use strict';
const workspaceUI = {
  sessions:new Map(),activeId:null,preferenceKey:'atlweb-layout-v2',suspended:false,
  formIds:['configSearch','mbHost','mbPort','mbMode','mbUnit','mbFc','mbAddress','mbQuantity','mbKind','mbOrder',
    'mbWriteEnabled','mbWriteFc','mbWriteValues','tunLocal','tunHost','tunPort','terminalInput'],
  session(sid=state.active) {
    if(!this.sessions.has(sid)) {
      const s=state.sessions.find(item=>item.session_id===sid);
      this.sessions.set(sid,{root:s?.remotePath||'/home/MoxaApp',folders:new Map(),expanded:new Set(),
        explorer:true,width:240,height:220,dockWidth:420,maxPercent:55,position:'right',
        dock:'terminal',dockOpen:false,tool:'services',scroll:0,documentId:null,terminalId:null,
        remoteListener:null,logListener:null,sftpStatus:'Sin verificar',forms:null,
        services:{items:[],selected:null,error:null,check:{},rl:{}},
        modbus:{rows:[],samples:[],result:'Sin lecturas todavía.',trace:'Sin tramas',poll:null,busy:false},
        logViews:{logs:{filter:'',search:'',paused:false,pauseCursor:null,pauseSnapshot:null,scroll:0},
          remotelog:{filter:'',search:'',paused:false,pauseCursor:null,pauseSnapshot:null,scroll:0}}});
    }
    return this.sessions.get(sid);
  },
  init() {
    this.defaultForms=this.captureForms();
    const files=$('tool-files');
    files.classList.remove('tool-view','hidden');$('explorerPane').append(files);
    for(const id of ['tool-terminal','tool-remotelog']) {
      const node=$(id);node.classList.remove('tool-view');$('dockViews').append(node);
    }
    $('engineeringWorkspace').append($('dockDivider'),$('dockPanel'));
    $('terminalActions').append($('terminalReconnect'));
    on('explorerToggle',()=>this.toggleExplorer());
    on('explorerHide',()=>this.toggleExplorer(false));
    on('terminalToggle',()=>safe(()=>this.openDock('terminal')));
    on('remoteLogToggle',()=>safe(()=>this.openDock('remotelog')));
    on('logsToggle',()=>safe(()=>this.openDock('logs')));
    on('dockHide',()=>this.hideDock());
    on('dockMaximize',()=>{this.session().dockMaximized=!this.session().dockMaximized;this.apply();});
    on('dockRight',()=>this.moveDock('right'));
    on('dockBottom',()=>this.moveDock('bottom'));
    $('dockMaxPercent').onchange=()=>{
      const value=Number($('dockMaxPercent').value);
      if(!Number.isFinite(value)||value<30||value>75){toast('Porcentaje del panel no válido',true);return;}
      this.session().maxPercent=value;this.apply();this.persist();
    };
    $$('[data-dock]').forEach(button=>button.onclick=()=>safe(()=>this.openDock(button.dataset.dock)));
    this.separator('explorerDivider',()=> 'width');
    this.separator('dockDivider',()=>this.session().position==='right'?'dockWidth':'height');
    this.observer=new ResizeObserver(()=>this.apply());
    this.observer.observe($('engineeringWorkspace'));
  },
  captureForms() {
    return Object.fromEntries(this.formIds.map(id=>[id,$(id).type==='checkbox'?$(id).checked:$(id).value]));
  },
  saveService(sid=state.active) {
    if(!sid||sid!==this.activeId)return;
    Object.assign(this.session(sid).services,{items:state.services,selected:state.service,
      error:state.discoveryError,check:state.check,rl:state.rl});
  },
  bindService(sid) {
    if(sid!==state.active)return;
    const service=this.session(sid).services;
    Object.assign(state,{services:service.items,service:service.selected,discoveryError:service.error,
      check:service.check,rl:service.rl});
  },
  saveLogView(sid=this.activeId) {
    if(!sid)return;
    const current=this.session(sid);
    if(current.dock==='terminal')return;
    Object.assign(current.logViews[current.dock],{filter:$('rlFilter').value,search:$('rlSearch').value,
      paused:engineering.paused,scroll:$('rlOutput').scrollTop});
  },
  restoreLogView(sid=state.active) {
    const current=this.session(sid);
    if(current.dock==='terminal')return;
    const view=current.logViews[current.dock];
    $('rlFilter').value=view.filter;$('rlSearch').value=view.search;
    engineering.paused=view.paused;
    engineering.renderListeners(true);
    $('rlOutput').scrollTop=view.scroll;engineering.renderLogs(false,true);
  },
  saveTools(sid=this.activeId) {
    if(!sid)return;
    const current=this.session(sid);
    this.saveService(sid);this.saveLogView(sid);
    current.forms=this.captureForms();current.tool=state.view;current.scroll=$('toolContent').scrollTop;
    Object.assign(current.modbus,{rows:state.rows,samples:state.samples,
      result:$('mbResult').textContent,trace:$('mbTrace').textContent});
  },
  restoreTools(sid) {
    const current=this.session(sid),forms=current.forms||this.defaultForms;
    for(const id of this.formIds) {
      if($(id).type==='checkbox')$(id).checked=forms[id];
      else $(id).value=forms[id];
    }
    this.bindService(sid);
    Object.assign(state,{rows:current.modbus.rows,samples:current.modbus.samples,
      poll:current.modbus.poll,mbBusy:current.modbus.busy});
    $('mbResult').textContent=current.modbus.result;$('mbTrace').textContent=current.modbus.trace;
    renderServices();renderModbus();drawGraph();
  },
  activate(s) {
    if(this.activeId!==s.session_id||this.suspended) {
      if(this.activeId&&!this.suspended)this.saveTools(this.activeId);
      const current=this.session(s.session_id);
      if(!current.preferencesLoaded) {
        try {
          const saved=JSON.parse(localStorage.getItem(this.preferenceKey)||localStorage.getItem('atlweb-layout-v1')||'null');
          if(saved) {
            for(const key of ['width','height','dockWidth','maxPercent'])if(Number.isFinite(saved[key]))current[key]=saved[key];
            if(typeof saved.explorer==='boolean')current.explorer=saved.explorer;
            if(['right','bottom'].includes(saved.position))current.position=saved.position;
          }
        } catch(e){toast('Preferencias visuales ilegibles: '+e.message,true);}
        current.preferencesLoaded=true;
      }
      this.activeId=s.session_id;this.suspended=false;state.view=current.tool;
      this.restoreTools(s.session_id);
      $('filePath').value=current.root;state.folder=current.root;
      renderFiles(s);this.apply();this.restoreLogView(s.session_id);
      $('toolContent').scrollTop=current.scroll;
      safe(()=>loadFiles(current.root,s));
    } else this.apply();
    $('explorerHost').textContent='Archivos SFTP';
    this.renderConnection();terminalUI.sync();
  },
  suspend() {if(this.activeId)this.saveTools(this.activeId);this.suspended=true;},
  renderConnection() {
    const s=active();if(!s)return;
    const current=this.session(s.session_id),badge=$('sftpBadge');
    badge.textContent=current.sftpStatus==='Disponible'?'SFTP OK':current.sftpStatus==='Error'?'SFTP error':'SFTP —';
    badge.className='pill '+(current.sftpStatus==='Disponible'?'online':current.sftpStatus==='Error'?'error':'muted');
    badge.title='Última operación SFTP: '+current.sftpStatus+'. No es una comprobación continua del canal.';
    $('activeSubtitle').textContent=`Usuario: ${s.user}\nPuerto SSH: ${s.port}\nRuta remota: ${current.root}\nSFTP: ${current.sftpStatus}\nSesión: ${s.session_id}`;
  },
  toggleExplorer(show=!this.session().explorer) {
    this.session().explorer=show;$('workspaceView').classList.remove('editor-maximized');
    this.apply();this.persist();
  },
  hideDock() {this.saveLogView();this.session().dockOpen=false;this.apply();},
  async toggleDock(mode) {
    if(this.session().dockOpen&&this.session().dock===mode)this.hideDock();
    else await this.openDock(mode);
  },
  async openDock(mode) {
    if(!active())return;
    this.saveLogView();
    const current=this.session();current.dock=mode;current.dockOpen=true;
    $('workspaceView').classList.remove('editor-maximized');this.apply();
    if(mode==='terminal') {
      if(!terminalUI.entry)await connectTerminal();
      else {terminalUI.sync();terminalUI.terminal?.focus();}
    } else this.restoreLogView();
  },
  moveDock(position) {
    const current=this.session();current.position=position;
    $('dockMenu').open=false;this.apply();this.persist();
    requestAnimationFrame(()=>{terminalUI.fit();engineering.editor?.layout();});
  },
  get dockMode() {return this.session().dock;},
  maximizeEditor() {
    $('workspaceView').classList.toggle('editor-maximized');this.apply();
  },
  bounds(key) {
    const root=$('engineeringWorkspace'),current=this.session();
    if(key==='width')return [160,Math.max(160,Math.min(root.clientWidth*.45,root.clientWidth-320))];
    if(key==='dockWidth')return [280,Math.max(280,Math.min(root.clientWidth*current.maxPercent/100,root.clientWidth-320))];
    return [100,Math.max(100,root.clientHeight-150)];
  },
  apply() {
    if(!this.activeId||$('workspaceView').classList.contains('hidden'))return;
    const current=this.session(this.activeId),root=$('engineeringWorkspace');
    const values={};
    for(const key of ['width','height','dockWidth']) {
      const [min,max]=this.bounds(key);
      values[key]=Math.round(Math.max(min,Math.min(max,current[key])));
    }
    const overlay=current.position==='right'&&root.clientWidth<640;
    const panelWidth=current.dockOpen&&current.position==='right'&&!overlay?values.dockWidth+5:0;
    const showExplorer=current.explorer&&current.tool!=='files'&&root.clientWidth-panelWidth-values.width-5>=320;
    root.style.setProperty('--explorer-track',showExplorer?values.width+'px':'0px');
    root.style.setProperty('--explorer-gap',showExplorer?'5px':'0px');
    root.style.setProperty('--aux-track',panelWidth?values.dockWidth+'px':'0px');
    root.style.setProperty('--aux-gap',panelWidth?'5px':'0px');
    root.style.setProperty('--dock-width',values.dockWidth+'px');
    root.style.setProperty('--dock-height',values.height+'px');
    root.classList.toggle('explorer-collapsed',!showExplorer);
    root.classList.toggle('dock-open',current.dockOpen);
    root.classList.toggle('panel-right',current.position==='right');
    root.classList.toggle('panel-bottom',current.position==='bottom');
    root.classList.toggle('panel-overlay',overlay);
    root.classList.toggle('dock-maximized',!!current.dockMaximized&&current.dockOpen);
    $('workspaceView').classList.toggle('aux-open',current.dockOpen);
    $('dockPanel').classList.toggle('hidden',!current.dockOpen);
    $('tool-terminal').classList.toggle('hidden',current.dock!=='terminal');
    $('tool-remotelog').classList.toggle('hidden',current.dock==='terminal');
    $('terminalActions').classList.toggle('hidden',current.dock!=='terminal');
    $$('[data-dock]').forEach(button=>{
      button.classList.toggle('active',button.dataset.dock===current.dock);
      button.setAttribute('aria-selected',String(button.dataset.dock===current.dock));
    });
    const files=$('tool-files'),fileTarget=current.tool==='files'?$('toolContent'):$('explorerPane');
    if(files.parentElement!==fileTarget)fileTarget.append(files);
    files.classList.toggle('tool-view',current.tool==='files');files.classList.remove('hidden');
    $('explorerToggle').setAttribute('aria-expanded',String(showExplorer));
    for(const id of ['terminalToggle','remoteLogToggle','logsToggle'])$(id).setAttribute('aria-expanded',String(current.dockOpen));
    $('xmlExpand').textContent=$('workspaceView').classList.contains('editor-maximized')?'Restaurar':'□';
    $('dockRight').setAttribute('aria-pressed',String(current.position==='right'));
    $('dockBottom').setAttribute('aria-pressed',String(current.position==='bottom'));
    $('dockMaxPercent').value=String(current.maxPercent);
    const dockKey=current.position==='right'?'dockWidth':'height';
    for(const [id,key] of [['explorerDivider','width'],['dockDivider',dockKey]]) {
      const divider=$(id),[min,max]=this.bounds(key);
      divider.setAttribute('aria-valuemin',min);divider.setAttribute('aria-valuemax',Math.round(max));
      divider.setAttribute('aria-valuenow',values[key]);
    }
    $('dockDivider').setAttribute('aria-orientation',current.position==='right'?'vertical':'horizontal');
    $('dockDivider').setAttribute('aria-label',current.position==='right'?'Anchura del panel derecho':'Altura del panel inferior');
    engineering.editor?.layout();terminalUI.fit();terminalUI.editing();
    if(current.dockOpen&&current.dock!=='terminal')engineering.renderLogs(false,true);
  },
  separator(id,getKey) {
    const node=$(id);
    node.onpointerdown=e=>{
      if(e.button!==0)return;
      e.preventDefault();node.setPointerCapture(e.pointerId);
      const current=this.session(),key=getKey(),[min,max]=this.bounds(key),vertical=key!=='height';
      const root=$('engineeringWorkspace'),box=root.getBoundingClientRect();
      const scale=vertical?box.width/root.clientWidth:box.height/root.clientHeight;
      const start=Math.max(min,Math.min(max,current[key])),origin=vertical?e.clientX:e.clientY;
      node.classList.add('dragging');
      node.onpointermove=event=>{
        const delta=((vertical?event.clientX:event.clientY)-origin)/scale,[low,high]=this.bounds(key);
        current[key]=Math.max(low,Math.min(high,start+(key==='width'?delta:-delta)));
        current.dockMaximized=false;this.apply();
      };
      node.onlostpointercapture=()=>{node.onpointermove=null;node.classList.remove('dragging');this.persist();};
      node.onpointerup=event=>node.releasePointerCapture(event.pointerId);
    };
    node.onkeydown=e=>{
      const key=getKey(),forward=key==='width'?'ArrowRight':key==='dockWidth'?'ArrowLeft':'ArrowUp';
      const back=key==='width'?'ArrowLeft':key==='dockWidth'?'ArrowRight':'ArrowDown';
      if(e.key!==forward&&e.key!==back)return;
      e.preventDefault();const [min,max]=this.bounds(key),current=this.session();
      current[key]=Math.max(min,Math.min(max,current[key]+(e.key===forward?20:-20)));
      current.dockMaximized=false;this.apply();this.persist();
    };
  },
  persist() {
    const {width,height,dockWidth,maxPercent,position,explorer}=this.session();
    try{localStorage.setItem(this.preferenceKey,JSON.stringify({width,height,dockWidth,maxPercent,position,explorer}));}
    catch(e){toast('No se pudieron guardar preferencias visuales: '+e.message,true);}
  }
};
