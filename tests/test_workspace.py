import functools
import http.server
import threading
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]

class StaticUI(http.server.SimpleHTTPRequestHandler):
    def translate_path(self,path):
        if path.startswith('/static/'):path=path[7:]
        return super().translate_path(path)
    def log_message(self,*args):pass

@pytest.fixture(scope='module')
def browser():
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(StaticUI,directory=str(ROOT/'app'/'static')))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with sync_playwright() as playwright:
            instance=playwright.chromium.launch()
            yield instance,f'http://127.0.0.1:{server.server_port}'
            instance.close()
    finally:
        server.shutdown();server.server_close();thread.join()

@pytest.fixture
def page(browser):
    instance,url=browser
    context=instance.new_context(viewport={'width':1400,'height':900})
    context.add_init_script((ROOT/'tests'/'workspace_fixture.js').read_text(encoding='utf-8'))
    page=context.new_page()
    errors=[]
    page.on('pageerror',lambda error:errors.append(error.stack))
    page.goto(url)
    page.wait_for_function("typeof engineering !== 'undefined' && engineering.editor !== null")
    page.evaluate("fixture.setup()")
    yield page
    context.close()
    assert not errors, '\n'.join(errors)

@pytest.mark.parametrize('level',range(9))
def test_structural_folding_keyboard_levels(page,level):
    page.keyboard.press(f'Alt+{level}')
    page.wait_for_function("(level)=>fixture.collapsed().length === (level===0?0:engineering.tags(fixture.one.model).pairs.filter(([open])=>open.depth===level&&engineering.foldingRanges(fixture.one.model).some(range=>range.start===fixture.one.model.getPositionAt(open.start).lineNumber)).length)",arg=level)
    page.evaluate("(level)=>fixture.checkFold(level)",level)


def mock_gpm(page):
    page.evaluate("""() => {
      fixture.portalCalls=[];
      fixture.portalConnection=null;
      fixture.portalFailure=false;
      const previous=window.fetch;
      window.fetch=async (url,options={})=>{
        const path=new URL(url,location.href).pathname;
        if(!path.startsWith('/api/gpm/'))return previous(url,options);
        const body=options.body?JSON.parse(options.body):null;
        fixture.portalCalls.push({path,body});
        let result;
        if(path==='/api/gpm/status')result={configured:true,message:'Synthetic contract: no network fields'};
        else if(path==='/api/gpm/plants'||path==='/api/gpm/plants/refresh'){
          if(fixture.portalFailure)return new Response(JSON.stringify({detail:'Synthetic permission denied'}),{status:403,headers:{'Content-Type':'application/json'}});
          result={items:[{id:7,name:'Synthetic plant'},{id:8,name:'Other plant'}],cached:true,queried_at:'2030-01-01'};
        }else if(path==='/api/gpm/plants/7/dataloggers'){
          if(fixture.portalFailure)return new Response(JSON.stringify({detail:'Synthetic permission denied'}),{status:403,headers:{'Content-Type':'application/json'}});
          result={items:[{id:10,name:'<img src=x onerror=alert(1)>',connection:fixture.portalConnection,shared_address:!!fixture.portalConnection},
            {id:11,name:'Synthetic logger B',connection:fixture.portalConnection,shared_address:!!fixture.portalConnection}],
            cached:true,queried_at:'2030-01-01'};
        }else if(path==='/api/gpm/check')result={items:body.datalogger_ids.map(id=>({id,ping:'no_response',tcp:'accessible',checked_at:'2030-01-02'}))};
        else if(path==='/api/gpm/preview'){
          fixture.portalProposed=body.selections[0].connection;
          result={rows:[{id:10,name:'Synthetic UC',action:'Cambios propuestos',previous_connection:null,
            connection:fixture.portalProposed}],can_commit:true,review_token:'synthetic-review',notice:'Only local changes'};
        }else if(path==='/api/gpm/commit'){
          fixture.portalConnection={host:fixture.portalProposed.host,port:fixture.portalProposed.port,origin:'local'};
          result={saved:true};
        }else throw Error('Unexpected GPM fixture route: '+path);
        return new Response(JSON.stringify(result),{headers:{'Content-Type':'application/json'}});
      };
    }""")


def test_gpm_navigation_configuration_review_and_no_automatic_checks(page):
    mock_gpm(page)
    page.locator('#railGpm').click()
    page.locator('#gpmSearch').fill('7')
    page.locator('#gpmPlants button').click()
    page.wait_for_function('gpmUI.rows.length===2')
    assert page.locator('#gpmRows img').count() == 0
    assert page.evaluate("fixture.portalCalls.every(call=>!call.path.endsWith('/check'))")
    assert page.locator('#gpmRows button').filter(has_text='Conectar').first.is_disabled()
    page.locator('#gpmRows button').filter(has_text='Acceso').first.click()
    page.locator('#gpmEditor input[type=text]').fill('192.0.2.10')
    page.locator('#gpmEditor input[type=number]').fill('2222')
    page.get_by_role('button', name='Revisar cambios', exact=True).click()
    assert page.locator('#toast').inner_text().startswith('Confirma explícitamente')
    assert page.evaluate("!fixture.portalCalls.some(call=>call.path.endsWith('/preview'))")
    page.locator('#gpmEditor input[type=checkbox]').check()
    page.get_by_role('button', name='Revisar cambios', exact=True).click()
    page.locator('#modal').wait_for(state='visible')
    assert '192.0.2.10:2222' in page.locator('#modalContent').inner_text()
    page.locator('#modalCancel').click()
    assert page.evaluate("!fixture.portalCalls.some(call=>call.path.endsWith('/commit'))")
    page.get_by_role('button', name='Revisar cambios', exact=True).click()
    page.locator('#modalOk').click()
    page.wait_for_function('gpmUI.rows[0]?.connection?.port===2222')
    assert 'IP compartida' in page.locator('#gpmRows').inner_text()
    page.locator('#gpmRows input[type=checkbox]').first.check()
    page.locator('#gpmCheckSelected').click()
    page.wait_for_function("gpmUI.rows[0].check?.tcp==='accessible'")
    assert 'Ping sin respuesta' in page.locator('#gpmRows').inner_text()
    assert 'Puerto SSH accesible' in page.locator('#gpmRows').inner_text()
    page.locator('#gpmRows button').filter(has_text='Conectar').first.click()
    assert page.locator('#loginView').is_visible()
    assert page.locator('#gpmView').is_hidden()
    assert page.locator('#host').input_value() == '192.0.2.10'
    assert page.locator('#port').input_value() == '2222'
    assert page.locator('#password').input_value() == ''
    assert page.evaluate("state.sessions.length===2 && fixture.one.model.getValue()===fixture.xml")
    page.locator('#returnSessions').click()
    assert page.locator('#workspaceView').is_visible()
    assert page.locator('#gpmView').is_hidden()


