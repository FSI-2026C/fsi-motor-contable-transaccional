// Solo consume resultados reales. No usa el respaldo del modo archivo.
const operacionesERP = (() => {
  const boton = document.getElementById("erp-ejecutar");
  const conexion = document.getElementById("erp-conexion");
  const mensaje = document.getElementById("erp-mensaje");
  const tabla = document.getElementById("erp-filas");
  const indicadores = {
    recibidos: "Recibidos", contabilizados: "Contabilizados", nuevos: "Asientos nuevos",
    rechazados: "Rechazados", recuperados: "Recuperados", conflictos: "Conflictos",
    fallos_tecnicos: "Fallos técnicos"
  };
  const modulos = { VENTAS: "Ventas", COMPRAS: "Compras", TESORERIA: "Tesorería", LOGISTICA: "Logística" };
  const nombres = {
    VENTA_CREDITO: "Venta de mercadería al crédito", COMPRA_MERCADERIA: "Compra de mercadería",
    COBRO_BANCARIO: "Cobro mediante entidad bancaria", COMPRA_SERVICIO: "Compra de servicios"
  };
  const estados = {
    REGISTRADA: ["Contabilizado", "ok"], RECHAZADA: ["Rechazado", "warn"],
    CONFLICTO: ["Conflicto", "err"], ERROR_TECNICO: ["Fallo técnico", "err"]
  };
  let ocupado = false;
  let solicitud = 0;
  let conectado = false;

  function crear(padre, etiqueta, texto, clase) {
    const elemento = document.createElement(etiqueta);
    elemento.textContent = texto;
    if (clase) elemento.className = clase;
    padre.append(elemento);
    return elemento;
  }

  for (const [clave, nombre] of Object.entries(indicadores)) {
    const item = crear(document.getElementById("erp-resumen"), "div", "", "summary-item");
    crear(item, "span", nombre, "summary-label");
    crear(item, "span", "—", "summary-val").id = "erp-" + clave;
  }

  function mostrar(datos, ejecucion) {
    tabla.replaceChildren();
    for (const clave of Object.keys(indicadores)) {
      document.getElementById("erp-" + clave).textContent = datos?.resumen[clave] ?? "—";
    }
    if (!datos) return;
    mensaje.classList.toggle("error", !datos.ok);
    mensaje.textContent = ejecucion ? "Última ejecución" : "Consulta de resultados guardados";
    if (!datos.ok) mensaje.textContent += " · Hay incidencias pendientes";
    if (!datos.resultados.length) {
      tabla.insertRow().insertCell().textContent = "Aún no hay operaciones procesadas.";
      tabla.rows[0].cells[0].colSpan = 7;
    }
    for (const evento of datos.resultados) {
      const fila = tabla.insertRow();
      const [texto, clase] = estados[evento.estado];
      fila.insertCell().textContent = modulos[evento.modulo] || evento.modulo;
      fila.insertCell().textContent = evento.evento_externo;
      fila.insertCell().textContent = nombres[evento.tipo_operacion] || evento.tipo_operacion;
      crear(fila.insertCell(), "span", texto, "status-tag " + clase);
      fila.insertCell().textContent = evento.recuperado ? "Recuperado" : clase === "err" ? "Sin guardar" : "Nuevo";
      const celda = fila.insertCell();
      if (evento.cuo && asientos.some(a => a.cuo === evento.cuo && a.evento_erp === evento.evento_externo)) {
        const ver = crear(celda, "button", evento.cuo, "btn btn-sm");
        ver.addEventListener("click", () => verVoucher(evento.cuo));
      } else {
        celda.textContent = evento.cuo || "—";
      }
      fila.insertCell().textContent = evento.descripcion || "—";
    }
  }

  function disponibilidad(activa) {
    conectado = activa;
    conexion.className = "status-tag " + (activa ? "ok" : "err");
    conexion.textContent = activa ? "Backend conectado" : "Backend no disponible";
    boton.disabled = ocupado || !conectado;
    if (!activa) {
      cambiarConexion(false);
      mostrar(null);
      mensaje.classList.add("error");
      mensaje.textContent = "Sin resultados verificables. Compruebe el servidor y vuelva a consultar.";
    }
  }

  async function consultar(ejecutar = false, sondeo = false) {
    if (ocupado || (ejecutar && (!conectado || boton.disabled))) return;
    // Una ejecución explícita tiene prioridad sobre el sondeo de conexión.
    const turno = ++solicitud;
    ocupado = !sondeo || !conectado;
    if (!sondeo) {
      boton.disabled = true;
      if (ejecutar) {
        mostrar(null);
        boton.textContent = "Procesando…";
        mensaje.textContent = "Procesando las ocho operaciones…";
      }
    }
    try {
      if (modoArchivo) throw new Error();
      const opciones = { cache: "no-store", signal: AbortSignal.timeout(ejecutar ? 60000 : 5000) };
      if (ejecutar) Object.assign(opciones, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}"
      });
      const res = await fetch(ejecutar ? "/api/erp/operaciones/procesar" : "/api/erp/operaciones/resultados", opciones);
      if (!res.ok) throw new Error();
      const datos = await res.json();
      if (turno !== solicitud) return;
      if (!Array.isArray(datos.resultados) || datos.resumen.recibidos !== datos.resultados.length ||
          (ejecutar && datos.resultados.length !== 8)) throw new Error();
      if (!sondeo || !conectado) {
        if (!await sincronizarEstadoDesdeServidor()) throw new Error();
        renderTodo();
        mostrar(datos, ejecutar);
      }
      disponibilidad(true);
    } catch {
      if (turno === solicitud) disponibilidad(false);
    } finally {
      if (turno === solicitud) {
        ocupado = false;
        boton.textContent = "Procesar operaciones ERP";
        boton.disabled = !conectado;
      }
    }
  }

  boton.addEventListener("click", () => consultar(true));
  window.setInterval(() => {
    if (!document.hidden && document.getElementById("view-5").classList.contains("active")) {
      consultar(false, true);
    }
  }, 5000);
  return { consultar };
})();
