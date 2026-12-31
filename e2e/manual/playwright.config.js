// SIGVER - Capturas del manual de usuario (docs/manual/img/).
//   cd e2e && ./correr.sh --config manual/playwright.config.js
// Recorre la app como el técnico y el supervisor y guarda una captura por pantalla.
const base = require('../playwright.config');

module.exports = {
    ...base,
    testDir: '.',
    timeout: 180_000,
    reporter: 'list',
    use: { ...base.use, deviceScaleFactor: 1.5 },
};