def test_gpm_error_retains_cached_catalog_and_small_viewport(page):
    mock_gpm(page)
    page.locator('#railGpm').click()
    page.get_by_role('button', name='Synthetic plant · 7', exact=True).click()
    page.wait_for_function('gpmUI.rows.length===2')
    page.set_viewport_size({'width':600,'height':600})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.evaluate('fixture.portalFailure=true')
    page.locator('#gpmRefresh').click()
    page.locator('#gpmError').wait_for(state='visible')
    assert page.locator('#gpmPlants button').count() == 2
    assert page.locator('#gpmRows tr').count() == 2
    assert 'caché' in page.locator('#gpmPlantState').inner_text()


@pytest.mark.parametrize('cached', [False, True])
def test_gpm_no_plants_is_not_access_success(page, cached):
    mock_gpm(page)
    page.evaluate("""() => {
      fixture.functionalMessage='Portal devolvió "No Plants": no entregó un catálogo de plantas. Comprueba el usuario asociado a la API Key y su acceso a plantas.';
      const previous=window.fetch;
      window.fetch=async (url,options={})=>{
        const path=new URL(url,location.href).pathname;
        if(path==='/api/gpm/access'||(fixture.failInitialPlants&&path==='/api/gpm/plants')){
          fixture.portalCalls.push({path,body:options.body?JSON.parse(options.body):null});
          return new Response(JSON.stringify({detail:fixture.functionalMessage}),
            {status:502,headers:{'Content-Type':'application/json'}});
        }
        return previous(url,options);
      };
    }""")
    page.evaluate('(cached)=>{fixture.failInitialPlants=!cached;}', cached)
    page.locator('#railGpm').click()
    page.wait_for_function('fixture.portalCalls.some(call=>call.path==="/api/gpm/plants")')
    if cached:
        page.wait_for_function('gpmUI.plants?.length===2')
    else:
        page.locator('#gpmError').wait_for(state='visible')
    previous_date = page.locator('#gpmLastSuccess').inner_text()
    assert 'no confirma acceso a Portal' in page.locator('#gpmConfiguration').inner_text()
    page.evaluate("""() => {
      fixture.toasts=[];
      const previousToast=toast;
      toast=(message,error=false)=>{fixture.toasts.push({message,error});return previousToast(message,error);};
      toast('Acceso a Portal verificado.');
      fixture.toasts=[];
    }""")
    page.locator('#gpmAccess').click()
    page.wait_for_function('!$("gpmAccess").disabled')
    assert 'No Plants' in page.locator('#gpmError').inner_text()
    assert page.locator('#gpmLastSuccess').inner_text() == previous_date
    assert page.locator('#toast').is_hidden()
    assert page.evaluate('fixture.toasts.every(item=>item.error)')
    assert page.locator('#gpmPlants button').count() == (2 if cached else 0)
    state_text = page.locator('#gpmPlantState').inner_text()
    assert ('caché' if cached else 'Consulta fallida') in state_text


def test_gpm_access_does_not_report_success_when_catalog_reload_fails(page):
    mock_gpm(page)
    page.locator('#railGpm').click()
    page.wait_for_function('gpmUI.plants?.length===2')
    page.evaluate("""() => {
      fixture.toasts=[];
      const previous=window.fetch;
      window.fetch=async (url,options={})=>{
        const path=new URL(url,location.href).pathname;
        if(path==='/api/gpm/access')return new Response(JSON.stringify({ok:true}),
          {headers:{'Content-Type':'application/json'}});
        if(path==='/api/gpm/plants')return new Response(JSON.stringify({detail:'Synthetic catalog failure'}),
          {status:502,headers:{'Content-Type':'application/json'}});
        return previous(url,options);
      };
      const previousToast=toast;
      toast=(message,error=false)=>{fixture.toasts.push({message,error});return previousToast(message,error);};
    }""")
    page.locator('#gpmAccess').click()
    page.wait_for_function('!$("gpmAccess").disabled')
    assert 'Synthetic catalog failure' in page.locator('#gpmError').inner_text()
    assert page.evaluate('fixture.toasts.every(item=>item.error)')
    assert page.locator('#gpmPlants button').count() == 2

@pytest.mark.parametrize('width,height,zoom',[
    (1920,1080,1),(1600,900,1),(1366,768,1),(1024,700,1),(600,600,1),(1366,768,1.25)])
def test_compact_layout_dimensions_and_no_page_overflow(page,width,height,zoom):
    page.set_viewport_size({'width':width,'height':height})
    page.evaluate("(zoom)=>{document.body.style.zoom=zoom;workspaceUI.apply();}",zoom)
    page.evaluate("""()=>{
      const box=id=>$(id).getBoundingClientRect();
      const scale=box('engineeringWorkspace').width/$('engineeringWorkspace').clientWidth;
      fixture.assert(document.querySelector('.topbar').getBoundingClientRect().height/scale<=52,'Header is not compact');
      fixture.assert(!document.querySelector('.device-header'),'Duplicate device header remains');
      fixture.assert(document.querySelectorAll('.primary-tabs [data-tool]').length===5,'Industrial tabs changed');
      fixture.assert($('dockPanel').classList.contains('hidden'),'Auxiliary panel is not closed by default');
      fixture.assert(box('xmlEditor').height>=box('engineeringWorkspace').height*.65,'XML editor lost usable height');
      fixture.assert(document.documentElement.scrollWidth<=innerWidth,'Whole page horizontally overflows');
      fixture.assert($('workspaceView').getBoundingClientRect().bottom<=innerHeight+1,'Workspace footer is outside the viewport');
    }""")
    page.locator('#terminalToggle').click()
    page.wait_for_function('terminalUI.connected()')
    page.evaluate("""()=>{
      const root=$('engineeringWorkspace'),panel=$('dockPanel'),scale=root.getBoundingClientRect().width/root.clientWidth;
      const width=panel.getBoundingClientRect().width/scale;
      fixture.assert(width>=280,'Right panel is narrower than 280px');
      fixture.assert(width<=Math.max(280,root.clientWidth*.55)+1,'Right panel exceeds its configured limit');
      fixture.assert(document.documentElement.scrollWidth<=innerWidth,'Open panel caused page overflow');
    }""")

