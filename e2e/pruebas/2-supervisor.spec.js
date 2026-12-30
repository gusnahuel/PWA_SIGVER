// El supervisor en el admin (escritorio), después del recorrido del técnico:
// indicadores de inspección, historial del equipo, exportación a Excel y el acta PDF.
const { test, expect } = require('@playwright/test');
const { CLAVE, soloLocal, vigilarErrores } = require('./ayuda');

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
