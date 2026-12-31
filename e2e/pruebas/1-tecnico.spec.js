// El técnico en el campo, con un celular simulado: verifica el regulador y el ETC,
// se equivoca (la app lo frena y le dice dónde), y guarda una verificación sin señal.
// Un solo recorrido en orden: cada paso parte de lo que dejó el anterior.
const { test, expect } = require('@playwright/test');
const {
    FOTO, soloLocal, vigilarErrores, ingresar, abrirVerificacion, segmento, erroresVisibles,
    esperarAviso, filtroTieneEquipos, pendientesEnElCelular,
} = require('./ayuda');

test.describe.configure({ mode: 'serial' });

let contexto, pagina, errores;

test.beforeAll(async ({ browser }) => {
    contexto = await browser.newContext(test.info().project.use);
    await soloLocal(contexto);
    pagina = await contexto.newPage();
    errores = vigilarErrores(pagina);
    await ingresar(pagina, 'tec_e2e');
});

test.afterAll(async () => {
    await contexto.close();
});

test('sin verificaciones, los dos equipos tienen la inspección vencida', async () => {
    expect(await filtroTieneEquipos(pagina, 'sin_verificar')).toBe(true);
});

test('regulador: lista de chequeo, lecturas y ajustes, con los errores que la app frena', async () => {
    const p = pagina;
    await abrirVerificacion(p, 'SIT-E2E');
    await expect(p.locator('#sheet-regulador')).toBeVisible();

    // Paso 1: maniobra (tarjeta plegada)
    await p.click('#reg-maniobra summary');
    await p.fill('#reg-orden-trabajo', 'OT-2026-0153');
    await p.fill('#reg-consignacion', 'C-55');
    await p.fill('#reg-autorizado', 'Operador Gómez');
    await segmento(p, 'reg-ats', 'true');

    // Paso 2: lista de chequeo. Un ítem no conforme, el resto del grupo conforme de un toque
    await p.click('#sheet-regulador [data-ir-paso="1"]');
    const tanque = '#reg-inspeccion .insp-grupo:nth-of-type(1)';
    await p.click(`${tanque} .insp-item:nth-of-type(3) .insp-opcion[data-valor="NO_CONFORME"]`);
    await p.click(`${tanque} .insp-todo`);
    await expect(p.locator(`${tanque} .insp-item:nth-of-type(3) .insp-obs`)).toBeVisible();

    // Paso 3: lecturas por unidad del banco
    await p.click('#sheet-regulador [data-ir-paso="2"]');
    await expect(p.locator('.lectura-unidad')).toHaveCount(3);
    await p.click('[data-accion="equipos-sin-cambios"]');
    const unidad = p.locator('.lectura-unidad').first();
    await unidad.locator('[data-campo="contador_operaciones"]').fill('15230');
    await unidad.locator('[data-campo="posicion_tap"]').selectOption('3');
    await unidad.locator('[data-campo="tap_minimo"]').selectOption('-2');
    await unidad.locator('[data-campo="tap_maximo"]').selectOption('8');
    await p.fill('#reg-tension-ref', '122.5');
    await p.fill('#reg-ancho-banda', '2');
    // Más ajustes: límites invertidos (error), y se deja la tarjeta plegada
    await p.click('#reg-mas-ajustes summary');
    await expect(p.locator('#reg-limites')).toBeHidden();
    await segmento(p, 'reg-limitador', 'HABILITADO');
    await expect(p.locator('#reg-limites')).toBeVisible();
    await p.fill('#reg-lim-inf', '126');
    await p.fill('#reg-lim-sup', '114');
    await p.fill('#reg-comp-r', '3.5');
    await p.selectOption('#reg-flujo-inverso', 'COGENERACION');
    await p.click('#reg-mas-ajustes summary');

    // Paso 4: termografía con poca carga (aviso)
    await p.click('#sheet-regulador [data-ir-paso="3"]');
    await p.fill('#reg-term-carga', '35');
    await expect(p.locator('#reg-term-carga-aviso')).toBeVisible();

    // Guardar: primero frena el ítem no conforme sin observación…
    await p.click('#sheet-regulador [data-ir-paso="4"]');
    await p.click('#btn-guardar-reg');
    await expect(p.locator('#form-regulador .paso.activo')).toHaveAttribute('data-paso', '1');
    await expect(erroresVisibles(p)).toContainText(['Contá qué se encontró']);
    await p.fill(`${tanque} .insp-item:nth-of-type(3) .insp-obs input`, 'Mancha de aceite en la junta inferior');

    // …después los límites: vuelve al paso 3 y abre la tarjeta plegada
    await p.click('#sheet-regulador [data-ir-paso="4"]');
    await p.click('#btn-guardar-reg');
    await expect(p.locator('#form-regulador .paso.activo')).toHaveAttribute('data-paso', '2');
    await expect(p.locator('#reg-mas-ajustes')).toHaveAttribute('open', '');
    await expect(erroresVisibles(p)).toContainText(['El límite inferior tiene que ser menor que el superior.']);
    await p.fill('#reg-lim-inf', '114');
    await p.fill('#reg-lim-sup', '126');

    await p.click('#sheet-regulador [data-ir-paso="4"]');
    await p.click('#btn-guardar-reg');
    await esperarAviso(p, 'Verificación del regulador guardada.');
});

