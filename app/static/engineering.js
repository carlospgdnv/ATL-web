/* Session-bound editing and diagnostic views; industrial actions stay in app.js. */
'use strict';
const engineering = {
  documents: [], listeners: new Map(), selectedListener: null, editor: null, paused: false,
  draftPrefix: 'atlweb-draft-v1:', switching: false, polling: false, tagCache: new WeakMap(),
  ready: null,
  apiCompatible: false,
  compatibilityMessage: 'El backend no tiene la API nueva. Detén Uvicorn con Ctrl+C, vuelve a iniciar ATLWeb desde esta carpeta y recarga la página con Ctrl+F5.',
  init() {
    workspaceUI.init();
    terminalUI.init();
    this.draftsAllowed=false;
    try {
      this.draftsAllowed=localStorage.getItem('atlweb-draft-consent-v1')==='yes';
      if(!this.draftsAllowed&&Object.keys(localStorage).some(key=>key.startsWith(this.draftPrefix)))
        toast('Hay borradores anteriores. No se leerán sin autorización; Más → Borradores locales permite recuperarlos o eliminarlos.',true);
    } catch(e){toast('No se pudo consultar la política de borradores: '+e.message,true);}
    this.ready = new Promise((resolve, reject) => {
      if (typeof require !== 'function') { reject(Error('Falta Monaco: ejecuta preparar-editor.ps1')); return; }
      require.config({paths: {vs: '/static/vendor/monaco/vs'}});
      require(['vs/editor/editor.main'], () => {
        monaco.editor.defineTheme('atl-dark', {base: 'vs-dark', inherit: true, rules: [
          {token: 'tag', foreground: '81AF82'}, {token: 'attribute.name', foreground: 'A9BDCA'},
          {token: 'attribute.value', foreground: 'D0B28B'}, {token: 'comment', foreground: '89919D'}
        ], colors: {'editor.background': '#22262E', 'editor.foreground': '#E6E6E3', 'editorLineNumber.foreground': '#89919D'}});
        this.editor = monaco.editor.create($('xmlEditor'), {model: null, theme: 'atl-dark', automaticLayout: true,
          fontFamily: 'Cascadia Code, Consolas, monospace', fontSize: 13, tabSize: 2,
          minimap: {enabled: false}, folding: true, wordWrap: 'off', scrollBeyondLastLine: false,
          autoIndent: 'full', renderWhitespace: 'selection', occurrencesHighlight: 'off'});
        monaco.languages.setLanguageConfiguration('xml', {
          comments: {blockComment: ['<!--', '-->']}, brackets: [['<', '>']],
          autoClosingPairs: [{open: '"', close: '"'}, {open: "'", close: "'"}],
          indentationRules: {increaseIndentPattern: /<[\w:.-]+(?:\s[^<>]*)?>[^<]*$/,
            decreaseIndentPattern: /^\s*<\/[\w:.-]+>/}
        });
        monaco.languages.registerFoldingRangeProvider('xml', {provideFoldingRanges: model => this.foldingRanges(model)});
        monaco.languages.registerDocumentFormattingEditProvider('xml', {
          provideDocumentFormattingEdits: async model => {
            const d = this.documents.find(item => item.model === model);
            if (!d) return [];
            const version = model.getVersionId();
            const result = await safe(() => req('/xml/format', {...this.context(d), content: this.content(d)}));
            if (!result || model.isDisposed() || model.getVersionId() !== version) return [];
            return [{range: model.getFullModelRange(), text: result.content}];
          }
        });
        this.editor.onDidChangeCursorPosition(() => {
          this.updateStatus();
          clearTimeout(this.matchTimer);
          this.matchTimer = setTimeout(() => this.matchTags(), 120);
        });
        this.editor.onDidType(text => {
          if (text !== '>' || !state.doc || this.editor.getModel() !== state.doc.model) return;
          const model = state.doc.model, position = this.editor.getPosition(), offset = model.getOffsetAt(position);
          const token = this.tags(model).tokens.find(tag => tag.end === offset);
          if (!token || token.closing || token.selfClosing || model.getValue().slice(offset).startsWith('</'+token.name+'>')) return;
          this.editor.executeEdits('close-xml-tag', [{range: new monaco.Range(position.lineNumber, position.column,
            position.lineNumber, position.column), text: '</'+token.name+'>'}]);
          this.editor.setPosition(position);
        });
        const keys = monaco.KeyMod, codes = monaco.KeyCode;
        this.editor.addCommand(keys.CtrlCmd | codes.KeyS, () => saveXML());
        this.editor.addCommand(keys.CtrlCmd | keys.Shift | codes.KeyS, () => safe(() => this.downloadCopy(state.doc)));
        this.editor.addCommand(keys.CtrlCmd | keys.Shift | codes.KeyF, () => safe(() => this.searchDocuments()));
        this.editor.addCommand(keys.CtrlCmd | codes.KeyH, () => this.editor.getAction('editor.action.startFindReplaceAction').run());
        for(let level=0;level<=8;level++)this.editor.addCommand(keys.Alt | codes['Digit'+level],
          ()=>safe(()=>this.foldLevel(level)),'editorTextFocus');
        this.editor.addCommand(codes.F3,()=>this.editor.getAction('editor.action.nextMatchFindAction').run(),'editorTextFocus');
        this.editor.addCommand(keys.Shift | codes.F3,()=>this.editor.getAction('editor.action.previousMatchFindAction').run(),'editorTextFocus');
        this.selectSession();
        resolve(this.editor);
      }, reject);
    });
    this.ready.catch(e => toast(e.message || String(e), true));
    on('xmlMore', () => safe(() => this.editorOptions()));
    on('xmlExpand',()=>workspaceUI.maximizeEditor());
    on('xmlFind',()=>this.editor?.getAction('actions.find').run());
    on('xmlCompare',()=>safe(()=>state.doc&&this.reviewDialog(state.doc,{preview:true},this.content(state.doc))));
    $$('[data-fold]').forEach(button=>button.onclick=()=>safe(async()=>{
      $('foldMenu').open=false;await this.foldLevel(button.dataset.fold==='all'?'all':Number(button.dataset.fold));
    }));
    on('searchClose',()=>{$('documentSearch').classList.add('hidden');this.clearSearchHighlights();this.editor?.focus();});
    for(const id of ['searchQuery','searchCase','searchWord','searchRegex'])$(id).addEventListener('input',()=>safe(()=>this.refreshSearch()));
    on('searchNext',()=>safe(()=>this.nextSearch(1)));
    on('searchPrevious',()=>safe(()=>this.nextSearch(-1)));
    on('searchReplace',()=>safe(()=>this.replaceSearch(false)));
    on('searchReplaceAll',()=>safe(()=>this.replaceSearch(true)));
    on('searchPagePrevious',()=>safe(()=>this.refreshSearch(Math.max(0,this.searchOffset-200))));
    on('searchPageNext',()=>safe(()=>this.refreshSearch(this.searchOffset+200)));
    $('documentSearch').onkeydown=e=>{
      if(e.key==='Escape'){e.preventDefault();$('searchClose').click();}
      if(e.key==='Enter'&&e.target===$('searchQuery')){e.preventDefault();safe(()=>this.nextSearch(e.shiftKey?-1:1));}
      if(e.key==='F3'){e.preventDefault();safe(()=>this.nextSearch(e.shiftKey?-1:1));}
    };
    window.addEventListener('keydown',e=>{
      if(e.ctrlKey&&e.shiftKey&&e.code==='KeyF'&&active()&&$('modal').classList.contains('hidden')&&state.view==='xml'&&
        !$('tool-terminal').contains(document.activeElement)){
        e.preventDefault();safe(()=>this.searchDocuments());
      }
    });
    $('xmlXsd').onchange = async e => {
      const file = e.target.files[0];
      if (file && state.doc) {
        if (file.size > 4*1024*1024) toast('XSD supera 4 MiB', true);
        else await safe(() => this.validateDocument(state.doc, true, file.text()));
      }
      e.target.value = '';
    };
    on('rlStop', () => this.selectedListener && this.stopListener(this.selectedListener));
    on('rlPause', () => {
      const view=this.logView(),item=this.listeners.get(this.selectedListener);
      this.paused=!this.paused;view.paused=this.paused;
      view.pauseCursor=this.paused?(item?.cursor||0):null;
      view.pauseSnapshot=this.paused&&item?{...item,events:[...(item.events||[])],alerts:[...(item.alerts||[])]}:null;
      $('rlPause').textContent=this.paused?'Resume':'Pause View';this.renderLogs(true,true);
    });
    on('rlClear', () => {
      const item = this.listeners.get(this.selectedListener);
      if (item) {item.clearAt=item.cursor||0;const view=this.logView();if(view.pauseSnapshot)view.pauseSnapshot.clearAt=view.pauseCursor;this.renderLogs(true,true);}
    });
    on('rlExport', () => safe(() => this.exportLogs()));
    on('rlRelease', () => safe(async () => {
      const id = this.selectedListener, item = this.listeners.get(id);
      if (!item) return;
      if (item.diagnostic) this.listeners.delete(id);
      else {await req('/remotelog/'+id, null, 'DELETE');this.listeners.delete(id);}
      this.selectedListener = null;this.renderListeners();
    }));
    $('rlSelect').onchange = () => {
      this.selectedListener=$('rlSelect').value;
      workspaceUI.session()[workspaceUI.dockMode==='logs'?'logListener':'remoteListener']=this.selectedListener;
      this.paused=false;Object.assign(this.logView(),{paused:false,pauseCursor:null,pauseSnapshot:null,scroll:0});this.renderListeners(true);
    };
    $('rlFilter').onchange = () => {this.logView().filter=$('rlFilter').value;$('rlOutput').scrollTop=0;this.renderLogs(true,true);};
    $('rlSearch').oninput = () => {this.logView().search=$('rlSearch').value;$('rlOutput').scrollTop=0;this.renderLogs(true,true);};
    $('rlOutput').onscroll = () => this.renderLogs(false);
    window.addEventListener('beforeunload', e => {
      this.documents.forEach(d => this.persistDraft(d));
      if (this.documents.some(d => this.dirty(d))) {e.preventDefault();e.returnValue = '';}
    });
    this.pollTimer = setInterval(() => this.pollListeners(), 600);
  },
  tags(model) {
    const cached = this.tagCache.get(model);
    if (cached?.version === model.getVersionId()) return cached;
    const text=model.getValue(),tokens=[],pairs=[],blocks=[],stack=[];
    let cursor=0;
    while(cursor<text.length){
      const start=text.indexOf('<',cursor);if(start<0)break;
      const special=[['<!--','-->','comment'],['<![CDATA[',']]>','region'],['<?','?>',null]].find(([open])=>text.startsWith(open,start));
      if(special){
        const end=text.indexOf(special[1],start+special[0].length);if(end<0)break;
        cursor=end+special[1].length;
        if(special[2])blocks.push({start,end:cursor,kind:special[2]});
        continue;
      }
      let end=start+1,quote=null,brackets=0;
      for(;end<text.length;end++){
        const ch=text[end];
        if(quote){if(ch===quote)quote=null;}
        else if(ch==='"'||ch==="'")quote=ch;
        else if(ch==='[')brackets++;
        else if(ch===']')brackets=Math.max(0,brackets-1);
        else if(ch==='>'&&!brackets)break;
      }
      if(end===text.length)break;
      cursor=end+1;
      const raw=text.slice(start,cursor),match=/^<\/?([\p{L}_:][\p{L}\p{N}\p{M}_.:\-]*)/u.exec(raw);
      if(!match)continue;
      const tag={name:match[1],start,end:cursor,depth:stack.length+1,
        closing:raw.startsWith('</'),selfClosing:/\/\s*>$/.test(raw)};
      tokens.push(tag);
      if (tag.closing) {
        if(stack.at(-1)?.name===tag.name)pairs.push([stack.pop(),tag]);
        else stack.length=0;
      }
      else if (!tag.selfClosing) stack.push(tag);
    }
    const result = {version: model.getVersionId(), tokens, pairs,blocks};
    this.tagCache.set(model, result);return result;
  },
  foldingRanges(model) {
    const structure=this.tags(model),ranges=[];
    for(const block of [...structure.pairs.map(([a,b])=>({start:a.start,end:b.end})),...structure.blocks]){
      const range=this.foldingRange(model,block.start,block.end);
      if(range)ranges.push({...range,kind:block.kind==='comment'?monaco.languages.FoldingRangeKind.Comment:undefined});
    }
    return ranges;
  },
  foldingRange(model,startOffset,endOffset) {
    const start=model.getPositionAt(startOffset).lineNumber,position=model.getPositionAt(endOffset);
    const end=position.lineNumber-(model.getLineContent(position.lineNumber).slice(position.column-1).trim()?1:0);
    return end>start?{start,end}:null;
  },
  async foldLevel(level) {
    await this.ready;if(!this.editor.getModel())return;
    if(level==='all')return this.editor.getAction('editor.foldAll').run();
    await this.editor.getAction('editor.unfoldAll').run();
    if(level===0)return;
    const model=this.editor.getModel(),selectionLines=this.tags(model).pairs.filter(([open])=>open.depth===level)
      .map(([open,close])=>this.foldingRange(model,open.start,close.end)).filter(Boolean).map(range=>range.start-1);
    if(selectionLines.length)await this.editor.getAction('editor.fold').run({levels:1,selectionLines});
  },
  matchTags() {
    const model = this.editor.getModel();
    if (!model) return;
    const offset = model.getOffsetAt(this.editor.getPosition());
    const pair = this.tags(model).pairs.find(tags => tags.some(tag => tag.start <= offset && offset <= tag.end));
    if (!this.matches) this.matches = this.editor.createDecorationsCollection();
    this.matches.set(pair ? pair.map(tag => {
      const start = model.getPositionAt(tag.start), end = model.getPositionAt(tag.end);
      return {range: new monaco.Range(start.lineNumber,start.column,end.lineNumber,end.column),
        options: {inlineClassName: 'xml-tag-match'}};
    }) : []);
  },
  context(d) {return {session_id: d.session_id, document_id: d.document_id};},
  dirty(d) {return !!d && d.model.getValue() !== d.baseline;},
  content(d) {return this.dirty(d) ? d.model.getValue() : d.content;},
  draftKey(d) {return this.draftPrefix+JSON.stringify([d.device,d.fingerprint,d.user,d.path]);},
  persistDraft(d) {
    if(!this.draftsAllowed)return;
    try {
      if (!this.dirty(d)) {
        if(d.draftOwned&&!this.documents.some(other=>other!==d&&this.dirty(other)&&this.draftKey(other)===this.draftKey(d)))
          localStorage.removeItem(this.draftKey(d));
        return;
      }
      if(!d.draftOwned&&localStorage.getItem(this.draftKey(d))!==null){
        if(!d.draftCollision){d.draftCollision=true;toast('Borrador anterior conservado: '+d.path+'. Reabre el XML para recuperarlo, o elimina los borradores desde Más antes de actualizar esa copia. El buffer actual sigue en memoria.',true);}
        return;
      }
      const draft = {content: this.content(d), base_hash: d.sha256, updated: Date.now()};
      localStorage.setItem(this.draftKey(d), JSON.stringify(draft));
      d.draftOwned=true;d.draftCollision=false;
    } catch(e) {if (!d.draftError) {d.draftError = true;toast('No se pudo guardar borrador local: '+e.message,true);}}
  },
  async openDocument(path, s=active(),service=null) {
    if (!s) return;
    if (!this.apiCompatible) throw Error(this.compatibilityMessage);
    await this.ready;
    let d = this.documents.find(item => item.session_id === s.session_id && item.path === path);
    if (!d) {
      const result = await req('/xml/open', {session_id:s.session_id,path});
      d = await this.buildDocument(result,s);
    }
    if(service){
      d.relatedServices=[...new Set([...(d.relatedServices||[]),service.name])];
    }
    if (state.active === s.session_id) {this.showDocument(d);await selectTool('xml');this.editor.focus();}
    return d;
  },
  async restoreDocuments(s) {
    if (!this.apiCompatible) return;
    const items = await req('/xml/documents',{session_id:s.session_id});
    if (!items.length) return;
    await this.ready;
    for (const result of items) await this.buildDocument(result,s);
  },
  async buildDocument(result,s) {
      const model = monaco.editor.createModel(result.content, 'xml', monaco.Uri.parse('atlxml://'+s.session_id+'/'+result.document_id));
      model.setEOL(result.eol === 'CRLF' ? monaco.editor.EndOfLineSequence.CRLF : monaco.editor.EndOfLineSequence.LF);
      const d = {...result, user:s.user, model, baseline:model.getValue(), status:'Sin modificaciones'};
      this.documents.push(d);
      model.onDidChangeContent(() => {
        d.status = this.dirty(d)?'Modificado':'Sin modificaciones';this.renderDocuments();
        if(!$('documentSearch').classList.contains('hidden')){
          clearTimeout(this.searchTimer);this.searchTimer=setTimeout(()=>safe(()=>this.refreshSearch()),100);
        }
        clearTimeout(d.draftTimer);d.draftTimer = setTimeout(() => this.persistDraft(d), 500);
        clearTimeout(d.validationTimer);d.validationTimer = setTimeout(() => safe(() => this.validateDocument(d)), 700);
      });
      let draft;
      try {
        draft=this.draftsAllowed?JSON.parse(localStorage.getItem(this.draftKey(d))||'null'):null;
        if(draft&&typeof draft.content!=='string')throw Error('Contenido de borrador no válido');
      }
      catch(e) {draft=null;toast('Borrador local ilegible: '+e.message,true);}
      if (draft && await confirmBox('Recuperar borrador', `${d.device}\n${d.path}\n${draft.base_hash !== d.sha256 ? 'La versión remota cambió; revisa las diferencias antes de guardar.' : 'Existe un borrador local sin guardar.'}`, 'Recuperar')) {
        d.draftOwned=true;model.setValue(draft.content);
      }
      return d;
  },
  showDocument(d) {
    if (state.doc?.model === this.editor?.getModel()) state.doc.viewState = this.editor.saveViewState();
    state.doc = d || null;
    if(d)workspaceUI.session(d.session_id).documentId=d.document_id;
    this.editor?.setModel(d?.model || null);
    if (d?.viewState) this.editor.restoreViewState(d.viewState);
    this.renderDocuments();
  },
  selectSession() {
    if (!this.editor) return;
    const id=workspaceUI.session().documentId;
    const d=this.documents.find(item=>item.session_id===state.active&&item.document_id===id)||
      this.documents.find(item=>item.session_id===state.active);
    this.showDocument(d);this.renderListeners();
  },
  renderDocuments() {
    this.reviewState?.check();
    $('documentTabs').replaceChildren();
    for (const d of this.documents.filter(item => item.session_id === state.active)) {
      const button = document.createElement('button');
      button.className = 'document-tab'+(d === state.doc?' active':'');
      button.title = d.device+' · '+d.path+' · '+d.status;
      button.innerHTML = `${this.dirty(d)?'● ':''}${escape(d.path.split('/').pop())}<span class="close-document">×</span>`;
      button.onclick = e => e.target.classList.contains('close-document') ? safe(() => this.closeDocument(d)) : this.showDocument(d);
      $('documentTabs').append(button);
    }
    const d = state.doc;
    $('xmlPath').textContent = d ? d.device+' · '+d.path : 'Ningún documento abierto';
    $('xmlStatus').textContent = d ? d.encoding+' · '+d.eol : '—';
    $('editorHint').textContent = d ? d.status+(d.mixed_eol?' · EOL mixtos: cambios normalizan saltos de línea':'') : 'Abre un XML desde SFTP o Servicios';
    $('saveXmlBtn').disabled = !d || !!d.saving || !active()?.editing;
    this.editor?.updateOptions({readOnly: !d || !!d.saving || !active()?.editing});
    this.updateStatus();
  },
  updateStatus() {
    const position=state.view==='xml'&&state.doc?this.editor?.getPosition():null;
    $('footerRight').textContent=position?`Ln ${position.lineNumber} · Col ${position.column}`:'JSON local · sin SQL';
  },
  async validateDocument(d, notify=false, xsd=null) {
    if (!d || d.model.isDisposed()) return false;
    const version = d.model.getVersionId(), content = this.content(d);
    const result = await req('/xml/validate', {...this.context(d),content,xsd:xsd ? await xsd : null});
    if (d.model.isDisposed() || version !== d.model.getVersionId()) return false;
    monaco.editor.setModelMarkers(d.model, 'atl-xml', result.valid?[]:[{
      startLineNumber:result.line || 1,endLineNumber:result.line || 1,startColumn:result.column || 1,
      endColumn:(result.column || 1)+1,message:result.message,severity:monaco.MarkerSeverity.Error}]);
    if (notify) toast(result.message, !result.valid);
    return result.valid;
  },
  async reviewDialog(d, review, content) {
    return new Promise(resolve => {
      const identity={session:d.session_id,id:d.document_id,path:d.path,version:d.model.getVersionId()};
      const modal = $('modal'), panel = modal.querySelector('.modal-panel');
      panel.classList.add('review-panel');
      $('modalTitle').textContent = review.conflict ? 'Conflicto remoto — conservar y comparar' :
        (review.preview?'Comparación local — ':'Revisión de cambios — ')+d.path.split('/').pop();
      $('modalContent').replaceChildren();
      const label = document.createElement('div');
      label.className='review-metadata';
      const s=state.sessions.find(item=>item.session_id===d.session_id);
      const saved=state.data.devices.find(item=>item.host===s?.host&&item.port===s?.port&&item.username===s?.user);
      const plant=state.data.plants.find(item=>item.id===saved?.plant_id);
      const services=d.relatedServices?.length?d.relatedServices:
        state.services.filter(item=>d.path.startsWith(item.directory+'/Configurations/')).map(item=>item.name);
      label.textContent=`Planta: ${plant?.name||'Sin asociar'}\nEquipo: ${s?.label||d.device} · ${d.device}\nSesión SSH: ${d.session_id}\n      Servicio: ${services.join(' / ')||'No determinado'}\nXML: ${d.path.split('/').pop()}\nRuta: ${d.path}\n`+
        (review.preview?'Comparación local; estado remoto no comprobado. No autoriza escritura.':
          review.conflict ? 'El buffer local no se descarta. Adoptar la base remota NO escribe: exige otra revisión.' :
        'Respaldo obligatorio, reemplazo POSIX y readback. No inicia ni reinicia servicios.'+(d.mixed_eol?'\nLos saltos mixtos se normalizarán: revisa antes de aceptar.':''));
      const summary=document.createElement('div');summary.className='review-summary';
      if(review.summary) {
        const counts=review.summary;
        summary.textContent=`${counts.modified} líneas modificadas · ${counts.added} añadidas · ${counts.removed} eliminadas · ${counts.change_blocks} bloques de cambios contiguos\n`+
          `XML: ${review.valid?'válido (sintaxis, no certificación industrial)':'no validado'} · Remoto: sin cambios al revisar\nRespaldo previsto: ${review.backup}`+
          (counts.only_line_endings?'\nSolo cambiaron los finales de línea; el texto de las líneas es idéntico.':'');
      }
      const choices = document.createElement('div');choices.className = 'review-choices';
      const host = document.createElement('div');host.className = 'review-diff';
      const invalid=document.createElement('div');invalid.className='review-invalid';
      $('modalContent').append(label,summary,invalid,choices,host);modal.classList.remove('hidden');
      const before = monaco.editor.createModel(review.conflict ? review.original : d.content, 'xml');
      const after = monaco.editor.createModel(content, 'xml');
      const diff = monaco.editor.createDiffEditor(host, {theme:'atl-dark',readOnly:true,automaticLayout:true,occurrencesHighlight:'off',
        minimap:{enabled:false},renderSideBySide:true});
      diff.setModel({original:before,modified:after});
      if (review.conflict) {
        for (const [name,a,b] of [['Original / Local',review.original,content],['Original / Remoto',review.original,review.remote],['Remoto / Local',review.remote,content]]) {
          const button = document.createElement('button');button.className='secondary-btn';button.textContent=name;
          button.onclick=()=>{before.setValue(a);after.setValue(b);};choices.append(button);
        }
      }
      const done = value => {
        if(value&&!this.reviewState.check())return;
        this.reviewState=null;
        modal.classList.add('hidden');panel.classList.remove('review-panel');diff.dispose();before.dispose();after.dispose();
        $('modalOk').onclick=null;$('modalCancel').onclick=null;$('modalOk').disabled=false;resolve(value);
      };
      this.reviewState={check:()=>{
        const valid=review.preview||(this.reviewMatches(d,content)&&identity.session===d.session_id&&
          identity.id===d.document_id&&identity.path===d.path&&identity.version===d.model.getVersionId());
        $('modalOk').disabled=!valid;
        invalid.textContent=valid?'':'Cambió el documento, buffer, sesión o permiso. Cancela y revisa nuevamente.';
        return valid;
      }};
      this.reviewState.check();
      const edit=document.createElement('button');edit.className='secondary-btn';edit.textContent='Volver a editar';
      edit.onclick=()=>done(false);choices.append(edit);
      $('modalCancel').classList.remove('hidden');$('modalCancel').textContent='Cancelar';
      $('modalOk').textContent=review.preview?'Cerrar comparación':review.conflict?'Adoptar remoto como base':'Guardar con respaldo';
      $('modalOk').onclick=()=>done(!review.preview);$('modalCancel').onclick=()=>done(false);
      $('modalCancel').focus();
    });
  },
  reviewMatches(d,content) {
    return state.active===d.session_id&&state.doc===d&&this.documents.includes(d)&&!d.model.isDisposed()&&
      this.content(d)===content&&!!active()?.editing;
  },
  async saveDocument(d) {
    if (!d) {toast('Abre primero un XML',true);return false;}
    if(!$('modal').classList.contains('hidden')){toast('Cierra el diálogo actual antes de guardar',true);return false;}
    if (d.saving) return false;
    if (!this.dirty(d)) return true;
    d.saving=true;d.status='Guardando';this.renderDocuments();
    const version=d.model.getVersionId();
    try {
      if (!await this.validateDocument(d,true)) return false;
      if(version!==d.model.getVersionId()||!this.reviewMatches(d,this.content(d)))throw Error('El contexto cambió antes de revisar');
      const content=this.content(d), review=await req('/xml/review',{...this.context(d),content});
      if(version!==d.model.getVersionId()||!this.reviewMatches(d,content))throw Error('El contexto cambió durante la revisión');
      if (review.conflict) {
        d.status='Conflicto remoto';
        if (await this.reviewDialog(d,review,content)) {
          const base=await req('/xml/rebase',{...this.context(d),remote_hash:review.remote_hash,confirmed:true});
          d.content=base.content;d.sha256=base.sha256;d.encoding=base.encoding;
          d.baseline=base.content.replace(/\r\n|\r|\n/g,d.model.getEOL());
          d.status='Base remota adoptada; revisa y guarda nuevamente';this.persistDraft(d);
        }
        return false;
      }
      if (!await this.reviewDialog(d,review,content)) return false;
      if (version!==d.model.getVersionId()||!this.reviewMatches(d,content)) throw Error('El contexto cambió durante la revisión');
      const result=await req('/sftp/save-xml',{...this.context(d),content,review_token:review.review_token,confirmed:true});
      d.content=content;d.baseline=d.model.getValue();d.sha256=result.sha256;d.status='Guardado y verificado';d.backup=result.backup;
      this.persistDraft(d);toast('Guardado y verificado. Respaldo: '+result.backup);return true;
    } catch(e) {d.status=/conflicto/i.test(e.message)?'Conflicto remoto':'Error de guardado; buffer conservado';toast(e.message,true);return false;}
    finally {d.saving=false;if(d.status==='Guardando')d.status=this.dirty(d)?'Cambios pendientes':'Sin modificaciones';this.renderDocuments();}
  },
  async guardDocuments(sid=state.active, only=null) {
    const pending=this.documents.filter(d=>d.session_id===sid && (!only || d===only) && (this.dirty(d)||d.saving));
    if (!pending.length) return true;
    if (pending.some(d=>d.saving)) {toast('Espera a que termine el guardado',true);return false;}
    const choice=await optionsModal('Cambios pendientes — '+pending.map(d=>d.path.split('/').pop()).join(', '),
      ['Guardar','Descartar','Cancelar']);
    if (!choice || choice==='Cancelar') return false;
    for (const d of pending) {
      if (choice==='Guardar') {
        if(state.active!==d.session_id&&!await switchSession(d.session_id))return false;
        this.showDocument(d);await selectTool('xml');
        if (!await this.saveDocument(d)) return false;
      }
      else {d.model.setValue(d.content);d.baseline=d.model.getValue();d.status='Sin modificaciones';this.persistDraft(d);}
    }
    return true;
  },
  async leaveView(tool) {
    if(this.documents.some(d=>d.session_id===state.active&&d.saving)){
      toast('Espera a que termine la revisión/guardado',true);return false;
    }
    return true;
  },
  async leaveContext() {return this.leaveView('inventory');},
  async closeDocument(d) {
    if (!await this.guardDocuments(d.session_id,d)) return;
    await req('/xml/close',this.context(d));
    this.disposeDocument(d);
    if (state.doc===d) this.showDocument(this.documents.find(item=>item.session_id===state.active));
    else this.renderDocuments();
  },
  disposeDocument(d) {
    clearTimeout(d.validationTimer);clearTimeout(d.draftTimer);
    this.documents=this.documents.filter(item=>item!==d);d.model.dispose();
    if(!$('documentSearch').classList.contains('hidden'))this.refreshSearch();
  },
  closeSession(sid) {for (const d of [...this.documents]) if(d.session_id===sid)this.disposeDocument(d);},
  async reloadDocument() {
    const d=state.doc;if(!d)return;
    if (!await this.guardDocuments(d.session_id,d)) return;
    const s=state.sessions.find(item=>item.session_id===d.session_id),path=d.path;
    await this.closeDocument(d);await this.openDocument(path,s);
  },
  async downloadCopy(d) {
    if (!d)return;
    const response=await fetch('/api/xml/copy',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...this.context(d),content:this.content(d)})});
    if (!response.ok) {const error=await response.json();toast(error.detail||'No se pudo crear copia local',true);return;}
    this.downloadBlob(await response.blob(),d.path.split('/').pop());
  },
  downloadBlob(blob,name) {
    const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  },
  async searchDocuments() {
    await this.ready;$('documentSearch').classList.remove('hidden');this.refreshSearch();$('searchQuery').focus();
  },
  searchPattern() {
    const query=$('searchQuery').value;
    let source=$('searchRegex').checked?query:query.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    if($('searchWord').checked)source='(?<![\\p{L}\\p{N}_])(?:'+source+')(?![\\p{L}\\p{N}_])';
    return new RegExp(source,'gmu'+($('searchCase').checked?'':'i'));
  },
  scanSearch(text,pattern,limit=200,skip=0) {
    const matches=[];let total=0,match;pattern.lastIndex=0;
    while((match=pattern.exec(text))){
      total++;if(total>skip&&matches.length<limit)matches.push({start:match.index,end:match.index+match[0].length});
      if(!match[0].length)pattern.lastIndex+=text.codePointAt(pattern.lastIndex)>0xFFFF?2:1;
    }
    return {total,matches};
  },
  clearSearchHighlights() {
    for(const d of this.documents)if(d.searchHighlights&&!d.model.isDisposed()){
      d.model.deltaDecorations(d.searchHighlights,[]);d.searchHighlights=[];
    }
  },
  refreshSearch(offset=0) {
    this.clearSearchHighlights();$('searchResults').replaceChildren();this.searchHits=[];this.searchIndex=-1;
    this.searchOffset=offset;this.searchTotal=0;$('searchPages').classList.add('hidden');
    if(!$('searchQuery').value){$('searchCount').textContent='Escribe una búsqueda';return;}
    let pattern;
    try{pattern=this.searchPattern();}
    catch(e){$('searchCount').textContent='Regex no válida';throw Error('Regex no válida: '+e.message);}
    let total=0,skip=offset;
    for(const d of this.documents){
      const result=this.scanSearch(d.model.getValue(),pattern,200-this.searchHits.length,skip);total+=result.total;
      skip=Math.max(0,skip-result.total);
      const decorations=[];
      for(const match of result.matches){
        const a=d.model.getPositionAt(match.start),b=d.model.getPositionAt(match.end);
        const range=new monaco.Range(a.lineNumber,a.column,b.lineNumber,b.column);
        this.searchHits.push({...match,d,range,version:d.model.getVersionId()});
        decorations.push({range,options:{inlineClassName:'xml-search-match'}});
      }
      d.searchHighlights=d.model.deltaDecorations([],decorations);
    }
    this.searchTotal=total;
    $('searchCount').textContent=total+' coincidencias'+(total>200?` · ${offset+1}–${offset+this.searchHits.length}`:'');
    $('searchPages').classList.toggle('hidden',total<=200);
    $('searchPagePrevious').disabled=offset===0;
    $('searchPageNext').disabled=offset+this.searchHits.length>=total;
    this.searchHits.forEach((hit,index)=>{
      const button=document.createElement('button');button.className='search-result';
      button.textContent=`${hit.d.device} · ${hit.d.path} : ${hit.range.startLineNumber}:${hit.range.startColumn}`;
      button.onclick=()=>safe(()=>this.goToSearch(offset+index));$('searchResults').append(button);
    });
  },
  async goToSearch(index) {
    if(index<this.searchOffset||index>=this.searchOffset+this.searchHits.length)this.refreshSearch(Math.floor(index/200)*200);
    const hit=this.searchHits[index-this.searchOffset];if(!hit)return;
    if(hit.d.model.isDisposed()||hit.version!==hit.d.model.getVersionId())throw Error('Resultados desactualizados; busca nuevamente');
    if(state.active!==hit.d.session_id&&!await switchSession(hit.d.session_id))return;
    this.showDocument(hit.d);await selectTool('xml');
    this.searchIndex=index;this.editor.setSelection(hit.range);this.editor.revealRangeInCenter(hit.range);
    $$('#searchResults button').forEach((button,i)=>button.classList.toggle('active',this.searchOffset+i===index));
  },
  async nextSearch(direction) {
    if(!this.searchTotal)return;
    const index=this.searchIndex<0?(direction>0?0:this.searchTotal-1):
      (this.searchIndex+direction+this.searchTotal)%this.searchTotal;
    await this.goToSearch(index);
  },
  async replaceSearch(all) {
    if(!$('searchQuery').value)return;
    const pattern=this.searchPattern(),replacement=$('searchReplacement').value;
    const hit=this.searchHits?.[this.searchIndex<0?0:this.searchIndex-this.searchOffset];
    if(!all&&!hit)return;
    const targets=all?this.documents:[hit.d],plans=[];
    for(const d of targets) {
      const text=d.model.getValue(),found=this.scanSearch(text,pattern,0);
      if(!found.total)continue;
      const s=state.sessions.find(item=>item.session_id===d.session_id);
      if(!s?.editing||d.saving)throw Error('Edición bloqueada en '+d.device+'; ningún buffer fue reemplazado');
      let next;
      if(all){
        pattern.lastIndex=0;next=text.replace(pattern,$('searchRegex').checked?replacement:()=>replacement);
      } else {
        if(hit.version!==d.model.getVersionId())throw Error('Resultados desactualizados; busca nuevamente');
        const one=new RegExp(pattern.source,pattern.flags.replace('g','')+'y');one.lastIndex=hit.start;
        next=text.replace(one,$('searchRegex').checked?replacement:()=>replacement);
      }
      if(next!==text)plans.push({d,next});
    }
    for(const {d,next} of plans){
      d.model.pushStackElement();d.model.pushEditOperations([],[{range:d.model.getFullModelRange(),text:next}],()=>null);d.model.pushStackElement();
    }
    this.refreshSearch();toast('Reemplazo aplicado solo a buffers locales; no se escribió en la UC');
  },
  async draftPolicy() {
    const choice=await optionsModal('Borradores XML: '+(this.draftsAllowed?'recuperación local autorizada':'solo memoria'),
      ['Cancelar','Autorizar recuperación local','Desactivar y eliminar borradores']);
    if(choice==='Autorizar recuperación local'){
      if(!await confirmBox('Autorizar almacenamiento XML local','Los XML pueden contener secretos. Los borradores quedarán sin cifrar en este perfil del navegador, asociados a equipo/huella/usuario/ruta. No se almacenan contraseñas SSH. Usa un perfil protegido.','Autorizar'))return;
      localStorage.setItem('atlweb-draft-consent-v1','yes');this.draftsAllowed=true;
      toast('Recuperación local autorizada; los cambios siguen sin escribirse en la UC');
      this.documents.forEach(d=>this.persistDraft(d));
    } else if(choice==='Desactivar y eliminar borradores'){
      this.draftsAllowed=false;localStorage.removeItem('atlweb-draft-consent-v1');
      for(const key of Object.keys(localStorage))if(key.startsWith(this.draftPrefix))localStorage.removeItem(key);
      toast('Borradores locales eliminados; buffers abiertos conservados en memoria');
    }
  },
  async editorOptions() {
    const choice=await optionsModal('Editor XML',['Validar XML','Recargar remoto','Formatear XML','Ajuste de línea','Buscar en documentos','Guardar copia local','Validar con XSD','Recuperar respaldo','Borradores locales']);
    if(choice==='Validar XML')await this.validateDocument(state.doc,true);
    if(choice==='Recargar remoto')await this.reloadDocument();
    if(choice==='Borradores locales')await this.draftPolicy();
    if(choice==='Formatear XML')await this.editor.getAction('editor.action.formatDocument').run();
    if(choice==='Ajuste de línea'){this.wrap=!this.wrap;this.editor.updateOptions({wordWrap:this.wrap?'on':'off'});}
    if(choice==='Buscar en documentos')await this.searchDocuments();
    if(choice==='Guardar copia local')await this.downloadCopy(state.doc);
    if(choice==='Validar con XSD')$('xmlXsd').click();
    if(choice==='Recuperar respaldo'&&state.doc){
      const d=state.doc,path=prompt('Ruta del respaldo de este documento',d.backup||d.path+'.atlweb-backup-');
      if(!path)return;
      const backup=await req('/xml/backup',{...this.context(d),path});
      if(await confirmBox('Recuperar versión al buffer','Reemplaza el buffer local. No escribe en la UC; guardar exigirá revisar y confirmar.','Recuperar'))d.model.setValue(backup.content);
    }
  },
  runner(sid,service,filename) {
    return [...this.listeners.values()].find(item=>!item.diagnostic&&item.session_id===sid&&item.service===service.name&&item.directory===service.directory&&item.filename===filename&&['Starting','Listening','Stopping','Uncertain'].includes(item.state));
  },
  async startListener(filename) {
    if (!this.apiCompatible) {toast(this.compatibilityMessage,true);return;}
    const s=active(),service=state.service;if(!s||!service)return;
    const info=await safe(()=>loadRLInfo(service,filename,s));
    if(!info?.available){toast(info?.reason||'RemoteLog no disponible',true);return;}
    if(!await confirmBox('Escuchar RemoteLog',`${s.host}\n${service.name} / ${filename}\nXML remoto guardado: ${info.address}:${info.port}\nNetcat escuchará en la UC, no en tu PC.`,'Iniciar escucha'))return;
    const item=await safe(()=>req('/remotelog/start',{session_id:s.session_id,service:service.name,directory:service.directory,filename,confirmed:true}));
    if(!item)return;
    this.listeners.set(item.id,{...item,events:[],alerts:[],cursor:0,clearAt:0});
    workspaceUI.session(s.session_id).remoteListener=item.id;
    this.selectedListener=item.id;this.paused=false;
    if(state.active===s.session_id){await selectTool('remotelog');this.renderListeners();renderConfigRows();}
  },
  async stopListener(id) {
    const item=this.listeners.get(id);if(!item)return;
    item.state='Stopping';this.renderListeners();renderConfigRows();
    const result=await safe(()=>req('/remotelog/'+id+'/stop',{}));
    if(result)Object.assign(item,result);
    else {item.state='Uncertain';item.message='No se pudo confirmar la cancelación; consulta el estado del backend';}
    this.renderListeners();renderConfigRows();
  },
  diagnostics(s,service,filename,logs) {
    if(!logs)return;
    const id='diagnostic-'+s.session_id;
    this.listeners.set(id,{id,diagnostic:true,session_id:s.session_id,host:s.host,service:service.name,directory:service.directory,
      filename:'Diagnóstico '+filename,state:'Complete',message:'Salida de comando; no es un listener',
      events:logs.events,alerts:logs.alerts,cursor:logs.cursor,clearAt:0,dropped:logs.dropped});
    workspaceUI.session(s.session_id).logListener=id;
    if(workspaceUI.dockMode==='logs')this.renderListeners();
  },
  async pollListeners() {
    if(this.polling||!this.apiCompatible)return;this.polling=true;
    try {
      const list=await req('/remotelog',null,'GET');
      for(const summary of list) {
        let item=this.listeners.get(summary.id);
        if(!item){item={...summary,events:[],alerts:[],cursor:0,clearAt:0};this.listeners.set(item.id,item);}
        Object.assign(item,summary);
        const data=await req('/remotelog/'+item.id+'?after='+item.cursor,null,'GET');
        Object.assign(item,{state:data.state,message:data.message,cursor:data.cursor,dropped:data.dropped,alerts:data.alerts});
        item.events.push(...data.events);
        let bytes=0;const kept=[];
        for(let i=item.events.length-1;i>=0&&kept.length<5000;i--){bytes+=item.events[i].original.length*4;if(bytes>2*1024*1024)break;kept.push(item.events[i]);}
        item.events=kept.reverse();
      }
      for(const [id,item] of this.listeners)if(!item.diagnostic&&!list.some(row=>row.id===id))this.listeners.delete(id);
      if(this.pollError){this.pollError=false;toast('RemoteLog: conexión con backend recuperada');}
      if(workspaceUI.session().dockOpen&&workspaceUI.dockMode!=='terminal')this.renderListeners();if(state.view==='services')renderConfigRows();
    } catch(e) {if(e.status===404){this.apiCompatible=false;toast(this.compatibilityMessage,true);}else if(!this.pollError){this.pollError=true;toast('RemoteLog: no se pudo consultar backend: '+e.message,true);}}
    finally{this.polling=false;}
  },
  logView() {return workspaceUI.session().logViews[workspaceUI.dockMode==='logs'?'logs':'remotelog'];},
  renderListeners(force=false) {
    const logs=workspaceUI.dockMode==='logs',current=workspaceUI.session(),key=logs?'logListener':'remoteListener';
    const mine=[...this.listeners.values()].filter(item=>item.session_id===state.active&&!!item.diagnostic===logs);
    this.selectedListener=current[key];
    if(!mine.some(item=>item.id===this.selectedListener)){
      this.selectedListener=mine[0]?.id||null;Object.assign(this.logView(),{paused:false,pauseCursor:null,pauseSnapshot:null});
    }
    current[key]=this.selectedListener;
    this.paused=this.logView().paused;
    $('rlSelect').replaceChildren();
    for(const item of mine){const option=document.createElement('option');option.value=item.id;option.textContent=item.service+' / '+item.filename+' · '+item.state;$('rlSelect').append(option);}
    $('rlSelect').value=this.selectedListener||'';
    const selected=this.listeners.get(this.selectedListener);
    $('rlStop').disabled=!selected||selected.diagnostic||!['Starting','Listening'].includes(selected.state);
    $('rlRelease').disabled=!selected||(!selected.diagnostic&&!['Stopped','Error'].includes(selected.state));
    $('rlPause').textContent=this.paused?'Resume':'Pause View';
    $('rlStatus').textContent=selected?`${selected.host} · ${selected.state}: ${selected.message} · descartados por límite: ${selected.dropped||0}`:'Sin listener seleccionado';
    this.renderLogs(true,force);
  },
  renderLogs(follow=true,force=false) {
    if(this.paused&&!force)return;
    const view=this.logView();
    const item=view.paused&&view.pauseSnapshot?view.pauseSnapshot:this.listeners.get(this.selectedListener);
    const out=$('rlOutput'),search=$('rlSearch').value.toLowerCase(),severity=$('rlFilter').value;
    const lines=(item?.events||[]).filter(event=>event.id>(item?.clearAt||0)&&(!view.paused||event.id<=view.pauseCursor)&&(!severity||severity===event.severity)&&
      (!search||(event.text+' '+event.device+' '+event.parameter).toLowerCase().includes(search)));
    const atBottom=out.scrollTop+out.clientHeight>=out.scrollHeight-30;
    let top=out.scrollTop;
    if(follow&&atBottom)top=Math.max(0,lines.length*22-out.clientHeight);
    top=Math.max(0,Math.min(top,Math.max(0,lines.length*22-out.clientHeight)));
    const start=Math.max(0,Math.floor(top/22)-10),end=Math.min(lines.length,start+Math.ceil(out.clientHeight/22)+20);
    const fragment=document.createDocumentFragment(),before=document.createElement('div'),after=document.createElement('div');
    before.style.height=(start*22)+'px';after.style.height=((lines.length-end)*22)+'px';fragment.append(before);
    for(const event of lines.slice(start,end)){const row=document.createElement('div');row.className='log-line '+event.severity;row.textContent=event.text;row.title=event.original;fragment.append(row);}
    fragment.append(after);out.replaceChildren(fragment);out.scrollTop=top;
    $('rlAlerts').replaceChildren();
    $('rlAlertCount').textContent='Alertas agrupadas · '+(item?.alerts?.length||0)+' (no se resuelven por un OK)';
    for(const alert of item?.alerts||[]){const row=document.createElement('div');row.className='log-alert '+alert.severity;
      row.textContent=`${alert.count} × ${alert.device} ${alert.parameter} ${alert.reason}: ${alert.text}`;
      row.title=`Primera: ${new Date(alert.first*1000).toLocaleString()} · Última: ${new Date(alert.last*1000).toLocaleString()} · Sesión: ${alert.session_id}`;$('rlAlerts').append(row);}
  },
  async exportLogs() {
    const item=this.listeners.get(this.selectedListener);if(!item)return;
    if(item.diagnostic){this.downloadBlob(new Blob([item.events.map(event=>event.original).join('')],{type:'text/plain;charset=utf-8'}),'Diagnostico.txt');return;}
    const response=await fetch('/api/remotelog/'+item.id+'/export');
    if(!response.ok){toast('No se pudo exportar la captura',true);return;}
    this.downloadBlob(await response.blob(),item.filename+'.log');
  }
};
engineering.init();
bootstrap();
