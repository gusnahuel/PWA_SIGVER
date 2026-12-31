// El supervisor después del recorrido del técnico: sus avisos (en la app y en el
// admin), indicadores de inspección, historial del equipo, Excel y el acta PDF.
const { test, expect, devices } = require('@playwright/test');
const { CLAVE, soloLocal, vigilarErrores, ingresar } = require('./ayuda');

test.use({ viewport: { width: 1366, height: 900 }, isMobile: false, hasTouch: false, deviceScaleFactor: 1 });

let errores;

test.beforeEach(async ({ page, context }) => {
    await soloLocal(context);
    errores = vigilarErrores(page);
    await page.goto('/admin/');   // redirige al ingreso y vuelve acá
    await page.fill('#id_username', 'sup_e2e');
    await page.fill('#id_password', CLAVE);
    await page.click('[type="submit"]');
    await expect(page).toHaveURL(/\/admin\/$/);
});

test.afterEach(() => {
    expect(errores).toEqual([]);
});

test('avisos en la app del celular: el reclamo vencido', async ({ browser }) => {
    const contexto = await browser.newContext({ ...devices['Pixel 7'] });
    await soloLocal(contexto);
    const pagina = await contexto.newPage();
    const erroresApp = vigilarErrores(pagina);
    await ingresar(pagina, 'sup_e2e');
    await pagina.click('#nav-inferior [data-accion="abrir-reclamos"]');
    const caja = pagina.locator('#avisos-supervisor');
    const vencido = caja.locator('.aviso-item', { hasText: 'Reclamo vencido: REC-E2E-VENCIDO' });
    await expect(vencido).toBeVisible();
    await expect(vencido).toHaveClass(/urgente/);
    await pagina.waitForTimeout(400);   // que termine de abrirse el panel
    await pagina.screenshot({ path: test.info().outputPath('avisos-app.png') });
    // Marcado como leído en el celular: ya no aparece (y en el admin tampoco)
    await vencido.locator('[data-accion="leer-aviso"]').click();
    await expect(caja.locator('.aviso-item', { hasText: 'REC-E2E-VENCIDO' })).toHaveCount(0);
    expect(erroresApp).toEqual([]);
    await contexto.close();
});

test('avisos en el inicio del admin', async ({ page }) => {
    const avisos = page.locator('.sg-avisos');
    await expect(page.locator('body')).not.toContainText('REC-E2E-VENCIDO');   // ya leído en el celular
    // Uno nuevo: vence otro reclamo (el plazo de REC-E2E pasa a ayer) y se revisa como lo haría el cron
    const { execFileSync } = require('child_process');
    execFileSync('python', ['manage.py', 'shell', '-c',
        "from datetime import timedelta; from django.utils import timezone; from apps.operaciones.models import Reclamo; "
        + "from apps.operaciones.management.commands.revisar_avisos import Command; "
        + "Reclamo.objects.filter(id_reclamo='REC-E2E').update(fecha_limite=timezone.now() - timedelta(days=1)); "
        + "Command().handle()"], { cwd: require('path').join(__dirname, '..', '..', 'backend'), env: process.env });
    await page.reload();
    await expect(avisos).toContainText('Reclamo vencido: ETC ETC-E2E');
    await page.screenshot({ path: test.info().outputPath('avisos-admin.png') });
    await avisos.getByRole('link', { name: /ETC ETC-E2E/ }).click();
    await expect(page).toHaveURL(/\/admin\/operaciones\/reclamo\/[0-9a-f-]+\/change\/$/);
    await page.goto('/admin/');
    await expect(page.locator('body')).not.toContainText('Reclamo vencido: ETC ETC-E2E');   // abrirlo lo marca como leído
});