def test_right_bottom_resize_preserves_terminal_channel_and_editor(page):
    page.locator('#terminalToggle').click()
    page.wait_for_function('terminalUI.connected()')
    page.evaluate("""()=>{
      fixture.entry=terminalUI.entry;fixture.socket=terminalUI.entry.ws;
      fixture.change(fixture.one,'<root>modified</root>');
      fixture.entry.terminal.write('persistent history\\r\\n');
      fixture.beforeWidth=$('dockPanel').getBoundingClientRect().width;
      fixture.beforeResize=fixture.socket.sent.length;
    }""")
    divider=page.locator('#dockDivider')
    box=divider.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.down()
    page.mouse.move(box['x']-80,box['y']+box['height']/2)
    page.mouse.up()
    page.wait_for_function("$('dockPanel').getBoundingClientRect().width>fixture.beforeWidth+60")
    divider.focus()
    page.keyboard.press('ArrowRight')
    page.locator('#dockMenu summary').click()
    page.locator('#dockBottom').click()
    page.wait_for_function("$('dockDivider').getAttribute('aria-orientation')==='horizontal'")
    divider.focus()
    page.keyboard.press('ArrowUp')
    page.locator('#dockMaximize').click()
    page.wait_for_function("$('engineeringWorkspace').classList.contains('dock-maximized')")
    page.locator('#dockMaximize').click()
    page.locator('#dockMenu summary').click()
    page.locator('#dockRight').click()
    page.locator('#dockHide').click()
    page.evaluate("workspaceUI.openDock('terminal')")
    page.wait_for_function("fixture.terminalText(terminalUI.entry).includes('persistent history')")
    page.evaluate("""()=>{
      fixture.assert(terminalUI.entry===fixture.entry&&terminalUI.entry.ws===fixture.socket,'Panel operation recreated PTY');
      fixture.assert(fixture.sockets.length===1&&!fixture.socket.closed,'Panel operation reconnected PTY');
      fixture.assert(fixture.socket.sent.length>fixture.beforeResize,'PTY resize was not sent');
      fixture.assert(fixture.one.model.getValue()==='<root>modified</root>','Panel operation changed XML');
      engineering.editor.focus();
    }""")
    page.keyboard.press('Control+z')
    page.wait_for_function("fixture.one.model.getValue()===fixture.xml")

def test_showing_closed_terminal_requires_explicit_reconnect(page):
    page.locator('#terminalToggle').click()
    page.wait_for_function('terminalUI.connected()')
    page.evaluate("terminalUI.entry.ws.close();workspaceUI.hideDock();workspaceUI.openDock('terminal')")
    page.evaluate("""()=>{
      fixture.assert(fixture.sockets.length===1&&!terminalUI.connected(),'Showing panel silently reconnected closed channel');
    }""")
    page.locator('#terminalReconnect').click()
    page.wait_for_function('terminalUI.connected()&&fixture.sockets.length===2')

def test_global_navigation_returns_without_reconnecting_or_losing_forms(page):
    page.evaluate("selectTool('modbus')")
    page.locator('#mbHost').fill('192.0.2.10')
    page.locator('#terminalToggle').click()
    page.wait_for_function('terminalUI.connected()')
    page.evaluate("fixture.entry=terminalUI.entry")
    page.locator('#railSaved').click()
    page.locator('#returnSessions').wait_for(state='visible')
    page.locator('#returnSessions').click()
    page.wait_for_function("state.active==='one'&&!$('workspaceView').classList.contains('hidden')")
    assert page.locator('#mbHost').input_value()=='192.0.2.10'
    page.evaluate("""()=>{
      fixture.assert(terminalUI.entry===fixture.entry&&!fixture.entry.ws.closed,'Global navigation replaced terminal');
      fixture.assert(fixture.sockets.length===1,'Global navigation reconnected terminal');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/ssh/connect'),'Global navigation created SSH session');
    }""")

def test_modbus_write_confirmation_and_ack_keep_original_destination(page):
    page.evaluate("selectTool('modbus')")
    page.locator('#mbHost').fill('192.0.2.10')
    page.locator('#mbWriteEnabled').check()
    page.locator('#mbWriteValues').fill('100')
    page.evaluate("()=>{fixture.pendingWrite=writeModbus();}")
    assert '192.0.2.10' in page.locator('#modalContent').inner_text()
    page.evaluate("switchSession('two')")
    page.evaluate("selectTool('modbus')")
    page.locator('#mbHost').fill('192.0.2.20')
    page.locator('#modalOk').click()
    page.evaluate("fixture.pendingWrite")
    assert page.locator('#mbTrace').text_content()=='Sin tramas'
    page.evaluate("switchSession('one')")
    page.locator('.mb-traces summary').click()
    assert 'ACK' in page.locator('#mbTrace').inner_text()
    page.evaluate("""()=>{
      const writes=fixture.calls.filter(call=>call.path==='/api/modbus/write');
      fixture.assert(writes.length===1&&writes[0].body.host==='192.0.2.10','Write was retargeted or retried');
    }""")

