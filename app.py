# ==============================================================================
# app.py
# Streamlit app: el usuario sube el área de estudio (KML), marca qué cruces
# quiere consultar y ve una vista previa (tablas + mapas) — sin escribir
# código. Puerto de la app R/Shiny (ver ../reportes_sig/reportes_sig/app.R).
#
# Correr localmente:
#   streamlit run app.py
# ==============================================================================

import datetime
import html
import os
import tempfile

import matplotlib

matplotlib.use("Agg")

import streamlit as st
from streamlit_folium import st_folium

from core import config as cfg
from core import exportar
from core import mapas_folium as mapas
from core.io_capas import cargar_aoi_kml, cargar_capa, invalidar_cache_capas
from core.procesamiento import aoi_polygon, cruce_distritos, ejecutar_cruces, ok_resultado, to_utm_epsg


def _mostrar_mapa(fig, key):
    st_folium(fig, key=key, height=500, use_container_width=True, returned_objects=[])


def _tabla(df):
    # st.dataframe() muestra CUALQUIER valor faltante (NaN, pd.NA, None) como
    # el texto literal "None" -- pasa seguido con columnas reales que no
    # tienen el candidato esperado (ej. "población"/"hogares" en comunidades
    # MIDAGRI, ver README). fillna("") lo deja en blanco, más limpio.
    st.dataframe(exportar.columnas_legibles(df.fillna("")), width="stretch", hide_index=True)


st.set_page_config(page_title=cfg.CONFIG_REPORTE["titulo_reporte"], page_icon="🗺️", layout="wide")

