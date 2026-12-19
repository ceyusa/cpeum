/* Comportamiento de la vista de lectura de la CPEUM. Se ejecuta en el
   navegador: scripts/rst2html5.py lo incrusta en cada página que genera.

   Todo aquí es una mejora opcional. Sin JavaScript se conservan el índice, los
   enlaces y el aislamiento del artículo elegido (que depende de :target). */

(() => {
	const indice = document.querySelector("nav.contents");
	const toggle = document.getElementById("menu-toggle");
	if (!indice || !toggle) {
		return;
	}

	const TITULO = document.title;
	const secciones = [
		...document.querySelectorAll(
			'section.articulo, section[id^="articulos-transitorios"]',
		),
	];

	function crear(etiqueta, clase, texto) {
		const elemento = document.createElement(etiqueta);
		if (clase) {
			elemento.className = clase;
		}
		if (texto) {
			elemento.textContent = texto;
		}
		return elemento;
	}

	function contar(cantidad, singular, plural) {
		return `${cantidad} ${cantidad === 1 ? singular : plural}`;
	}

	function boton(clase, texto, accion) {
		const elemento = crear("button", clase, texto);
		elemento.type = "button";
		elemento.addEventListener("click", accion);
		return elemento;
	}

	function nombre(seccion) {
		const titulo = seccion.querySelector("h2, h3, h4, h5, h6");
		return titulo ? titulo.textContent.trim() : "";
	}

	function elegida() {
		const id = decodeURIComponent(location.hash.slice(1));
		const destino = id ? document.getElementById(id) : null;
		return destino?.matches("section") ? destino : null;
	}

	// --- Menú en pantallas angostas ---------------------------------------

	function abrirMenu(abierto) {
		document.body.classList.toggle("menu-open", abierto);
		toggle.setAttribute("aria-expanded", abierto);
		toggle.setAttribute("aria-label", abierto ? "Cerrar menú" : "Abrir menú");
	}

	toggle.addEventListener("click", () => {
		abrirMenu(!document.body.classList.contains("menu-open"));
		mostrarEnIndice();
	});
	indice.addEventListener("click", (evento) => {
		if (evento.target.closest("a")) {
			abrirMenu(false);
		}
	});
	matchMedia("(min-width: 56.01em)").addEventListener("change", () => {
		abrirMenu(false);
	});

	// --- Posición actual en el índice -------------------------------------

	function mostrarEnIndice() {
		const actual = indice.querySelector("[aria-current]");
		if (!actual) {
			return;
		}
		const grupo = actual.closest("details");
		if (grupo) {
			grupo.open = true;
		}
		// Sólo se desplaza el índice, nunca la página.
		const caja = actual.getBoundingClientRect();
		const marco = indice.getBoundingClientRect();
		if (caja.top < marco.top || caja.bottom > marco.bottom) {
			indice.scrollTop += caja.top - marco.top - marco.height / 3;
		}
	}

	function actualizar() {
		const seccion = elegida();
		const destino = seccion ? `#${seccion.id}` : "#";
		for (const enlace of indice.querySelectorAll("a")) {
			if (enlace.getAttribute("href") === destino) {
				enlace.setAttribute("aria-current", "true");
			} else {
				enlace.removeAttribute("aria-current");
			}
		}
		const titulo = seccion && nombre(seccion);
		document.title = titulo ? `${titulo} — CPEUM` : TITULO;
		mostrarEnIndice();
	}

	window.addEventListener("hashchange", () => {
		resaltar(null, []);
		actualizar();
	});

	// --- Tamaño del texto --------------------------------------------------

	const ESCALAS = [0.9, 1, 1.12, 1.25, 1.4];
	const CLAVE = "cpeum-escala";

	function leerEscala() {
		try {
			const guardada = ESCALAS.indexOf(Number(localStorage.getItem(CLAVE)));
			return guardada === -1 ? 1 : guardada;
		} catch {
			return 1;
		}
	}

	let escala = leerEscala();
	const menor = boton("", "A−", () => cambiarEscala(escala - 1));
	const mayor = boton("", "A+", () => cambiarEscala(escala + 1));
	menor.setAttribute("aria-label", "Reducir el texto");
	mayor.setAttribute("aria-label", "Agrandar el texto");

	function aplicarEscala() {
		document.documentElement.style.setProperty("--escala", ESCALAS[escala]);
		menor.disabled = escala === 0;
		mayor.disabled = escala === ESCALAS.length - 1;
	}

	function cambiarEscala(nueva) {
		escala = nueva;
		aplicarEscala();
		try {
			localStorage.setItem(CLAVE, ESCALAS[escala]);
		} catch {
			// Sin almacenamiento, el tamaño dura lo que dure la visita.
		}
	}

	const ajuste = crear("div", "toc-escala");
	ajuste.append(crear("span", "", "Tamaño del texto"), menor, mayor);
	indice.prepend(ajuste);
	aplicarEscala();

	// --- Copiar la cita de un artículo ------------------------------------

	function cita(seccion) {
		const fecha = seccion.querySelector(".git-commit time");
		const reforma = fecha
			? ` Última reforma del artículo publicada en el DOF el ${fecha.textContent}.`
			: "";
		const url = `${location.origin}${location.pathname}#${seccion.id}`;
		return `${nombre(seccion)}, ${TITULO}.${reforma} ${url}`;
	}

	if (navigator.clipboard) {
		for (const meta of document.querySelectorAll(".articulo-meta")) {
			const copiar = boton("copiar-cita", "Copiar cita", async () => {
				try {
					await navigator.clipboard.writeText(cita(meta.closest("section")));
					copiar.textContent = "Cita copiada";
				} catch {
					copiar.textContent = "No se pudo copiar";
				}
				setTimeout(() => {
					copiar.textContent = "Copiar cita";
				}, 2000);
			});
			meta.append(copiar);
		}
	}

	// --- Búsqueda ----------------------------------------------------------

	const MAX_RESULTADOS = 50;
	const VOCALES = { á: "a", é: "e", í: "i", ó: "o", ú: "u", ü: "u" };

	/* Ignora mayúsculas, acentos y saltos de línea. Conserva la longitud del
	   texto para que cada posición corresponda con la del original. */
	function normalizar(texto) {
		return texto
			.toLowerCase()
			.replace(/[áéíóúü]/g, (letra) => VOCALES[letra])
			.replace(/\s/g, " ");
	}

	function cuerpo(seccion) {
		return seccion.querySelector(".articulo-texto") || seccion;
	}

	let corpus = null;
	function obtenerCorpus() {
		corpus ??= secciones.map((seccion) => {
			const original = cuerpo(seccion).textContent;
			return {
				seccion,
				original,
				texto: normalizar(original),
				articulo: seccion.matches(".articulo"),
			};
		});
		return corpus;
	}

	function posiciones(texto, termino) {
		const halladas = [];
		let desde = texto.indexOf(termino);
		while (desde !== -1) {
			halladas.push([desde, desde + termino.length]);
			desde = texto.indexOf(termino, desde + termino.length);
		}
		return halladas;
	}

	/* Primero los textos con la frase exacta; después, los que contienen todas
	   las palabras. Los artículos preceden a los transitorios. */
	function buscar(consulta) {
		const frase = normalizar(consulta).trim().replace(/ +/g, " ");
		if (frase.length < 3) {
			return [];
		}
		const palabras = frase.split(" ").filter((p) => p.length > 2);
		const resultados = [];
		for (const entrada of obtenerCorpus()) {
			let hallazgos = posiciones(entrada.texto, frase);
			const exacta = hallazgos.length > 0;
			if (!exacta && palabras.length > 1) {
				const grupos = palabras.map((p) => posiciones(entrada.texto, p));
				if (grupos.every((grupo) => grupo.length > 0)) {
					hallazgos = grupos.flat().sort((a, b) => a[0] - b[0]);
				}
			}
			if (hallazgos.length > 0) {
				resultados.push({ ...entrada, exacta, hallazgos });
			}
		}
		return resultados.sort(
			(a, b) =>
				b.exacta - a.exacta ||
				b.articulo - a.articulo ||
				b.hallazgos.length - a.hallazgos.length,
		);
	}

	function articuloPorNumero(consulta) {
		const numero = consulta
			.trim()
			.match(/^(?:art[íi]?(?:culo)?\.?\s*)?(\d+)\s*[oº]?\.?\s*$/i);
		return (
			numero &&
			document.querySelector(
				`section.articulo[id="${numero[1].padStart(3, "0")}"]`,
			)
		);
	}

	/* Marca los hallazgos sin alterar el documento. */
	function resaltar(seccion, hallazgos) {
		if (!window.Highlight || !CSS.highlights) {
			return null;
		}
		CSS.highlights.delete("busqueda");
		if (!seccion) {
			return null;
		}
		const nodos = [];
		const recorrido = document.createTreeWalker(
			cuerpo(seccion),
			NodeFilter.SHOW_TEXT,
		);
		let inicio = 0;
		while (recorrido.nextNode()) {
			const nodo = recorrido.currentNode;
			nodos.push({ nodo, inicio });
			inicio += nodo.length;
		}
		const ubicar = (posicion) =>
			nodos.findLast((candidato) => candidato.inicio <= posicion);
		const rangos = hallazgos.map(([desde, hasta]) => {
			const rango = new Range();
			const a = ubicar(desde);
			const b = ubicar(hasta - 1);
			rango.setStart(a.nodo, desde - a.inicio);
			rango.setEnd(b.nodo, hasta - b.inicio);
			return rango;
		});
		CSS.highlights.set("busqueda", new Highlight(...rangos));
		return rangos[0];
	}

	const dialogo = crear("dialog", "busqueda");
	dialogo.setAttribute("aria-label", "Buscar en la Constitución");
	const formulario = crear("form");
	const campo = crear("input");
	campo.type = "search";
	campo.id = "busqueda-campo";
	campo.placeholder = "Número de artículo, palabra o frase";
	campo.setAttribute("aria-label", "Buscar en la Constitución");
	campo.autocomplete = "off";
	const estado = crear("p", "busqueda-estado");
	estado.setAttribute("role", "status");
	const lista = crear("ul", "busqueda-resultados");
	formulario.append(
		campo,
		boton("", "Cerrar", () => dialogo.close()),
	);
	dialogo.append(formulario, estado, lista);
	document.body.append(dialogo);

	function fragmento({ original, hallazgos }) {
		const [desde, hasta] = hallazgos[0];
		const inicio = original.lastIndexOf(" ", Math.max(0, desde - 60)) + 1;
		const corte = original.indexOf(" ", hasta + 110);
		const fin = corte === -1 ? original.length : corte;
		const parrafo = crear("span", "busqueda-fragmento");
		parrafo.append(
			(inicio > 0 ? "…" : "") + original.slice(inicio, desde),
			crear("mark", "", original.slice(desde, hasta)),
			original.slice(hasta, fin) + (fin < original.length ? "…" : ""),
		);
		return parrafo;
	}

	function agregarResultado(seccion, detalle, hallazgos) {
		const enlace = crear("a");
		enlace.href = `#${seccion.id}`;
		enlace.append(crear("strong", "", nombre(seccion)), detalle);
		enlace.addEventListener("click", (evento) => {
			if (evento.ctrlKey || evento.metaKey || evento.shiftKey) {
				return;
			}
			evento.preventDefault();
			dialogo.close();
			abrirMenu(false);
			const yaElegida = elegida() === seccion;
			const mostrar = () => {
				const primero = resaltar(seccion, hallazgos);
				primero?.startContainer.parentElement.scrollIntoView({
					block: "center",
				});
			};
			if (yaElegida) {
				mostrar();
				return;
			}
			window.addEventListener("hashchange", mostrar, { once: true });
			location.hash = seccion.id;
		});
		const elemento = crear("li");
		elemento.append(enlace);
		lista.append(elemento);
	}

	function actualizarResultados() {
		const consulta = campo.value;
		lista.replaceChildren();
		const directo = articuloPorNumero(consulta);
		if (directo) {
			agregarResultado(directo, crear("span", "", "Ir al artículo"), []);
		}
		const resultados = buscar(consulta);
		for (const resultado of resultados.slice(0, MAX_RESULTADOS)) {
			agregarResultado(
				resultado.seccion,
				fragmento(resultado),
				resultado.hallazgos,
			);
		}
		if (resultados.length > 0) {
			const articulos = resultados.filter((r) => r.articulo).length;
			const transitorios = resultados.length - articulos;
			const recorte =
				resultados.length > MAX_RESULTADOS
					? ` Se muestran los primeros ${MAX_RESULTADOS}.`
					: "";
			estado.textContent = `Aparece en ${contar(articulos, "artículo", "artículos")} y ${contar(transitorios, "apartado", "apartados")} de transitorios.${recorte}`;
		} else if (consulta.trim().length > 2 && !directo) {
			estado.textContent = "Sin resultados. Prueba con menos palabras.";
		} else {
			estado.textContent = "";
		}
	}

	let espera = 0;
	campo.addEventListener("input", () => {
		clearTimeout(espera);
		espera = setTimeout(actualizarResultados, 120);
	});
	formulario.addEventListener("submit", (evento) => {
		evento.preventDefault();
		clearTimeout(espera);
		actualizarResultados();
		lista.querySelector("a")?.click();
	});
	dialogo.addEventListener("click", (evento) => {
		if (evento.target === dialogo) {
			dialogo.close();
		}
	});

	function abrirBusqueda() {
		if (!dialogo.open) {
			dialogo.showModal();
			campo.select();
		}
	}

	const abrir = boton("banner-busqueda", "🔍", abrirBusqueda);
	abrir.setAttribute("aria-label", "Buscar");
	abrir.title = "Buscar (tecla /)";
	document.querySelector("#top-banner .banner-links")?.before(abrir);
	for (const otro of document.querySelectorAll(".abrir-busqueda")) {
		otro.hidden = false;
		otro.addEventListener("click", abrirBusqueda);
	}

	// --- Atajos de teclado -------------------------------------------------

	document.addEventListener("keydown", (evento) => {
		if (evento.key === "Escape") {
			abrirMenu(false);
			return;
		}
		if (
			evento.ctrlKey ||
			evento.metaKey ||
			evento.altKey ||
			evento.shiftKey !== (evento.key === "/" && evento.shiftKey) ||
			dialogo.open ||
			evento.target.matches("input, textarea, select")
		) {
			return;
		}
		if (evento.key === "/") {
			evento.preventDefault();
			abrirBusqueda();
			return;
		}
		const rel = { ArrowLeft: "prev", ArrowRight: "next" }[evento.key];
		if (rel) {
			elegida()?.querySelector(`.articulo-nav a[rel="${rel}"]`)?.click();
		}
	});

	actualizar();
})();
