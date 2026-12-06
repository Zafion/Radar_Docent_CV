# Recuperación de Funkcionario: avance técnico

El ensayo del ciclo histórico validó una importación acotada de cuatro
publicaciones oficiales. El procedimiento conserva el histórico, distingue
los puestos publicados de los puestos disponibles y evita volver a emitir
avisos históricos.

Esta rama conserva componentes reutilizables y pruebas sintéticas:

- El clasificador reconoce los nombres de listados de adjudicación continua.
  El parser de Secundaria separa registros aunque se pierda un espacio en
  la extracción de texto.
- El procesamiento histórico exige una identidad documental explícita y
  distingue la primera importación de una revisión que requiere un plan.
  El cotejo por ordinal pone en cuarentena las altas dudosas si hay
  conflictos. Los parsers no aplican borrados o fusiones globales en un
  ciclo selectivo histórico.
- La recepción valida el manifiesto y los archivos antes de hacer visible
  un lote. No sustituye lotes ya publicados ni necesita una conexión a la
  base de datos. El descargador puede generar lotes separados.
- La disponibilidad no se deduce de una lista histórica ni de la ausencia
  de una adjudicación vinculada.

Los cambios no despliegan la web ni autorizan la ingesta en producción.
Los datos, respaldos, recibos e instrucciones de infraestructura no forman
parte de esta rama. Las pruebas utilizan datos sintéticos.
