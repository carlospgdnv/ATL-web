'use strict';
const gpmUI = {
  plants: null, rows: [], plantId: null, selected: new Set(), requestId: 0, busy: false,
  async open() {
    if (!await showLogin()) return;
    $('loginView').classList.add('hidden');
    $('gpmView').classList.remove('hidden');
    $('currentContext').textContent = 'GPM Portal';
    $('gpmSessions').classList.toggle('hidden', !state.sessions.length);
    try {
      const status = await req('/gpm/status', null, 'GET');
      $('gpmConfiguration').textContent = status.configured ? 'Backend configurado (no confirma acceso a Portal)' : 'Backend sin configurar';
      $('gpmContract').textContent = status.message;
      $('gpmLastSuccess').textContent = status.last_success ? 'Última consulta de plantas: ' + status.last_success : 'Sin consultas correctas de plantas';
      $('gpmRefresh').disabled = $('gpmAccess').disabled = !status.configured;
      if (status.configured && this.plants === null) await this.loadPlants(false);
    } catch (error) { this.error(error); }
  },
  error(error) {
    $('gpmError').textContent = error.message + (this.plants !== null ? ' Se conservan los datos anteriores; no representan una consulta nueva.' : '');
    $('gpmError').classList.remove('hidden');
  },
  async loadPlants(refresh = true) {
    $('gpmError').classList.add('hidden');
    $('gpmPlantState').textContent = 'Consultando plantas...';
    try {
      const result = await req(refresh ? '/gpm/plants/refresh' : '/gpm/plants', null, refresh ? 'POST' : 'GET');
      this.plants = result.items;
      $('gpmLastSuccess').textContent = 'Última consulta de plantas: ' + result.queried_at;
      $('gpmPlantState').textContent = (result.cached ? 'Datos en caché del backend. ' : 'Consulta correcta. ') + result.items.length + ' plantas.';
      if (this.plantId !== null && !this.plants.some(p => p.id === this.plantId)) {
        this.requestId++;
        this.plantId = null; this.rows = []; this.selected.clear(); this.renderRows();
        $('gpmPlantTitle').textContent = 'Selecciona una planta';
        $('gpmEditor').classList.add('hidden');
      }
      this.renderPlants();
      return true;
    } catch (error) {
      $('gpmPlantState').textContent = this.plants === null ? 'Consulta fallida; sin datos.' : 'Datos anteriores en caché; actualización fallida.';
      this.error(error);
      return false;
    }
  },
  renderPlants() {
    const query = val('gpmSearch').toLowerCase(), list = $('gpmPlants');
    list.replaceChildren();
    for (const plant of (this.plants || []).filter(p => (p.name + ' ' + p.id).toLowerCase().includes(query))) {
      const button = document.createElement('button');
      button.className = 'saved-device' + (plant.id === this.plantId ? ' gpm-selected' : '');
      button.textContent = plant.name + ' · ' + plant.id;
      button.onclick = () => this.loadDataloggers(plant.id);
      list.append(button);
    }
    if (!list.children.length) list.textContent = this.plants === null ? 'Actualiza para consultar plantas.' : 'Sin plantas que coincidan.';
  },
  async loadDataloggers(id = this.plantId, refresh = false) {
    if (id === null) return;
    const requestId = ++this.requestId;
    const samePlant = id === this.plantId;
    this.plantId = id;
    if (!samePlant) { this.rows = []; this.selected.clear(); }
    $('gpmEditor').classList.add('hidden');
    $('gpmError').classList.add('hidden');
    this.renderPlants(); this.renderRows();
    $('gpmPlantTitle').textContent = (this.plants || []).find(p => p.id === id)?.name || String(id);
    $('gpmDataState').textContent = 'Consultando dataloggers...';
    try {
      const result = await req('/gpm/plants/' + id + '/dataloggers' + (refresh ? '/refresh' : ''), null, refresh ? 'POST' : 'GET');
      if (requestId !== this.requestId) return;
      this.rows = result.items;
      this.selected = new Set([...this.selected].filter(selected => this.rows.some(row => row.id === selected)));
      $('gpmDataState').textContent = (result.cached ? 'Datos en caché. ' : 'Consulta correcta. ') + result.queried_at;
      this.renderRows();
    } catch (error) {
      if (requestId !== this.requestId) return;
      $('gpmDataState').textContent = this.rows.length ? 'Datos anteriores en caché; actualización fallida.' : 'Error de consulta; no se interpreta como una lista vacía.';
      this.error(error);
    }
  },
  renderRows() {
    const body = $('gpmRows');
    body.replaceChildren();
    for (const item of this.rows) {
      const row = document.createElement('tr'), check = item.check;
      const ping = {responds: 'Ping responde', no_response: 'Ping sin respuesta', error: 'Error de comprobación', no_address: 'Sin dirección registrada'};
      const tcp = {accessible: 'Puerto SSH accesible', not_accessible: 'Puerto SSH no accesible', error: 'Error de comprobación', no_address: 'Sin dirección registrada'};
      row.innerHTML = `<td><input type="checkbox" aria-label="Seleccionar ${escape(item.name)}" ${this.selected.has(item.id) ? 'checked' : ''}></td>
        <td>${escape(item.name)}${item.local_equipment_id ? '<small>Vinculado a Mis equipos</small>' : ''}</td><td>${escape(item.id)}</td>
        <td>No documentada</td><td>No documentada</td>
        <td>${item.connection ? escape(item.connection.host) + ':' + escape(item.connection.port) + '<small>Configuración local confirmada</small>' : 'Sin acceso configurado'}
        ${item.shared_address ? '<small class="gpm-warning">IP compartida: la prueba puede corresponder a otro datalogger.</small>' : ''}</td>
        <td>${item.checking ? 'Comprobando' : check ? escape(ping[check.ping] || 'Error de comprobación') : 'No comprobado'}</td>
        <td>${item.checking ? 'Comprobando' : check ? escape(tcp[check.tcp] || 'Error de comprobación') : 'No comprobado'}</td>
        <td>${escape(check?.checked_at || '—')}</td><td class="gpm-actions"></td>`;
      row.querySelector('input').onchange = e => {
        if (e.target.checked) this.selected.add(item.id); else this.selected.delete(item.id);
      };
      const actions = row.querySelector('.gpm-actions');
      for (const [label, action, disabled] of [
        ['Acceso', () => this.edit('configure', [item]), false],
        ['Comprobar', () => this.check([item.id]), false],
        ['Conectar', () => this.connect(item), !item.connection],
        ['Importar', () => this.edit('import', [item]), false],
        ['Vincular', () => this.edit('link', [item]), false],
      ]) {
        const button = document.createElement('button');
        button.textContent = label; button.className = 'row-btn'; button.disabled = disabled || this.busy;
        button.onclick = () => safe(action); actions.append(button);
      }
      body.append(row);
    }
    if (!this.rows.length) {
      const row = document.createElement('tr'), cell = document.createElement('td');
      cell.colSpan = 10; cell.className = 'empty';
      cell.textContent = this.plantId === null ? 'Selecciona una planta para consultar sus dataloggers.' : 'Sin dataloggers cargados.';
      row.append(cell); body.append(row);
    }
    $('gpmCheckSelected').disabled = $('gpmImportSelected').disabled = this.busy || !this.rows.length;
    $('gpmRefreshDataloggers').disabled = this.plantId === null || this.busy;
  },
  async check(ids) {
    if (!ids.length) { toast('Selecciona al menos un datalogger', true); return; }
    if (this.busy) return;
    const plantId = this.plantId, requestId = this.requestId;
    this.busy = true;
    for (const item of this.rows) if (ids.includes(item.id)) item.checking = true;
    this.renderRows();
    try {
      const result = await req('/gpm/check', {plant_id: plantId, datalogger_ids: ids});
      if (requestId !== this.requestId) return;
      for (const check of result.items) {
        const item = this.rows.find(row => row.id === check.id);
        if (item) item.check = check;
      }
    } catch (error) {
      if (requestId === this.requestId) this.error(error);
    } finally {
      this.busy = false;
      for (const item of this.rows) item.checking = false;
      this.renderRows();
    }
  },
  edit(mode, items) {
    if (!items.length) { toast('Selecciona al menos un datalogger', true); return; }
    const plantId = this.plantId, requestId = this.requestId, editor = $('gpmEditor');
    editor.replaceChildren(); editor.classList.remove('hidden');
    const title = document.createElement('h4');
    title.textContent = {configure: 'Configurar acceso local confirmado', import: 'Importar a Mis equipos', link: 'Vincular con un equipo existente'}[mode];
    editor.append(title);
    const fields = document.createElement('div'); fields.className = 'form-grid'; editor.append(fields);
    const input = (labelText, type = 'text') => {
      const label = document.createElement('label'), field = document.createElement('input');
      label.textContent = labelText; field.type = type; label.append(field); fields.append(label); return field;
    };
    const select = labelText => {
      const label = document.createElement('label'), field = document.createElement('select');
      label.textContent = labelText; label.append(field); fields.append(label); return field;
    };
    const option = (field, value, text) => {
      const node = document.createElement('option'); node.value = value; node.textContent = text; field.append(node);
    };
    let host, port, confirmation, localPlant, newPlant, localDevice;
    if (mode === 'configure') {
      host = input('IP efectiva (VPN confirmada o extremo local de un túnel existente)');
      port = input('Puerto SSH explícito', 'number'); port.min = '1'; port.max = '65535';
      host.value = items[0].connection?.host || ''; port.value = items[0].connection?.port || '';
      confirmation = input('Confirmo el destino, puerto y ruta de acceso; no se dedujeron del ID.', 'checkbox');
      const note = document.createElement('p'); note.className = 'small-note';
      note.textContent = 'Para un salto, crea primero el túnel desde Túneles de una sesión SSH existente y confirma aquí su IP/puerto local. Esto no establece una VPN. No se conectará a una IP local reportada automáticamente.';
      editor.append(note);
    } else if (mode === 'import') {
      localPlant = select('Planta local de los equipos nuevos');
      option(localPlant, '', 'Sin clasificar / crear una nueva');
      for (const plant of state.data.plants) option(localPlant, plant.id, plant.name);
      newPlant = input('Nueva planta local (opcional; no se vincula por nombre)');
    } else {
      localDevice = select('Equipo local: confirma que representa este datalogger');
      option(localDevice, '', 'Selecciona un equipo');
      for (const device of state.data.devices) option(localDevice, device.id, device.name + ' · ' + device.host + ':' + device.port);
    }
    const submit = document.createElement('button'); submit.className = 'primary-btn'; submit.textContent = 'Revisar cambios';
    const cancel = document.createElement('button'); cancel.className = 'secondary-btn'; cancel.textContent = 'Cancelar';
    cancel.onclick = () => editor.classList.add('hidden');
    submit.onclick = () => safe(async () => {
      if (requestId !== this.requestId) throw Error('La selección cambió. Abre otra revisión.');
      if (mode === 'configure' && !confirmation.checked) throw Error('Confirma explícitamente el destino y su ruta de acceso.');
      submit.disabled = true;
      try {
        const selections = items.map(item => ({datalogger_id: item.id}));
        if (mode === 'configure') selections[0].connection = {host: host.value.trim(), port: Number(port.value), confirmed: true};
        if (mode === 'link') selections[0].local_equipment_id = localDevice.value || null;
        const payload = {plant_id: plantId, mode, selections,
          local_plant_id: localPlant?.value || null, new_plant_name: newPlant?.value.trim() || null};
        const preview = await req('/gpm/preview', payload);
        const address = value => value ? value.host + ':' + value.port : 'Sin dirección';
        const details = preview.rows.map(row => `${row.action}: ${row.name} [${row.id}]\nAntes: ${address(row.previous_connection)}\nPropuesto: ${address(row.connection)}${row.reason ? '\n' + row.reason : ''}`).join('\n\n')
          + (preview.local_plant ? '\n\nPlanta local para nuevos: ' + (newPlant?.value.trim() || localPlant?.selectedOptions[0]?.textContent || preview.local_plant) : '')
          + '\n\n' + preview.notice;
        if (!preview.can_commit) {
          await confirmBox('Conflictos: no se aplicarán cambios', details, 'Entendido');
          return;
        }
        if (!await confirmBox('Confirmar revisión local', details, 'Aplicar cambios')) return;
        await req('/gpm/commit', {review_token: preview.review_token, confirmed: true});
        await refreshData();
        if (requestId === this.requestId) {
          editor.classList.add('hidden');
          await this.loadDataloggers(plantId);
        }
        toast('Catálogo local actualizado. Portal no fue modificado.');
      } finally { submit.disabled = false; }
    });
    const buttons = document.createElement('div'); buttons.className = 'card-actions'; buttons.append(cancel, submit); editor.append(buttons);
    editor.scrollIntoView({block: 'nearest'});
  },
  async connect(item) {
    if (!item.connection) throw Error('Configura primero un acceso confirmado.');
    if (!await showLogin()) return;
    const local = state.data.devices.find(d => d.id === item.local_equipment_id);
    $('host').value = item.connection.host; $('port').value = item.connection.port;
    $('username').value = local?.username || 'root'; $('password').value = '';
    $('deviceName').value = item.name; $('remotePath').value = local?.remote_path || '/home/MoxaApp';
    $('saveDevice').checked = false; $('password').focus();
    toast('Introduce las credenciales. Se verificará la huella SSH mediante el flujo habitual.');
  },
};
on('gpmOpen', () => safe(() => gpmUI.open()));
on('railGpm', () => safe(() => gpmUI.open()));
on('gpmBack', () => safe(() => showLogin()));
on('gpmSessions', () => $('returnSessions').click());
on('gpmRefresh', () => safe(() => gpmUI.loadPlants()));
on('gpmRefreshDataloggers', () => safe(() => gpmUI.loadDataloggers(gpmUI.plantId, true)));
on('gpmAccess', () => safe(async () => {
  $('gpmAccess').disabled = true;
  $('gpmError').classList.add('hidden');
  $('toast').classList.add('hidden');
  $('gpmPlantState').textContent = 'Probando acceso a Portal...';
  try {
    await req('/gpm/access', {});
    if (await gpmUI.loadPlants(false)) toast('Acceso a Portal verificado mediante consulta de plantas.');
  } catch (error) {
    $('gpmPlantState').textContent = gpmUI.plants === null ? 'Consulta fallida; sin datos.' : 'Datos anteriores en caché; prueba de acceso fallida.';
    gpmUI.error(error);
  }
  finally { $('gpmAccess').disabled = false; }
}));
on('gpmCheckSelected', () => safe(() => gpmUI.check([...gpmUI.selected])));
on('gpmImportSelected', () => gpmUI.edit('import', gpmUI.rows.filter(row => gpmUI.selected.has(row.id))));
$('gpmSearch').addEventListener('input', () => gpmUI.renderPlants());