def test_tunnel_late_listing_does_not_replace_another_uc_or_recreate_resources(page):
    page.evaluate("""async()=>{
      await selectTool('tunnels');
      const previous=window.fetch;
      window.fetch=async(url,options)=>{
        if(new URL(url,location.href).pathname==='/api/tunnels'){
          fixture.calls.push({path:'/api/tunnels',method:options.method});
          if(!fixture.tunnelDelayed){fixture.tunnelDelayed=true;await new Promise(resolve=>fixture.releaseTunnels=resolve);}
          return new Response(JSON.stringify([
            {id:'t-one',session_id:'one',local_port:1502,remote_host:'192.0.2.100',remote_port:502},
            {id:'t-two',session_id:'two',local_port:2502,remote_host:'192.0.2.200',remote_port:502}
          ]),{headers:{'Content-Type':'application/json'}});
        }return previous(url,options);
      };
      fixture.pendingTunnels=loadTunnels();
    }""")
    page.locator('#tunHost').fill('192.0.2.100')
    page.evaluate("switchSession('two')")
    page.evaluate("selectTool('tunnels')")
    page.wait_for_function("$('tunnelList').textContent.includes('2502')")
    page.evaluate("fixture.releaseTunnels();fixture.pendingTunnels")
    page.wait_for_function("$('tunnelList').textContent.includes('2502')&&!$('tunnelList').textContent.includes('1502')")
    page.evaluate("switchSession('one')")
    page.wait_for_function("$('tunnelList').textContent.includes('1502')")
    assert page.locator('#tunHost').input_value()=='192.0.2.100'
    page.evaluate("""()=>{
      fixture.assert(fixture.calls.filter(call=>call.path==='/api/tunnels'&&call.method).every(call=>call.method==='GET'),
        'Switching UC created or removed tunnels');
    }""")

def test_files_view_reuses_explorer_and_preserves_xml_model(page):
    page.evaluate("fixture.files=$('tool-files');fixture.model=engineering.editor.getModel();")
    page.locator('[data-tool="files"]').click()
    page.wait_for_function("$('tool-files').parentElement===$('toolContent')")
    page.locator('[data-tool="xml"]').click()
    page.wait_for_function("$('tool-files').parentElement===$('explorerPane')")
    page.evaluate("""()=>{
      fixture.assert($('tool-files')===fixture.files,'Files view duplicated explorer');
      fixture.assert(engineering.editor.getModel()===fixture.model,'Files view replaced XML model');
      fixture.assert($('footerRight').textContent.includes('Ln '),'XML cursor status disappeared');
    }""")

def test_log_filters_pause_and_selection_are_independent_by_mode_and_uc(page):
    page.evaluate("""async()=>{
      clearInterval(engineering.pollTimer);
      const listener=(id,sid,diagnostic,text)=>({id,session_id:sid,diagnostic,service:'MoxaApp',filename:'TEST.xml',
        state:diagnostic?'Complete':'Listening',message:'fixture',events:[{id:1,severity:'info',text},
        {id:2,severity:'error',text:'failure '+sid}],alerts:[],cursor:2,clearAt:0});
      engineering.listeners.set('one-remote',listener('one-remote','one',false,'remote one'));
      engineering.listeners.set('one-logs',listener('one-logs','one',true,'diagnostic one'));
      engineering.listeners.set('two-remote',listener('two-remote','two',false,'remote two'));
      workspaceUI.session('one').remoteListener='one-remote';workspaceUI.session('one').logListener='one-logs';
      workspaceUI.session('two').remoteListener='two-remote';await workspaceUI.openDock('remotelog');
    }""")
    page.locator('#rlFilter').select_option('error')
    page.locator('#rlSearch').fill('failure')
    page.locator('#rlPause').click()
    page.evaluate("""()=>{
      const item=engineering.listeners.get('one-remote');
      item.events.push({id:3,severity:'error',text:'failure after pause'});item.cursor=3;
      engineering.renderListeners();
    }""")
    assert 'after pause' not in page.locator('#rlOutput').inner_text()
    page.evaluate("workspaceUI.openDock('logs')")
    page.locator('#rlSearch').fill('diagnostic')
    page.locator('#rlPause').click()
    page.evaluate("""()=>{
      const item=engineering.listeners.get('one-logs');
      item.events=[{id:1,severity:'info',text:'diagnostic replacement'}];item.cursor=1;
      engineering.renderListeners();
    }""")
    page.evaluate("switchSession('two')")
    page.evaluate("workspaceUI.openDock('remotelog')")
    assert page.locator('#rlSearch').input_value()==''
    assert 'remote two' in page.locator('#rlOutput').inner_text()
    page.evaluate("switchSession('one')")
    assert page.locator('#rlSearch').input_value()=='diagnostic'
    assert 'diagnostic one' in page.locator('#rlOutput').inner_text()
    assert 'diagnostic replacement' not in page.locator('#rlOutput').inner_text()
    page.evaluate("workspaceUI.openDock('remotelog')")
    assert page.locator('#rlSearch').input_value()=='failure'
    assert page.locator('#rlFilter').input_value()=='error'
    assert page.locator('#rlPause').inner_text()=='Resume'
    assert 'failure one' in page.locator('#rlOutput').inner_text()
    assert 'after pause' not in page.locator('#rlOutput').inner_text()
    page.locator('#rlPause').click()
    assert 'after pause' in page.locator('#rlOutput').inner_text()

def test_modbus_late_response_and_monitoring_stay_with_original_uc(page):
    page.evaluate("selectTool('tunnels')")
    page.locator('#tunHost').fill('192.0.2.100')
    page.evaluate("selectTool('modbus')")
    page.locator('#mbHost').fill('192.0.2.10')
    page.evaluate("""()=>{
      const previous=window.fetch;
      window.fetch=async(url,options)=>{
        if(new URL(url,location.href).pathname==='/api/modbus/read'&&!fixture.delayed){
          fixture.delayed=true;await new Promise(resolve=>fixture.releaseRead=resolve);
        }return previous(url,options);
      };
      fixture.pendingRead=readModbus();
    }""")
    page.evaluate("switchSession('two')")
    page.evaluate("selectTool('modbus')")
    page.locator('#mbHost').fill('192.0.2.20')
    page.evaluate("fixture.releaseRead();fixture.pendingRead")
    assert page.locator('#mbResult').inner_text()=='Sin lecturas todavía.'
    page.evaluate("switchSession('one')")
    assert page.locator('#mbHost').input_value()=='192.0.2.10'
    assert page.locator('#tunHost').input_value()=='192.0.2.100'
    assert '42' in page.locator('#mbRows').inner_text()
    page.locator('#mbPoll').click()
    page.wait_for_function("fixture.calls.filter(c=>c.path==='/api/modbus/read').length>=2")
    page.evaluate("switchSession('two')")
    page.locator('#mbPoll').click()
    page.wait_for_function("""()=>fixture.calls.filter(c=>c.path==='/api/modbus/read'&&c.body.host==='192.0.2.10').length>=3""")
    page.evaluate("""()=>{
      fixture.assert(workspaceUI.session('one').modbus.poll&&workspaceUI.session('two').modbus.poll,'UC switch stopped monitoring');
      stopModbusMonitoring('one',false);
      fixture.assert(!workspaceUI.session('one').modbus.poll&&workspaceUI.session('two').modbus.poll,'Stop affected the other UC');
      stopModbusMonitoring('two',false);
      fixture.assert(state.rows.every(row=>row.host==='192.0.2.20'),'Old response polluted active results');
    }""")

