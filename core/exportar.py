# ==============================================================================
# exportar.py
# Arma un único archivo Excel (una hoja por cruce ejecutado) a partir del
# `resultado` guardado en session_state -- reemplaza en espíritu al reporte
# PDF que tenía la versión R (descontinuado por problemas de LaTeX en la red
# del usuario, ver README).
# ==============================================================================

import io
import os
import re
import tempfile
import zipfile

import geopandas as gpd
import pandas as pd
import shapely

from .procesamiento import ok_resultado

# Nombres cortos por cruce para las hojas del Excel (las etiquetas completas
# de CONFIG_CRUCES son muy largas para el límite de 31 caracteres de Excel).
_NOMBRE_CORTO = {
    "distritos": "Distritos",
    "localidades": "Localidades",
    "comunidades_bdpi": "Comunidades BDPI",
    "cp_bdpi": "Centros poblados BDPI",
    "comunidades_midagri": "Comunidades MIDAGRI",
    "comunidades_cofopri": "Comunidades COFOPRI",
    "vias": "Vías",
    "educacion": "Centros educativos",
}

_INVALIDOS_HOJA = re.compile(r"[\[\]:\*\?/\\]")

# Encabezados legibles para las tablas (pantalla y Excel). Columnas que no
# estén aquí (p. ej. las del padrón Excel de comunidades) pasan con el mismo
# criterio: guiones bajos a espacios y mayúscula inicial.
_NOMBRES_COLUMNAS = {
    "nom_ccpp": "Centro poblado",
    "categoria": "Categoría",
    "num_hogares": "Hogares",
    "hogares": "Hogares",
    "poblacion": "Población",
    "nombre": "Nombre",
    "nombre_tramo": "Tramo",
    "codigo": "Código",
    "jerarquia": "Jerarquía",
    "superficie": "Superficie de rodadura",
    "estado": "Estado",
    "longitud_km": "Longitud (km)",
    "nivel_modalidad": "Nivel / modalidad",
    "nivel_grupo": "Nivel",
    "distrito": "Distrito",
    "provincia": "Provincia",
    "departamento": "Departamento",
}


def columnas_legibles(df):
    def _legible(c):
        c = str(c)
        if c in _NOMBRES_COLUMNAS:
            return _NOMBRES_COLUMNAS[c]
        return c[:1].upper() + c[1:].replace("_", " ") if c.islower() else c

    return df.rename(columns=_legible)


def _nombre_hoja(nombre, usados):
    """Nombre de hoja válido para Excel (máx. 31 caracteres, sin
    [ ] : * ? / \\, único dentro del archivo)."""
    limpio = _INVALIDOS_HOJA.sub(" ", nombre).strip()[:31] or "Hoja"
    base, i = limpio, 1
    while limpio in usados:
        sufijo = f" ({i})"
        limpio = (base[: 31 - len(sufijo)] + sufijo) if len(base) + len(sufijo) > 31 else base + sufijo
        i += 1
    usados.add(limpio)
    return limpio


def construir_excel(resultado):
    """Arma un .xlsx en memoria con una hoja por tabla de cada cruce
    ejecutado (y con resultado válido). Devuelve los bytes del archivo, o
    None si no hay ninguna tabla con datos para exportar."""
    resultados = resultado["resultados"]
    usados = set()
    buffer = io.BytesIO()
    hubo_contenido = False

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for id_ in resultado["checks"]:
            r = resultados.get(id_)
            if not ok_resultado(r) or not isinstance(r, dict):
                continue
            nombre_base = _NOMBRE_CORTO.get(id_, id_)

            tabla = r.get("tabla")
            if tabla is not None and len(tabla):
                columnas_legibles(tabla.fillna("")).to_excel(writer, sheet_name=_nombre_hoja(nombre_base, usados), index=False)
                hubo_contenido = True

            resumen = r.get("resumen")
            if resumen is not None and len(resumen):
                columnas_legibles(resumen.fillna("")).to_excel(
                    writer, sheet_name=_nombre_hoja(f"{nombre_base} (resumen)", usados), index=False
                )
                hubo_contenido = True

            if id_ == "comunidades_midagri":
                midagri_excel = resultados.get("midagri_excel")
                if midagri_excel is not None and len(midagri_excel):
                    midagri_excel.fillna("").to_excel(
                        writer, sheet_name=_nombre_hoja("MIDAGRI vs padrón Excel", usados), index=False
                    )
                    hubo_contenido = True

    if not hubo_contenido:
        return None
    return buffer.getvalue()