# ------------------------------------------------------------------------------
# Estilos. Colores de marca Ausenco (negro + cian #1AAFE2, de ausenco.com);
# tipografía, radios y bordes base van en .streamlit/config.toml. Aquí solo:
#   - el cajetín (bloque de título tipo plano de ingeniería, <div> propio),
#   - los pasos del panel lateral,
#   - las pestañas de sección (st.radio), con selectores por data-testid /
#     atributos de react-aria, estables entre versiones de Streamlit.
# ------------------------------------------------------------------------------
st.markdown(
    """
    <style>
    .block-container { padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1200px; }

    .cajetin {
        display: grid; grid-template-columns: 1.5fr 1fr 1fr; grid-template-rows: auto auto;
        border: 2px solid #000; margin-bottom: 1.4rem; font-variant-numeric: tabular-nums;
    }
    .cajetin-titulo {
        grid-row: 1 / span 2; background: #000; color: #fff; padding: 1.1rem 1.3rem;
        display: flex; flex-direction: column; justify-content: space-between; gap: 1.2rem;
    }
    .stMarkdown .cajetin-h {
        font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.85rem;
        line-height: 1.08; color: #fff; margin: 0; padding: 0; letter-spacing: -0.005em;
    }
    .stMarkdown .cajetin-titulo .cajetin-sub { color: #AEB9C1; font-size: 0.9rem; margin: 0; max-width: 30ch; line-height: 1.35; }
    .cajetin-celda { padding: 0.65rem 0.9rem 0.7rem; border-left: 1px solid #000; min-width: 0; }
    .cajetin-celda:nth-child(2), .cajetin-celda:nth-child(3) { border-bottom: 1px solid #000; }
    .stMarkdown .cajetin-etq { color: #5B6770; font-size: 0.78rem; font-weight: 500; margin: 0 0 0.15rem; }
    .stMarkdown .cajetin-val { color: #000; font-size: 1.02rem; font-weight: 600; margin: 0; line-height: 1.25; overflow-wrap: anywhere; }
    .stMarkdown .cajetin-det { color: #5B6770; font-size: 0.82rem; margin: 0.1rem 0 0; line-height: 1.3; }
    .stMarkdown .cajetin-val.pendiente { color: #8A959D; font-weight: 500; }
    .cajetin-wrap { container-type: inline-size; }
    @container (max-width: 640px) {
        .cajetin { grid-template-columns: 1fr 1fr; }
        .cajetin-titulo { grid-row: auto; grid-column: 1 / span 2; }
        .cajetin-celda { border-left: none; border-top: 1px solid #000; }
        .cajetin-celda:nth-child(even) { border-right: 1px solid #000; }
        .cajetin-celda:nth-child(2), .cajetin-celda:nth-child(3) { border-bottom: none; }
    }

    .paso { display: flex; align-items: center; gap: 0.6rem; margin: 0.3rem 0 0.55rem; }
    .paso-n {
        width: 1.55rem; height: 1.55rem; border-radius: 50%; background: #000; color: #fff;
        font-weight: 700; font-size: 0.82rem; display: inline-flex; align-items: center;
        justify-content: center; flex-shrink: 0;
    }
    .paso.hecho .paso-n { background: #1AAFE2; color: #000; }
    .paso-t { font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.18rem; color: #000; }
    .paso-d { margin-left: auto; color: #5B6770; font-size: 0.85rem; font-variant-numeric: tabular-nums; }
    .stMarkdown .grupo { font-weight: 600; font-size: 0.86rem; color: #5B6770; margin: 0.7rem 0 0.15rem; }

    .vacio { border-left: 3px solid #000; padding: 0.2rem 0 0.2rem 1rem; max-width: 62ch; margin-top: 0.5rem; }
    .stMarkdown .vacio-t { font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.3rem; margin: 0 0 0.3rem; color: #000; }
    .stMarkdown .vacio p { margin: 0; color: #3A4852; }

    div[role="radiogroup"] {
        gap: 1.7rem; row-gap: 0; flex-wrap: wrap; border-bottom: 1px solid #D5DCE0; margin-bottom: 1.2rem;
    }
    div[role="radiogroup"] label[data-testid="stRadioOption"] {
        padding: 0.45rem 0 0.5rem; margin: 0 0 -1px 0; border-bottom: 3px solid transparent;
    }
    div[role="radiogroup"] label[data-testid="stRadioOption"] > div > div > div:not([data-testid="stMarkdownContainer"]) {
        display: none;
    }
    div[role="radiogroup"] label[data-testid="stRadioOption"] p {
        font-family: 'Barlow Semi Condensed', sans-serif; font-weight: 600; font-size: 1.05rem; color: #5B6770;
    }
    div[role="radiogroup"] label[data-testid="stRadioOption"]:hover p { color: #000; }
    div[role="radiogroup"] label[data-selected="true"] { border-bottom-color: #1AAFE2; }
    div[role="radiogroup"] label[data-selected="true"] p { color: #000; }
    div[role="radiogroup"] label[data-focus-visible="true"] { outline: 2px solid #0B7FA6; outline-offset: 3px; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------------------
# Estado de sesión (equivalente a las reactives de Shiny)
# ------------------------------------------------------------------------------
st.session_state.setdefault("cache_capas", {})
st.session_state.setdefault("resultado", None)
st.session_state.setdefault("identidad_kml", None)
st.session_state.setdefault("kml_tmp_path", None)
st.session_state.setdefault("ubicacion_tabla", None)
st.session_state.setdefault("meta_aoi", None)

ETIQUETAS = cfg.etiquetas_cruces()

# Etiquetas cortas y agrupadas para el panel lateral (las de CONFIG_CRUCES son
# las largas, pensadas para el reporte). Un cruce nuevo en config.py que no
# esté aquí cae solo en "Otros", con su etiqueta larga.
_GRUPOS_CRUCES = [
    ("Territorio", [("distritos", "Distritos"), ("localidades", "Centros poblados y población dispersa")]),
    (
        "Comunidades",
        [
            ("comunidades_bdpi", "Comunidades indígenas (BDPI)"),
            ("cp_bdpi", "Centros poblados indígenas (BDPI)"),
            ("comunidades_midagri", "Comunidades campesinas (MIDAGRI)"),
            ("comunidades_cofopri", "Comunidades campesinas (COFOPRI)"),
        ],
    ),
    ("Infraestructura y servicios", [("vias", "Red vial"), ("educacion", "Instituciones educativas")]),
]
_ids_config = cfg.nombres_cruces()
_GRUPOS_CRUCES = [(g, [(c, e) for c, e in items if c in _ids_config]) for g, items in _GRUPOS_CRUCES]
_agrupados = {c for _, items in _GRUPOS_CRUCES for c, _ in items}
_otros = [(c, ETIQUETAS[c]) for c in _ids_config if c not in _agrupados]
if _otros:
    _GRUPOS_CRUCES.append(("Otros", _otros))
ETIQUETA_CORTA = {c: e for _, items in _GRUPOS_CRUCES for c, e in items}

_MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _metadatos_aoi(aoi):
    """Superficie (ha) y zona UTM del área de estudio, para el cajetín."""
    aoi_ll = aoi_polygon(aoi).to_crs(4326)
    epsg = to_utm_epsg(aoi_ll)
    if epsg == 3857:
        return {"area_ha": None, "sistema": "WGS 84", "epsg": "EPSG:4326"}
    area_ha = aoi_ll.to_crs(epsg).geometry.union_all().area / 10_000
    hemisferio = "S" if epsg // 100 == 327 else "N"
    return {"area_ha": area_ha, "sistema": f"WGS 84 / UTM {epsg % 100} {hemisferio}", "epsg": f"EPSG:{epsg}"}


def _celda(etiqueta, valor, detalle=""):
    clase = "cajetin-val" if valor else "cajetin-val pendiente"
    texto = html.escape(valor) if valor else "Pendiente"
    det = f'<p class="cajetin-det">{html.escape(detalle)}</p>' if detalle else ""
    return f'<div class="cajetin-celda"><p class="cajetin-etq">{etiqueta}</p><p class="{clase}">{texto}</p>{det}</div>'


def _cajetin():
    ident = st.session_state.identidad_kml
    meta = st.session_state.meta_aoi
    ubi = st.session_state.ubicacion_tabla

    area_val, area_det = "", ""
    if ident:
        area_val = os.path.splitext(ident[0])[0]
        if meta and meta["area_ha"] is not None:
            area_det = f"{meta['area_ha']:,.1f} ha".replace(",", " ")

    ubi_val, ubi_det = "", ""
    if ident and ubi is not None and len(ubi):
        unicos = lambda col: list(dict.fromkeys(ubi[col].dropna().astype(str)))
        distritos = unicos("Distrito")
        ubi_val = ", ".join(distritos[:3]) + (f" y {len(distritos) - 3} más" if len(distritos) > 3 else "")
        ubi_det = f"{', '.join(unicos('Provincia'))} ({', '.join(unicos('Departamento'))})"
    elif ident:
        ubi_val, ubi_det = "Sin distrito asociado", "El área no cruza la capa de distritos"

    sis_val, sis_det = (meta["sistema"], meta["epsg"]) if (ident and meta) else ("", "")

    hoy = datetime.date.today()
    fecha = f"{hoy.day} de {_MESES[hoy.month - 1]} de {hoy.year}"

    st.markdown(
        '<div class="cajetin-wrap"><div class="cajetin">'
        '<div class="cajetin-titulo">'
        f'<p class="cajetin-h" role="heading" aria-level="1">{html.escape(cfg.CONFIG_REPORTE["titulo_reporte"])}</p>'
        '<p class="cajetin-sub">Cruce del área de estudio con capas sociales oficiales del Perú</p>'
        "</div>"
        + _celda("Área de estudio", area_val, area_det)
        + _celda("Ubicación", ubi_val, ubi_det)
        + _celda("Sistema de referencia", sis_val, sis_det)
        + _celda("Fecha de consulta", fecha)
        + "</div></div>",
        unsafe_allow_html=True,
    )


def _paso(n, titulo, hecho=False, detalle=""):
    clase = "paso hecho" if hecho else "paso"
    marca = "✓" if hecho else str(n)
    det = f'<span class="paso-d">{detalle}</span>' if detalle else ""
    st.markdown(
        f'<div class="{clase}"><span class="paso-n">{marca}</span><span class="paso-t">{titulo}</span>{det}</div>',
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------------------
# SIDEBAR: formulario en 3 pasos
# ------------------------------------------------------------------------------
with st.sidebar:
    kml_cargado = st.session_state.identidad_kml is not None
    _paso(1, "Área de estudio", hecho=kml_cargado)
    kml_file = st.file_uploader("KML del área de estudio", type=["kml"], label_visibility="collapsed")

    if kml_file is None:
        st.session_state.identidad_kml = None
        st.session_state.meta_aoi = None
        st.session_state.ubicacion_tabla = None
        st.session_state.resultado = None
    else:
        identidad = (kml_file.name, kml_file.size)
        if identidad != st.session_state.identidad_kml:
            # KML nuevo: cualquier capa cacheada quedó filtrada espacialmente
            # al área de estudio ANTERIOR y ya no sirve para esta.
            st.session_state.identidad_kml = identidad
            invalidar_cache_capas(st.session_state.cache_capas)
            st.session_state.resultado = None

            tmp_dir = tempfile.mkdtemp(prefix="reportes_sig_")
            tmp_path = os.path.join(tmp_dir, kml_file.name)
            with open(tmp_path, "wb") as f:
                f.write(kml_file.getbuffer())
            st.session_state.kml_tmp_path = tmp_path

            # --- Validación rápida de ubicación: solo el cruce de distritos
            # (el más liviano) para llenar el cajetín de inmediato, sin
            # esperar a "Ejecutar cruces". De paso deja la capa de distritos
            # ya en caché para cuando corra el análisis completo.
            try:
                aoi_previa = cargar_aoi_kml(tmp_path)
                st.session_state.meta_aoi = _metadatos_aoi(aoi_previa)
                distritos_previa = cargar_capa(st.session_state.cache_capas, "distritos", aoi_previa)
                st.session_state.ubicacion_tabla = cruce_distritos(aoi_previa, distritos_previa)["tabla"]
            except Exception:
                st.session_state.ubicacion_tabla = None
            st.rerun()

    _n_marcados = sum(1 for cid in _ids_config if st.session_state.get(f"chk_{cid}", True))
    _paso(2, "Capas a cruzar", detalle=f"{_n_marcados} de {len(_ids_config)}")
    checks_sel = []
    for grupo, items in _GRUPOS_CRUCES:
        st.markdown(f'<p class="grupo">{grupo}</p>', unsafe_allow_html=True)
        for cid, etiqueta in items:
            if st.checkbox(etiqueta, value=True, key=f"chk_{cid}"):
                checks_sel.append(cid)

    st.write("")
    _paso(3, "Cruzar", hecho=st.session_state.resultado is not None)
    ejecutar = st.button("Ejecutar cruces", type="primary", use_container_width=True, disabled=(kml_file is None))

# ------------------------------------------------------------------------------
# Ejecuta todos los cruces seleccionados al presionar el botón
# ------------------------------------------------------------------------------
_cajetin()

if ejecutar:
    if not checks_sel:
        st.error("Marca al menos una capa para ejecutar los cruces.")
    else:
        with st.spinner("Cruzando las capas con el área de estudio…"):
            try:
                aoi = cargar_aoi_kml(st.session_state.kml_tmp_path)
                salida = ejecutar_cruces(st.session_state.cache_capas, aoi, checks_sel)
                st.session_state.resultado = {
                    "aoi": aoi,
                    "checks": checks_sel,
                    "resultados": salida["resultados"],
                    "distritos_capa": salida["distritos_capa"],
                }
                st.rerun()
            except Exception as e:
                st.error(f"No se pudo leer el KML: {e}")
                st.session_state.resultado = None

resultado = st.session_state.resultado

if resultado is None:
    if st.session_state.identidad_kml:
        titulo_vacio = "El área de estudio ya está cargada"
        texto_vacio = (
            "Revisa las capas marcadas en el panel izquierdo y presiona <b>Ejecutar cruces</b>. "
            "Las tablas y los mapas de cada tema aparecerán aquí."
        )
    else:
        titulo_vacio = "Carga un área de estudio para empezar"
        texto_vacio = (
            "Sube el KML del proyecto en el panel izquierdo, elige las capas a cruzar y presiona "
            "<b>Ejecutar cruces</b>. Las tablas y los mapas de cada tema aparecerán aquí."
        )
    st.markdown(
        f'<div class="vacio"><p class="vacio-t">{titulo_vacio}</p><p>{texto_vacio}</p></div>',
        unsafe_allow_html=True,
    )
    st.stop()

# ------------------------------------------------------------------------------
# Resumen de la ejecución + descarga
# ------------------------------------------------------------------------------
errores = [k for k, v in resultado["resultados"].items() if isinstance(v, Exception)]
n_ok = len(resultado["checks"]) - len([k for k in errores if k in resultado["checks"]])
col_res, col_excel, col_capas = st.columns([2.4, 1, 1], vertical_alignment="center")
with col_res:
    st.markdown(f"**{n_ok} de {len(resultado['checks'])}** capas cruzadas con el área de estudio.")
    if errores:
        st.markdown(f":red[No se pudo calcular: {', '.join(ETIQUETA_CORTA.get(k, ETIQUETAS.get(k, k)) for k in errores)}.]")
with col_excel:
    excel_bytes = exportar.construir_excel(resultado)
    if excel_bytes:
        st.download_button(
            "Descargar Excel",
            data=excel_bytes,
            file_name="reportes_sig_resultados.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
with col_capas:
    # Los .zip se arman recién al hacer clic (data=callable): no se rehacen
    # en cada recarga de la página.
    _base_zip = "capas_" + os.path.splitext(st.session_state.identidad_kml[0])[0] if st.session_state.identidad_kml else "capas"
    with st.popover("Descargar capas", use_container_width=True):
        st.caption("Una capa por tema con resultados, más el área de estudio. En WGS 84, dentro de un .zip.")
        st.download_button(
            "KML para Google Earth",
            data=lambda: exportar.construir_capas_zip(resultado, "kml"),
            file_name=f"{_base_zip}_kml.zip",
            mime="application/zip",
            on_click="ignore",
            use_container_width=True,
        )
        st.download_button(
            "Shapefile para QGIS o ArcGIS",
            data=lambda: exportar.construir_capas_zip(resultado, "shp"),
            file_name=f"{_base_zip}_shp.zip",
            mime="application/zip",
            on_click="ignore",
            use_container_width=True,
        )


def chequear(id_):
    """Valida que un check haya sido seleccionado y calculado sin error --
    equivalente a chequear() en app.R. Devuelve el resultado o None (y ya deja
    el mensaje correspondiente renderizado en la pestaña)."""
    if id_ not in resultado["checks"]:
        st.caption(
            f"Marca «{ETIQUETA_CORTA.get(id_, ETIQUETAS[id_])}» en el panel izquierdo y vuelve a ejecutar los cruces."
        )
        return None
    r = resultado["resultados"].get(id_)
    if not ok_resultado(r):
        st.warning(f"No se pudo calcular este cruce: {r}" if isinstance(r, Exception) else "No se pudo calcular este cruce.")
        return None
    return r


# st.tabs() de Streamlit mantiene TODAS las pestañas montadas en el DOM
# (ocultas por CSS, no desmontadas) -- un mapa folium creado dentro de una
# pestaña oculta se inicializa con el contenedor a tamaño 0 y queda con el
# zoom/centro roto (el mismo bug que ya vimos con leaflet en Shiny+Bootstrap).
# Con un selector + if/elif, en cambio, solo se ejecuta (y solo existe en el
# DOM) el bloque de la sección activa -- su mapa nunca se crea oculto.
_IDS_SECCION = {
    "Distritos": ["distritos"],
    "Localidades": ["localidades"],
    "Comunidades": ["comunidades_bdpi", "cp_bdpi", "comunidades_midagri", "comunidades_cofopri"],
    "Vías": ["vias"],
    "Educación": ["educacion"],
    "Salud": [],
}
SECCIONES = list(_IDS_SECCION)


def _conteo(ids):
    filas = [len(r["tabla"]) for r in (resultado["resultados"].get(i) for i in ids) if ok_resultado(r) and "tabla" in r]
    return sum(filas) if filas else None


def _etiqueta_seccion(s):
    n = _conteo(_IDS_SECCION[s])
    return s if n is None else f"{s} :gray[{n}]"


seccion = st.radio("Sección", SECCIONES, horizontal=True, label_visibility="collapsed", format_func=_etiqueta_seccion)

if seccion == "Distritos":
    r = chequear("distritos")
    if r is not None:
        _tabla(r["tabla"])
        if len(r["sf_sel"]):
            _mostrar_mapa(mapas.mapa_folium_distritos(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"]), "mapa_distritos")
        else:
            st.caption("No hay distritos para mapear.")

elif seccion == "Localidades":
    r = chequear("localidades")
    if r is not None:
        if len(r["tabla"]):
            _tabla(r["tabla"])
            st.markdown("##### Resumen por distrito y categoría")
            _tabla(r["resumen"])
            _mostrar_mapa(mapas.mapa_folium_localidades(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"]), "mapa_localidades")
        else:
            st.caption(
                "Ningún centro poblado ni población dispersa cae dentro del área de estudio. "
                "Si necesitas el entorno, prueba con un KML del área de influencia."
            )

elif seccion == "Comunidades":
    _SUB_COMUNIDADES = {
        "BDPI": "comunidades_bdpi",
        "Centros poblados BDPI": "cp_bdpi",
        "MIDAGRI": "comunidades_midagri",
        "COFOPRI": "comunidades_cofopri",
    }

    def _etiqueta_sub(s):
        n = _conteo([_SUB_COMUNIDADES[s]])
        return s if n is None else f"{s} ({n})"

    sub = st.segmented_control(
        "Fuente",
        list(_SUB_COMUNIDADES),
        default="BDPI",
        format_func=_etiqueta_sub,
        label_visibility="collapsed",
        key="sub_comunidades",
    ) or "BDPI"

    if sub == "BDPI":
        r = chequear("comunidades_bdpi")
        if r is not None:
            if len(r["tabla"]):
                _tabla(r["tabla"])
                _mostrar_mapa(
                    mapas.mapa_folium_comunidad(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"], "Comunidades BDPI"),
                    "mapa_bdpi",
                )
            else:
                st.caption("No hay comunidades indígenas de la BDPI en el área de estudio.")

    elif sub == "Centros poblados BDPI":
        r = chequear("cp_bdpi")
        if r is not None:
            if len(r["tabla"]):
                _tabla(r["tabla"])
                _mostrar_mapa(mapas.mapa_folium_cp_bdpi(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"]), "mapa_cpbdpi")
            else:
                st.caption("No hay centros poblados indígenas de la BDPI en el área de estudio.")

    elif sub == "MIDAGRI":
        r = chequear("comunidades_midagri")
        if r is not None:
            if len(r["tabla"]):
                _tabla(r["tabla"])
                midagri_excel = resultado["resultados"].get("midagri_excel")
                if midagri_excel is not None and len(midagri_excel):
                    st.markdown("##### Coincidencias en el padrón de comunidades (Excel)")
                    _tabla(midagri_excel)
                _mostrar_mapa(
                    mapas.mapa_folium_comunidad(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"], "Comunidades MIDAGRI"),
                    "mapa_midagri",
                )
            else:
                st.caption("No hay comunidades campesinas de MIDAGRI dentro del área ni a menos de 300 m.")

    elif sub == "COFOPRI":
        r = chequear("comunidades_cofopri")
        if r is not None:
            if len(r["tabla"]):
                _tabla(r["tabla"])
                _mostrar_mapa(
                    mapas.mapa_folium_comunidad(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"], "Comunidades COFOPRI"),
                    "mapa_cofopri",
                )
            else:
                st.caption("No hay comunidades campesinas de COFOPRI en el área de estudio.")

elif seccion == "Vías":
    r = chequear("vias")
    if r is not None:
        if len(r["tabla"]):
            _tabla(r["tabla"])
            _mostrar_mapa(mapas.mapa_folium_vias(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"]), "mapa_vias")
        else:
            st.caption("Ningún tramo de la red vial nacional, departamental o vecinal cruza el área de estudio.")

elif seccion == "Educación":
    r = chequear("educacion")
    if r is not None:
        if len(r["tabla"]):
            _tabla(r["tabla"])
            st.markdown("##### Resumen por distrito y nivel")
            _tabla(r["resumen"])
            _mostrar_mapa(mapas.mapa_folium_educacion(resultado["aoi"], resultado["distritos_capa"], r["sf_sel"]), "mapa_educacion")
        else:
            st.caption("No hay instituciones educativas dentro del área de estudio.")

elif seccion == "Salud":
    # A diferencia de las demás secciones, esta NO es un cruce con tabla: son
    # capas de referencia visual (WMS, IDEP/GeoPerú) -- el WFS de ese
    # geoserver está bloqueado por Cloudflare, así que no se puede traer como
    # datos por establecimiento, solo mostrarse superpuesta en el mapa.
    st.caption(
        "Hospitales, institutos, centros y puestos de salud publicados por IDEP/GeoPerú. "
        "Se muestran solo como capas del mapa: el servidor no permite descargar los datos "
        "de cada establecimiento, por eso esta sección no tiene tabla."
    )
    _mostrar_mapa(mapas.mapa_folium_salud(resultado["aoi"], resultado["distritos_capa"]), "mapa_salud")