def test_service_confirmation_retains_original_target_and_cache(page):
    page.evaluate("""async()=>{
      const previous=window.fetch;
      window.fetch=async(url,options)=>{
        if(new URL(url,location.href).pathname==='/api/services/discover')
          return new Response(JSON.stringify({services:[{name:'MoxaApp',directory:'/home/MoxaApp',
            detected:true,configurations:['TEST.xml']}]}),{headers:{'Content-Type':'application/json'}});
        return previous(url,options);
      };
      await discover();await selectTool('services');$('configSearch').value='TEST';renderConfigRows();
      fixture.pendingControl=control('start','TEST.xml');
    }""")
    assert '192.0.2.1' in page.locator('#modalContent').inner_text()
    page.evaluate("switchSession('two')")
    page.locator('#modalOk').click()
    page.evaluate("fixture.pendingControl")
    page.evaluate("""()=>{
      const call=fixture.calls.find(c=>c.path==='/api/services/action'&&c.body.action==='start');
      fixture.assert(call.body.session_id==='one'&&call.body.service==='MoxaApp','Confirmation retargeted operation');
      fixture.assert(workspaceUI.session('one').services.check['MoxaApp|TEST'].runtime==='running','Result lost original UC cache');
    }""")
    page.evaluate("switchSession('one')")
    assert page.locator('#configSearch').input_value()=='TEST'
    assert 'RUNNING' in page.locator('#configBody').inner_text()

def test_malformed_xml_and_folding_menu_preserve_buffer(page):
    page.evaluate("fixture.change(fixture.one,'<root>\\n<!-- unterminated\\n<fake>\\n</fake>')")
    page.locator('#foldMenu summary').click()
    page.locator('[data-fold=\"3\"]').click()
    page.evaluate("""()=>{
      fixture.assert(engineering.tags(fixture.one.model).pairs.length===0,'Invalid comment produced folding nodes');
      fixture.assert(fixture.one.model.getValue().includes('unterminated'),'Folding changed invalid buffer');
    }""")

def test_service_failures_are_visible_and_do_not_run_check(page):
    page.evaluate("""async()=>{
      const previousFetch=window.fetch;
      window.fetch=async(url,options)=>{
        const path=new URL(url,location.href).pathname;
        if(path==='/api/services/discover')return new Response(JSON.stringify({services:[
          {name:'MoxaApp',directory:'/home/MoxaApp',detected:false,configurations:[],error:'No se pudo inspeccionar MoxaApp: permiso denegado'},
          {name:'SmartBridge2',directory:'/home/SmartBridge2',detected:true,configurations:[],error:'No se pudieron leer las configuraciones'}
        ]}),{headers:{'Content-Type':'application/json'}});
        return previousFetch(url,options);
      };
      state.service=null;await discover();await selectTool('services');
      fixture.assert($('serviceWarnings').textContent.includes('permiso denegado'),'Service inspection error was hidden');
      fixture.assert(!$('serviceChips').textContent.includes('MoxaApp'),'Unconfirmed service was presented as installed');
      fixture.assert($('checkAllBtn').disabled,'Check remained enabled for an unreadable service');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/services/action'),'Discovery automatically ran Check for an unreadable service');
    }""")
    page.locator('#serviceChips button').filter(has_text='SmartBridge2').click()
    page.wait_for_function("$('configBody').textContent.includes('No se pudieron leer las configuraciones')")
    page.evaluate("""async()=>{
      window.fetch=async()=>new Response(JSON.stringify({detail:'Tiempo de espera SFTP agotado. Reconecta.'}),
        {status:504,headers:{'Content-Type':'application/json'}});
      await discover();
      fixture.assert($('serviceChips').textContent.includes('Tiempo de espera'),'Discovery timeout was hidden');
      fixture.assert($('configBody').textContent.includes('Tiempo de espera'),'Timeout was shown as an empty inventory');
      fixture.assert($('checkAllBtn').disabled,'Check remained enabled after discovery failed');
    }""")

def test_remotelog_error_filter_after_scrolling_keeps_error_visible(page):
    from app.logs import classify
    raw='{2030-01-01 00:00:00} - [TEST-MODBUS_GENERIC_v2] : parameter COMS STATUS () (ID=2) from UC TEST (ID=247) 00 00 255.000000 (before factor) - 0.000000 (after factor)\n'
    events=[{'id':i+1,**classify(raw if i==16 else f'ordinary log {i}\n')} for i in range(1000)]
    page.evaluate("""async(events)=>{
      clearInterval(engineering.pollTimer);
      engineering.listeners.set('remote-fixture',{id:'remote-fixture',session_id:'one',host:'192.0.2.1',
        service:'MoxaApp',filename:'TEST.xml',state:'Listening',message:'fixture',events,alerts:[],cursor:1000,clearAt:0});
      workspaceUI.session().remoteListener='remote-fixture';await workspaceUI.openDock('remotelog');
      $('rlOutput').scrollTop=$('rlOutput').scrollHeight;engineering.renderLogs(false);
      fixture.assert($('rlOutput').scrollTop>1000,'Fixture did not scroll beyond the error');
    }""",events)
    page.locator('#rlFilter').select_option('error')
    page.locator('#rlOutput .log-line.error').wait_for(state='visible')
    assert '255.000000' in page.locator('#rlOutput .log-line.error').inner_text()
    page.locator('#rlFilter').select_option('')
    page.evaluate("$('rlOutput').scrollTop=$('rlOutput').scrollHeight;engineering.renderLogs(false)")
    page.locator('#rlSearch').fill('255.000000')
    page.locator('#rlOutput .log-line.error').wait_for(state='visible')
    assert page.locator('#rlOutput .log-line').count()==1

