/* Browser-only fixtures: all API calls and PTYs are simulated. */
window.fixture = {
  calls:[], sockets:[],
  xml:'<Configuration>\n<xSerialInterfaces>\n<!-- <fake>\n<item>not active</item>\n</fake> -->\n<item>\n<level4>\n<level5>\n<level6>\n<level7>\n<level8>\n<level9>\nvalue\n</level9>\n</level8>\n</level7>\n</level6>\n</level5>\n</level4>\n<![CDATA[\n<fake>not an element</fake>\n]]>\n</item>\n<item>\n<value>2</value>\n</item>\n</xSerialInterfaces>\n<xLANInterfaces>\n<item>\n<value>3</value>\n</item>\n</xLANInterfaces>\n</Configuration>',
  assert(value,message){if(!value)throw Error(message);},
  async setup(){
    await engineering.ready;await terminalUI.ready;
    state.data={devices:[],plants:[]};
    state.sessions=[{session_id:'one',host:'192.0.2.1',port:22,user:'test',editing:true,label:'UC TEST 1',remotePath:'/home/MoxaApp'},
      {session_id:'two',host:'192.0.2.2',port:22,user:'test',editing:true,label:'UC TEST 2',remotePath:'/home/SmartBridge2'}];
    state.active='one';showWorkspace();
    this.one=await this.document('one','a',this.xml);
    this.other=await this.document('one','b','<root>\n<value>2</value>\n</root>');
    this.two=await this.document('two','c','<root>\n<value>3</value>\n</root>');
    engineering.showDocument(this.one);await selectTool('xml');engineering.editor.focus();
  },
  async document(sid,id,content){
    const s=state.sessions.find(item=>item.session_id===sid);
    return engineering.buildDocument({document_id:id,session_id:sid,path:s.remotePath+'/Configurations/'+(id==='b'?'SECOND.xml':'TEST.xml'),
      device:s.host+':22',fingerprint:'SHA256:fixture',content,sha256:'original-'+id,encoding:'utf-8',eol:'LF'},
      s);
  },
  collapsed(){return engineering.editor.saveViewState().contributionsState['editor.contrib.folding']?.collapsedRegions||[];},
  checkFold(level){
    const expected=level===0?[]:engineering.tags(this.one.model).pairs
      .filter(([open])=>open.depth===level)
      .map(([open])=>this.one.model.getPositionAt(open.start).lineNumber)
      .filter(line=>engineering.foldingRanges(this.one.model).some(range=>range.start===line));
    const actual=this.collapsed().map(region=>region.startLineNumber);
    this.assert(JSON.stringify(actual.sort((a,b)=>a-b))===JSON.stringify(expected.sort((a,b)=>a-b)),
      'Folding depth '+level+': expected '+expected+' got '+actual);
    this.assert(this.one.model.getValue()===this.xml,'Folding changed XML content');
    this.assert(!engineering.tags(this.one.model).tokens.some(tag=>tag.name==='fake'),'Comment/CDATA tag interpreted as active XML');
  },
  change(d,text){
    d.model.pushStackElement();
    d.model.pushEditOperations([],[{range:d.model.getFullModelRange(),text}],()=>null);
    d.model.pushStackElement();
  },
  query(text,{regex=false,matchCase=false,word=false}={}){
    $('searchQuery').value=text;$('searchRegex').checked=regex;$('searchCase').checked=matchCase;$('searchWord').checked=word;
    $('documentSearch').classList.remove('hidden');engineering.refreshSearch();
  },
  inputs(socket){return socket.sent.map(data=>JSON.parse(data)).filter(data=>data.type==='input').map(data=>data.text).join('');},
  terminalText(entry){
    let text='';for(let i=0;i<entry.terminal.buffer.active.length;i++)text+=entry.terminal.buffer.active.getLine(i).translateToString();
    return text;
  }
};
const nativeFetch=window.fetch.bind(window);
window.fetch=async(url,options={})=>{
  const path=new URL(url,location.href).pathname;
  if(!path.startsWith('/api/'))return nativeFetch(url,options);
  const body=options.body?JSON.parse(options.body):null;fixture.calls.push({path,body});
  let result;
  if(path==='/api/health')result={api_contract:'xml-remotelog-v1',workspace_contract:'xml-workspace-v1',version:'0.4.0'};
  else if(path==='/api/workspace')result={devices:[],plants:[]};
  else if(path==='/api/ssh/sessions'||path==='/api/remotelog'||path==='/api/tunnels')result=[];
  else if(path==='/api/services/discover')result={services:[]};
  else if(path==='/api/services/action')result={verified:true,logs:{events:[],alerts:[],cursor:0,dropped:0},states:{TEST:{runtime:'running',startup:'enabled'}}};
  else if(path==='/api/remotelog/info')result={available:false,reason:'Fixture: RemoteLog disabled'};
  else if(path==='/api/modbus/read')result={values:[42],latency_ms:2,tx:'00 01',rx:'00 2A'};
  else if(path==='/api/modbus/write')result={tx:'00 02',rx:'ACK'};
  else if(path==='/api/xml/validate')result={valid:true,message:'Validación simulada'};
  else if(path==='/api/xml/review')result={conflict:false,valid:true,review_token:'fixture-token',backup:'/home/MoxaApp/Configurations/TEST.xml.atlweb-backup-fixture',
    summary:{added:0,removed:0,modified:1,change_blocks:1},diff:'fixture'};
  else if(path==='/api/sftp/save-xml')result={verified:true,backup:'/home/MoxaApp/Configurations/TEST.xml.atlweb-backup-fixture',sha256:'saved'};
  else if(path==='/api/xml/close')result={closed:true};
  else if(path==='/api/sftp/list'){
    const directory=body.path;
    result={path:directory,items:directory.endsWith('/Configurations')?[]:
      [{name:'Configurations',path:directory+'/Configurations',directory:true,size:0}]};
  } else throw Error('API call not mocked: '+path);
  return new Response(JSON.stringify(result),{headers:{'Content-Type':'application/json'}});
};
window.WebSocket=class {
  constructor(url){
    this.url=url;this.readyState=0;this.sent=[];this.closed=false;fixture.sockets.push(this);
    setTimeout(()=>{if(!this.closed){this.readyState=1;this.onopen?.({});}},0);
  }
  send(text){fixture.assert(!this.closed,'Sending to a closed PTY');this.sent.push(text);}
  close(){this.closed=true;this.readyState=3;this.onclose?.({});}
};