# ------------------------------------------------------------------------------
# Capas (KML / Shapefile): una por cruce con resultados + el área de estudio.
# Solo los campos estandarizados que cada cruce ya agrega a su sf_sel (no las
# cientos de columnas de las capas fuente), con nombres de <= 10 caracteres
# para que el .dbf del Shapefile no los recorte. El primer campo de cada capa
# es el nombre visible del elemento en Google Earth (NameField del KML).
# ------------------------------------------------------------------------------
_CAMPOS_COMUNIDAD = [
    ("cc_nombre", "nombre"), ("cc_dist", "distrito"), ("cc_prov", "provincia"),
    ("cc_dpto", "dpto"), ("cc_fuente", "fuente"),
]
_CAPAS = {
    "distritos": ("distritos", [("distrito", "distrito"), ("provincia", "provincia"), ("departamento", "dpto")]),
    "localidades": ("localidades", [
        ("nom_ccpp", "nombre"), ("categoria", "categoria"), ("num_hogares", "hogares"),
        ("distrito", "distrito"), ("provincia", "provincia"), ("departamento", "dpto"),
    ]),
    "comunidades_bdpi": ("comunidades_bdpi", _CAMPOS_COMUNIDAD),
    "cp_bdpi": ("centros_poblados_bdpi", [("nom_label", "nombre")]),
    "comunidades_midagri": ("comunidades_midagri", _CAMPOS_COMUNIDAD),
    "comunidades_cofopri": ("comunidades_cofopri", _CAMPOS_COMUNIDAD),
    "vias": ("vias", [("via_nombre", "nombre"), ("via_codigo", "codigo"), ("via_jerarquia", "jerarquia")]),
    "educacion": ("instituciones_educativas", [("ie_nombre", "nombre"), ("ie_nivel_grupo", "nivel")]),
}
_FAMILIA = {0: "puntos", 1: "lineas", 2: "poligonos"}


def _sin_colecciones(geom):
    """make_valid() puede dejar GeometryCollection (ej. polígono + línea de
    borde); se conservan solo las partes de mayor dimensión."""
    if geom is None or geom.geom_type != "GeometryCollection":
        return geom
    partes = [g for g in geom.geoms if not g.is_empty]
    if not partes:
        return None
    dim = max(shapely.get_dimensions(p) for p in partes)
    return shapely.union_all([p for p in partes if shapely.get_dimensions(p) == dim])


def _capa_limpia(gdf, campos):
    datos = {dst: gdf[src].to_numpy() for src, dst in campos if src in gdf.columns}
    out = gpd.GeoDataFrame(datos, geometry=list(gdf.geometry.apply(_sin_colecciones)), crs=gdf.crs)
    out = out[out.geometry.notna() & ~out.geometry.is_empty].to_crs(4326)
    for c in out.columns.drop("geometry"):
        if pd.api.types.is_numeric_dtype(out[c]) and not pd.api.types.is_bool_dtype(out[c]):
            continue
        out[c] = out[c].astype(object).where(out[c].notna(), "").astype(str)
    return out.reset_index(drop=True)


def _capas_de(resultado):
    """[(nombre_archivo, gdf limpio, campo_nombre)] de lo que se va a exportar."""
    capas = []
    aoi = resultado["aoi"]
    # Se conservan los nombres de los elementos del KML original (tajo,
    # depósito, etc.) cuando los trae.
    nombres = aoi["Name"].astype(str).str.strip() if "Name" in aoi.columns else pd.Series([""] * len(aoi))
    nombres = nombres.where(~nombres.isin(["", "nan", "None"]), "Área de estudio")
    datos_aoi = {"nombre": nombres.to_numpy()}
    # KML exportados desde CAD traen la capa de dibujo en LAYER: es lo que
    # distingue tajo, depósitos, líneas de flujo, etc.
    if "LAYER" in aoi.columns:
        datos_aoi["capa"] = aoi["LAYER"].fillna("").astype(str).to_numpy()
    aoi_limpia = gpd.GeoDataFrame(
        datos_aoi,
        geometry=list(aoi.geometry.apply(_sin_colecciones)), crs=aoi.crs,
    )
    aoi_limpia = aoi_limpia[aoi_limpia.geometry.notna() & ~aoi_limpia.geometry.is_empty].to_crs(4326)
    capas.append(("area_estudio", aoi_limpia.reset_index(drop=True), "nombre"))

    for id_ in resultado["checks"]:
        r = resultado["resultados"].get(id_)
        if id_ not in _CAPAS or not ok_resultado(r) or not isinstance(r, dict):
            continue
        sf = r.get("sf_sel")
        if sf is None or not len(sf):
            continue
        archivo, campos = _CAPAS[id_]
        gdf = _capa_limpia(sf, campos)
        if len(gdf):
            capas.append((archivo, gdf, gdf.columns[0]))
    return capas


def construir_capas_zip(resultado, formato):
    """.zip en memoria con las capas en KML ("kml") o Shapefile ("shp")."""
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="capas_") as tmp, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for archivo, gdf, campo_nombre in _capas_de(resultado):
            if formato == "kml":
                ruta = os.path.join(tmp, f"{archivo}.kml")
                # El driver KML toma la etiqueta de cada elemento del campo
                # "Name" (su NameField por defecto).
                gdf.rename(columns={campo_nombre: "Name"}).to_file(ruta, driver="KML")
                zf.write(ruta, f"{archivo}.kml")
                continue
            # Un Shapefile admite un solo tipo de geometría por archivo: si una
            # capa mezcla puntos/líneas/polígonos se separa por familia.
            familias = gdf.geometry.apply(lambda g: _FAMILIA[int(shapely.get_dimensions(g))])
            for fam in familias.unique():
                nombre = archivo if familias.nunique() == 1 else f"{archivo}_{fam}"
                carpeta = os.path.join(tmp, nombre)
                os.makedirs(carpeta, exist_ok=True)
                gdf[familias == fam].to_file(os.path.join(carpeta, f"{nombre}.shp"), driver="ESRI Shapefile", encoding="UTF-8")
                for f in sorted(os.listdir(carpeta)):
                    zf.write(os.path.join(carpeta, f), f"{nombre}/{f}")
    return buffer.getvalue()