def test_search_replace_all_documents_is_local_and_undoable(page):
    page.keyboard.press('Control+Shift+f')
    page.wait_for_function("!$('documentSearch').classList.contains('hidden')")
    page.evaluate("""async()=>{
      fixture.query('value');
      fixture.assert($('searchCount').textContent.startsWith('9 coincidencias'),'Literal multi-document count');
      fixture.query('VALUE',{matchCase:true});fixture.assert(!engineering.searchHits.length,'Case-sensitive search');
      fixture.query('valu',{word:true});fixture.assert(!engineering.searchHits.length,'Whole word boundaries');
      fixture.query('value',{word:true});fixture.assert(engineering.searchHits.length===9,'Whole word search');
      fixture.query('<value>(\\\\d+)</value>',{regex:true});
      fixture.assert(engineering.searchHits.length===4,'Regex matches');
      $('searchReplacement').value='<value>$1$1</value>';
      await engineering.replaceSearch(false);
      fixture.assert(fixture.one.model.getValue().includes('<value>22</value>'),'Single regex replacement');
      fixture.assert(!fixture.other.model.getValue().includes('22'),'Single replacement modified other document');
      await engineering.replaceSearch(true);
      fixture.assert(fixture.two.model.getValue().includes('<value>33</value>'),'Replacement in original owning session');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/sftp/save-xml'),'Replacement wrote remotely');
      fixture.two.model.undo();
      fixture.assert(fixture.two.model.getValue().includes('<value>3</value>'),'Undo across documents');
      fixture.query('no matches');fixture.assert(!engineering.searchHits.length,'No-match search');
      fixture.query('value');$('searchReplacement').value='blocked';
      state.sessions[1].editing=false;const before=fixture.one.model.getValue();
      let blocked=false;try{await engineering.replaceSearch(true);}catch(error){blocked=true;}
      fixture.assert(blocked&&fixture.one.model.getValue()===before,'Read-only session caused partial replacement');
      state.sessions[1].editing=true;
      let invalid=false;try{fixture.query('[',{regex:true});}catch(error){invalid=true;}
      fixture.assert(invalid&&$('searchCount').textContent==='Regex no válida','Invalid regex failed silently');
      fixture.query('(?=value)',{regex:true});fixture.assert(engineering.searchHits.length>0,'Zero-width regex stalled');
    }""")
    page.keyboard.press('Escape')
    page.wait_for_function("$('documentSearch').classList.contains('hidden')")

def test_native_find_replace_and_goto_shortcuts(page):
    page.keyboard.press('Control+f')
    find=page.get_by_role('textbox',name='Find',exact=True)
    find.fill('<item>')
    page.wait_for_function("engineering.editor.getSelection().startLineNumber===4")
    page.keyboard.press('F3')
    page.wait_for_function("engineering.editor.getSelection().startLineNumber===6")
    page.keyboard.press('Shift+F3')
    page.wait_for_function("engineering.editor.getSelection().startLineNumber===4")
    page.keyboard.press('Control+h')
    page.get_by_role('textbox',name='Replace',exact=True).fill('<item test="ok">')
    page.get_by_role('button',name='Replace All (Ctrl+Alt+Enter)',exact=True).click()
    page.evaluate("""()=>{
      fixture.assert(fixture.one.model.getValue().includes('<item test="ok">'),'Native replacement failed');
      fixture.assert(engineering.dirty(fixture.one),'Native replacement did not mark dirty');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/sftp/save-xml'),'Native replacement wrote remotely');
    }""")
    page.keyboard.press('Escape');page.evaluate('engineering.editor.focus()')
    page.keyboard.press('Control+g')
    page.locator('.quick-input-widget textarea, .quick-input-widget input:not([type=checkbox])').first.wait_for(state='visible')
    page.keyboard.type('24');page.keyboard.press('Enter')
    page.wait_for_function("engineering.editor.getPosition().lineNumber===24")

def test_search_pagination_reaches_all_documents_without_large_dom(page):
    page.evaluate("""async()=>{
      fixture.change(fixture.one,'<root>\\n'+Array(250).fill('<value>1</value>').join('\\n')+'\\n</root>');
      fixture.query('<value>');
      fixture.assert(engineering.searchTotal===252,'Total search count truncated');
      fixture.assert($$('#searchResults button').length===200,'Search DOM is unbounded');
      await engineering.nextSearch(-1);
      fixture.assert(state.doc===fixture.two&&engineering.searchIndex===251,'Previous did not reach last document');
      await engineering.nextSearch(1);
      fixture.assert(state.doc===fixture.one&&engineering.searchIndex===0,'Search navigation did not wrap');
    }""")
    page.locator('#searchPageNext').click()
    page.evaluate("fixture.assert(engineering.searchOffset===200&&engineering.searchHits.length===52,'Search page did not advance')")