test('indicadores de inspección con lo que verificó el técnico', async ({ page }) => {
    await page.getByRole('link', { name: 'Indicadores de inspección' }).first().click();
    await expect(page.getByRole('heading', { name: 'Indicadores de inspección' })).toBeVisible();
    const kpis = page.locator('.sg-kpi');
    await expect(kpis.filter({ hasText: 'Reguladores al día' })).toContainText('100 %');
    await expect(kpis.filter({ hasText: 'ETC al día' })).toContainText('100 %');
    // 1 del regulador + 2 del ETC (una de ellas guardada sin señal)
    await expect(kpis.filter({ hasText: 'Verificaciones' })).toContainText('3');
    await expect(page.locator('section', { hasText: 'Ítems no conformes más frecuentes' })).toContainText('1');
    await expect(page.locator('section', { hasText: 'Fallas más repetidas' }).locator('tbody tr')).toHaveCount(2);
    await page.screenshot({ path: test.info().outputPath('indicadores.png'), fullPage: true });

    const descarga = page.waitForEvent('download');
    await page.getByRole('link', { name: 'Exportar a Excel' }).click();
    expect((await descarga).suggestedFilename()).toMatch(/^indicadores_inspeccion_\d{4}-\d{2}-\d{2}\.xlsx$/);
});

test('historial del ETC: la evolución de la batería y la señal', async ({ page }) => {
    await page.goto('/admin/inventario/equipoetc/');
    await page.getByRole('link', { name: 'Ver historial' }).first().click();
    await expect(page.getByRole('heading', { name: 'Historial · ETC ETC-E2E' })).toBeVisible();
    await expect(page.locator('.sg-tabla tbody tr')).toHaveCount(2);
    await expect(page.locator('.sg-tabla tbody tr').last()).toContainText('Con inconveniente');
    // Dos visitas con batería y señal: un gráfico de cada una (el contador no se midió)
    await expect(page.locator('svg.sg-grafico')).toHaveCount(2);
    await expect(page.locator('svg.sg-grafico').first()).toContainText('22,9 V');
    await expect(page.locator('.sg-tabla tbody tr').first()).toContainText('22,9 V (-0,5)');
    await page.screenshot({ path: test.info().outputPath('historial-etc.png'), fullPage: true });
});

test('exportar las verificaciones del ETC a Excel', async ({ page }) => {
    await page.goto('/admin/operaciones/verificacionetc/');
    await page.check('#action-toggle');
    await page.selectOption('select[name="action"]', 'exportar_excel');
    const descarga = page.waitForEvent('download');
    await page.click('button[name="index"], .actions button[type="submit"]');
    expect((await descarga).suggestedFilename()).toMatch(/^verificaciones_etc_.*\.xlsx$/);
});

test('el acta PDF de la verificación del ETC', async ({ page }) => {
    await page.goto('/admin/operaciones/verificacionetc/');
    const enlace = page.locator('a[href^="/reportes/etc/"]').first();
    const respuesta = await page.request.get(await enlace.getAttribute('href'));
    expect(respuesta.status()).toBe(200);
    expect(respuesta.headers()['content-type']).toContain('application/pdf');
});

test('firma electrónica: el supervisor da la conformidad y el acta sale firmada', async ({ page }) => {
    await page.goto('/admin/operaciones/verificacionetc/');
    // La verificación quedó firmada por el técnico al enviarla, con la huella intacta
    await page.locator('#result_list tbody tr').first().locator('th a').click();
    const bloque = page.locator('.form-group.field-firma_electronica');
    await expect(bloque).toContainText('Los datos no cambiaron desde la firma');
    await expect(bloque).toContainText('Firmada por: Técnico E2E');
    await expect(bloque).toContainText('Conformidad del supervisor: Pendiente');

    await page.goBack();
    await page.locator('#result_list tbody tr').first().locator('input.action-select').check();
    await page.selectOption('select[name="action"]', 'dar_conformidad');
    await page.click('.actions button[type="submit"]');
    await expect(page.locator('body')).toContainText('Conformidad registrada en 1 verificación(es).');

    await page.locator('#result_list tbody tr').first().locator('th a').click();
    await expect(bloque).toContainText('Conformidad del supervisor: sup_e2e');
    await page.screenshot({ path: test.info().outputPath('firma-admin.png'), fullPage: true });

    const href = await page.locator('a[href^="/reportes/etc/"]').first().getAttribute('href');
    const respuesta = await page.request.get(href);
    expect(respuesta.status()).toBe(200);
    require('fs').writeFileSync(test.info().outputPath('acta-firmada.pdf'), await respuesta.body());
});
