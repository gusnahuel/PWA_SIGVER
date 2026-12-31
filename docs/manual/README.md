# Manual de usuario

- [Guía del técnico de campo](tecnico.md): la app del celular.
- [Guía del supervisor](supervisor.md): avisos, reclamos, verificaciones, actas e indicadores.
- `manual-sigver.pdf`: las dos guías en un PDF (anexo del trabajo final).

## Actualizar las capturas y el PDF

Las capturas de `img/` las saca un recorrido automático de la app en el navegador (`e2e/manual/capturas.spec.js`), con los datos de prueba de `e2e/sembrar.py` y `e2e/manual/datos.py`. Cuando cambia una pantalla, se regeneran todas con:

```bash
cd e2e && ./manual.sh
```

Necesita lo mismo que las pruebas en el navegador (ver `e2e/correr.sh`), más el paquete `markdown` para el PDF (`pip install markdown`). Las capturas del acta usan `pdftoppm` (paquete `poppler-utils`).

Para rehacer solo el PDF, después de editar el texto:

```bash
python docs/manual/generar_pdf.py
```