def test_dirty_undo_redo_session_identity_and_close_cancel(page):
    page.evaluate("""async()=>{
      fixture.change(fixture.one,fixture.xml.replace('value\\n','changed\\n'));
      fixture.assert(engineering.dirty(fixture.one),'Dirty state missing');
      fixture.one.model.undo();fixture.assert(!engineering.dirty(fixture.one),'Return to original stays dirty');
      fixture.one.model.redo();fixture.assert(engineering.dirty(fixture.one),'Redo lost modification');
      engineering.editor.setPosition({lineNumber:2,column:4});
      await engineering.foldLevel(3);
      engineering.showDocument(fixture.other);engineering.showDocument(fixture.one);
      fixture.assert(fixture.collapsed().some(region=>region.startLineNumber===6),'Tab switch lost folds');
      fixture.assert(engineering.editor.getPosition().lineNumber===2,'Tab switch lost cursor');
      await switchSession('two');fixture.assert(state.doc===fixture.two,'Wrong session document');
      await switchSession('one');fixture.assert(state.doc===fixture.one,'Active document not restored');
      fixture.assert(engineering.dirty(fixture.one),'Session switch discarded modified XML');
      fixture.change(fixture.one,fixture.one.model.getValue().replace('</Configuration>',
        Array.from({length:80},(_,i)=>'<leaf>'+i+'</leaf>').join('\\n')+'\\n</Configuration>'));
      engineering.editor.setScrollTop(400);const scroll=engineering.editor.getScrollTop();
      engineering.showDocument(fixture.other);engineering.showDocument(fixture.one);
      fixture.assert(engineering.editor.getScrollTop()===scroll,'Tab switch lost scroll');
      window.closingDocument=engineering.closeDocument(fixture.one);
    }""")
    page.wait_for_function("!$('modal').classList.contains('hidden')")
    page.locator('#modalContent select').select_option(label='Cancelar')
    page.locator('#modalOk').click()
    page.evaluate("""async()=>{
      await closingDocument;
      fixture.assert(engineering.documents.includes(fixture.one)&&engineering.dirty(fixture.one),'Cancel close lost buffer');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/xml/close'),'Cancelled close reached backend');
      fixture.change(fixture.two,fixture.two.model.getValue().replace('>3<','>4<'));
      window.guardInactive=engineering.guardDocuments('two',fixture.two);
    }""")
    page.locator('#modalContent select').select_option(label='Guardar')
    page.locator('#modalOk').click()
    page.wait_for_function('!!engineering.reviewState')
    page.evaluate("fixture.assert(state.active==='two'&&state.doc===fixture.two,'Pending save did not activate its owning session')")
    page.locator('#modalCancel').click()
    page.evaluate("async()=>{fixture.assert(!await guardInactive&&engineering.dirty(fixture.two),'Cancelled inactive-session review lost buffer');}")

def test_review_cancel_stale_context_and_save_without_changes(page):
    page.evaluate("""()=>{
      fixture.one.relatedServices=['MoxaApp'];
      fixture.change(fixture.one,fixture.xml.replace('value\\n','changed\\n'));
      window.savingDocument=engineering.saveDocument(fixture.one);
    }""")
    page.wait_for_function("!$('modal').classList.contains('hidden') && !!engineering.reviewState")
    assert page.locator('#modalCancel').evaluate('(node)=>node===document.activeElement')
    assert '1 líneas modificadas' in page.locator('.review-summary').inner_text()
    assert 'one' in page.locator('.review-metadata').inner_text()
    assert 'MoxaApp' in page.locator('.review-metadata').inner_text()
    page.evaluate("engineering.showDocument(fixture.other)")
    assert page.locator('#modalOk').is_disabled()
    page.locator('#modalCancel').click()
    page.evaluate("""async()=>{
      await savingDocument;engineering.showDocument(fixture.one);
      fixture.assert(engineering.dirty(fixture.one),'Cancel review lost changes');
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/sftp/save-xml'),'Stale review wrote remotely');
      fixture.one.model.undo();
      const before=fixture.calls.length;await engineering.saveDocument(fixture.one);
      fixture.assert(fixture.calls.length===before,'Unchanged save opened a review/write');
    }""")

def test_safe_save_summary_requires_explicit_confirmation(page):
    page.evaluate("()=>{fixture.change(fixture.one,fixture.xml.replace('value\\n','changed\\n')); window.savingDocument=engineering.saveDocument(fixture.one);}")
    page.wait_for_function("!!engineering.reviewState")
    page.locator('#modalOk').click()
    page.evaluate("""async()=>{
      await savingDocument;
      const write=fixture.calls.find(call=>call.path==='/api/sftp/save-xml');
      fixture.assert(write.body.session_id==='one'&&write.body.document_id==='a'&&write.body.confirmed,'Wrong save context');
      fixture.assert(write.body.review_token==='fixture-token','Review token missing');
      fixture.assert(!engineering.dirty(fixture.one),'Verified save left dirty marker');
      fixture.assert(!fixture.calls.some(call=>call.path.startsWith('/api/services/action')),'Save invoked industrial service');
    }""")

def test_review_buffer_change_stays_invalid_after_undo(page):
    page.evaluate("()=>{fixture.change(fixture.one,fixture.xml+'\\n');window.savingDocument=engineering.saveDocument(fixture.one);}")
    page.wait_for_function('!!engineering.reviewState')
    page.evaluate("""()=>{
      fixture.change(fixture.one,fixture.one.model.getValue()+'\\n');
      fixture.one.model.undo();
    }""")
    assert page.locator('#modalOk').is_disabled()
    page.locator('#modalCancel').click()
    page.evaluate("async()=>{await savingDocument;fixture.assert(!fixture.calls.some(call=>call.path==='/api/sftp/save-xml'),'Changed review wrote remotely');}")

def test_lazy_sftp_tree_response_cannot_change_another_workspace(page):
    page.locator('#fileList .file-row').nth(1).click()
    page.wait_for_function("fixture.calls.some(call=>call.path==='/api/sftp/list' && call.body.path.endsWith('/Configurations'))")
    page.evaluate("""async()=>{
      const previousFetch=window.fetch;
      window.fetch=async(url,options)=>{
        const body=options?.body?JSON.parse(options.body):null;
        if(new URL(url,location.href).pathname==='/api/sftp/list'&&body.path==='/late'){
          return new Promise(resolve=>{window.finishSftp=()=>resolve(new Response(JSON.stringify({path:'/late',
            items:[{name:'original-device',path:'/late/original-device',directory:false}]}),{headers:{'content-type':'application/json'}}));});
        }
        return previousFetch(url,options);
      };
      window.lateListing=loadFiles('/late',active());await switchSession('two');finishSftp();await lateListing;
      fixture.assert(workspaceUI.session().root==='/home/SmartBridge2','Late SFTP response changed selected equipment');
      fixture.assert(!$('fileList').textContent.includes('original-device'),'SFTP rows mixed between devices');
      await switchSession('one');
      fixture.assert(workspaceUI.session().root==='/late'&&$('fileList').textContent.includes('original-device'),'Original device lost its SFTP state');
    }""")