test('ETC: las fallas que se deducen de lo medido se marcan solas', async () => {
    const p = pagina;
    await abrirVerificacion(p, 'ETC-E2E');
    await expect(p.locator('#sheet-verificacion')).toHaveClass(/active/);
    // Primera visita: no hay «visita anterior» que mostrar
    await expect(p.locator('#verif-bateria-anterior')).toBeHidden();

    // En el campo está abierto y el SCADA lo ve cerrado: discordancia (F18)
    await segmento(p, 'verif-pos-campo', 'ABIERTO');
    await segmento(p, 'verif-pos-scada', 'CERRADO');
    await expect(p.locator('#verif-discordancia')).toBeVisible();
    // Test de batería fallido (F22)
    await segmento(p, 'verif-test-bateria', 'FALLA');
    await expect(p.locator('#verif-tiene-inconveniente')).toHaveValue('si');
    const marcadas = p.locator('.checkbox-falla:checked');
    await expect(marcadas).toHaveCount(2);

    await p.fill('#verif-bateria', '23.4');
    await p.fill('#verif-bateria-fecha', '2020-05');
    await p.dispatchEvent('#verif-bateria-fecha', 'change');
    await expect(p.locator('#verif-bateria-edad')).toContainText('Conviene programar el cambio');

    // Señal imposible con la tarjeta plegada: al guardar se abre y marca el error
    await p.click('#verif-mas-control summary');
    await p.fill('#verif-senal', '20');
    await p.setInputFiles('#verif-foto-placa', FOTO);
    await p.click('#verif-mas-control summary');
    await p.click('#btn-guardar-verif');
    await expect(p.locator('#verif-mas-control')).toHaveAttribute('open', '');
    await expect(erroresVisibles(p)).toContainText(['La señal tiene que estar entre -140 y 0 dBm.']);
    await p.fill('#verif-senal', '-88');

    // Termografía: ΔT de 25 °C es nivel 3
    await p.click('#verif-termografia summary');
    await p.fill('#verif-term-punto', 'Borne fase S');
    await p.fill('#verif-term-delta', '25');
    await expect(p.locator('#verif-term-nivel')).toContainText('Nivel 3');

    await p.click('#btn-guardar-verif');
    await esperarAviso(p, 'Verificación ETC guardada.');
});

test('lo medido hoy es la «visita anterior» de la próxima, y ya no hay inspecciones vencidas', async () => {
    const p = pagina;
    await abrirVerificacion(p, 'ETC-E2E');
    await expect(p.locator('#verif-bateria-anterior')).toHaveText('Visita anterior: 23,4 V');
    await expect(p.locator('#verif-senal-anterior')).toHaveText('Visita anterior: -88 dBm');
    await p.click('#btn-cerrar-sheet');
    // El panel cerrado baja fuera de la pantalla (no se oculta)
    await expect(p.locator('#sheet-verificacion')).not.toHaveClass(/active/);
    expect(await filtroTieneEquipos(pagina, 'sin_verificar')).toBe(false);
});

test('sin señal: la verificación queda en el celular y se envía sola al volver', async () => {
    const p = pagina;
    await contexto.setOffline(true);
    await abrirVerificacion(p, 'ETC-E2E');
    await segmento(p, 'verif-pos-campo', 'CERRADO');
    await segmento(p, 'verif-pos-scada', 'CERRADO');
    await p.fill('#verif-bateria', '22.9');
    await p.click('#verif-mas-control summary');
    await p.fill('#verif-senal', '-93');
    await p.setInputFiles('#verif-foto-gabinete', FOTO);
    await p.click('#btn-guardar-verif');
    await esperarAviso(p, 'Guardada en el celular.');
    expect(await pendientesEnElCelular(p)).toBe(1);

    await contexto.setOffline(false);
    await p.evaluate(() => window.dispatchEvent(new Event('online')));
    await expect.poll(() => pendientesEnElCelular(p), { timeout: 20_000 }).toBe(0);
});

test('con todo verificado, en «Por visitar» queda solo el reclamo', async () => {
    await pagina.click('#nav-inferior [data-accion="abrir-por-visitar"]');
    const tarjetas = pagina.locator('#lista-por-visitar .visita-card');
    await expect(tarjetas).toHaveCount(1);
    await expect(tarjetas.first()).toContainText('Reclamo REC-E2E');
    await expect(tarjetas.first()).not.toContainText('Inspección');
});

test('ningún error de JavaScript en todo el recorrido', async () => {
    expect(errores).toEqual([]);
});