def test_drafts_require_consent_and_can_be_purged(page):
    page.evaluate("""async()=>{
      fixture.change(fixture.one,fixture.xml+'\\n');
      engineering.persistDraft(fixture.one);
      fixture.assert(!Object.keys(localStorage).some(key=>key.startsWith(engineering.draftPrefix)),'Default stores XML without consent');
      await fixture.document('one','duplicate-clean',fixture.xml);
      localStorage.setItem(engineering.draftKey(fixture.other),JSON.stringify({content:'<legacy-draft/>',base_hash:'older'}));
      window.policyDialog=engineering.draftPolicy();
    }""")
    page.locator('#modalContent select').select_option(label='Autorizar recuperación local')
    page.locator('#modalOk').click()
    page.wait_for_function("$('modalTitle').textContent==='Autorizar almacenamiento XML local'")
    page.locator('#modalOk').click()
    page.evaluate("""async()=>{
      await policyDialog;
      fixture.assert(JSON.parse(localStorage.getItem(engineering.draftKey(fixture.one))).content===fixture.one.model.getValue(),'Authorized draft missing');
      fixture.assert(JSON.parse(localStorage.getItem(engineering.draftKey(fixture.other))).content==='<legacy-draft/>','Authorization deleted an earlier draft');
      window.policyDialog=engineering.draftPolicy();
    }""")
    page.locator('#modalContent select').select_option(label='Desactivar y eliminar borradores')
    page.locator('#modalOk').click()
    page.evaluate("""async()=>{
      await policyDialog;
      fixture.assert(!Object.keys(localStorage).some(key=>key.startsWith(engineering.draftPrefix)),'Revocation left drafts');
      fixture.assert(engineering.dirty(fixture.one),'Revocation lost memory buffer');
    }""")

def test_resizable_panels_hide_without_closing_channels_and_keep_sessions(page):
    page.locator('#terminalToggle').click()
    page.wait_for_function('terminalUI.connected()')
    page.locator('#dockMenu summary').click()
    page.locator('#dockBottom').click()
    for selector,dx,dy in [('#explorerDivider',80,0),('#dockDivider',0,-70)]:
        box=page.locator(selector).bounding_box()
        before=page.locator(selector).get_attribute('aria-valuenow')
        x,y=box['x']+box['width']/2,box['y']+box['height']/2
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+dx,y+dy,steps=8);page.mouse.up()
        assert page.locator(selector).get_attribute('aria-valuenow')!=before
    page.evaluate('window.originalTerminal=terminalUI.entry')
    page.locator('#dockHide').click()
    page.evaluate("fixture.assert(!originalTerminal.ws.closed,'Hide closed PTY'); originalTerminal.terminal.write('background output\\r\\n')")
    page.locator('#terminalToggle').click()
    page.locator('#dockMaximize').click()
    assert page.locator('#engineeringWorkspace').evaluate("(node)=>node.classList.contains('dock-maximized')")
    page.locator('#dockMaximize').click()
    page.locator('#explorerToggle').click()
    assert not page.locator('#explorerPane').is_visible()
    page.locator('#explorerToggle').click()
    page.locator('#xmlExpand').click()
    assert not page.locator('#dockPanel').is_visible()
    page.locator('#xmlExpand').click()
    page.evaluate("""async()=>{
      const width=workspaceUI.session().width,height=workspaceUI.session().height;
      await switchSession('two');await workspaceUI.openDock('terminal');
      fixture.assert(terminalUI.entry!==originalTerminal,'Shared PTY between equipment');
      await switchSession('one');
      fixture.assert(terminalUI.entry===originalTerminal&&!originalTerminal.ws.closed,'Session switch closed PTY');
      fixture.assert(workspaceUI.session().width===width&&workspaceUI.session().height===height,'Session lost panel dimensions');
      await terminalUI.connect(active(),true);
      fixture.assert(terminalUI.entries.size===3,'Additional terminal not created on existing SSH');
      const extra=terminalUI.entry;await terminalUI.close(extra.id);
      fixture.assert(extra.ws.closed&&!originalTerminal.ws.closed,'Close extra affected original channel');
    }""")
    page.wait_for_function("fixture.terminalText(originalTerminal).includes('background output')")
    page.set_viewport_size({'width':600,'height':650})
    page.wait_for_function("document.documentElement.scrollWidth<=innerWidth")
    page.evaluate("""()=>{
      fixture.assert(!fixture.calls.some(call=>call.path==='/api/ssh/connect'),'Panel created SSH connection');
      fixture.assert(!fixture.calls.some(call=>call.path.endsWith('/stop')),'Panel hide stopped listener');
    }""")

def test_terminal_keyboard_binary_utf8_and_inspection(page):
    page.locator('#terminalToggle').click();page.wait_for_function('terminalUI.connected()')
    page.evaluate('terminalUI.terminal.focus()')
    page.keyboard.type('abc')
    for key in ['Backspace','ArrowLeft','Tab','Control+c','Enter']:page.keyboard.press(key)
    page.wait_for_function("fixture.inputs(terminalUI.entry.ws)==='abc\\x7f\\x1b[D\\t\\x03\\r'")
    page.keyboard.press('Control+Shift+f')
    page.evaluate("fixture.assert($('documentSearch').classList.contains('hidden'),'XML shortcut stole terminal focus')")
    page.evaluate("""()=>{
      const entry=terminalUI.entry;
      entry.ws.onmessage({data:new Uint8Array([99,97,102,195]).buffer});
      entry.ws.onmessage({data:new Uint8Array([169,13,10]).buffer});
      window.inputBefore=fixture.inputs(entry.ws);
      active().editing=false;terminalUI.editing();entry.terminal.focus();
    }""")
    page.keyboard.type('blocked')
    page.wait_for_function("fixture.terminalText(terminalUI.entry).includes('café')")
    page.evaluate("fixture.assert(fixture.inputs(terminalUI.entry.ws)===inputBefore,'Inspection allowed stdin')")
