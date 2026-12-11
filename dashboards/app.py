from __future__ import annotations

import math
import os
from pathlib import Path

import duckdb
import geopandas as gpd
import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="Marché immobilier français", layout="wide")
st.title("Marché immobilier résidentiel en France")
st.caption(
    "Transactions DVF agrégées par commune et par mois. "
    "Les mutations individuelles ne sont pas exposées."
)

database = Path(os.environ.get("DUCKDB_PATH", "data/immobilier.duckdb"))
if not database.exists():
    st.info("Aucune base DuckDB. Lancez l'ingestion puis dbt run pour préparer les indicateurs.")
    st.stop()

with duckdb.connect(str(database), read_only=True) as connection:
    try:
        data = connection.execute(
            "select * from marts.fct_prix_commune_mois"
        ).fetchdf()
    except duckdb.Error as error:
        st.error(f"Indicateurs indisponibles. Exécutez dbt run après l'ingestion. Détail : {error}")
        st.stop()

if data.empty:
    st.warning("Aucun indicateur disponible pour les filtres sélectionnés.")
    st.stop()

data["mois"] = pd.to_datetime(data["mois"])
communes = sorted(data["nom_commune"].dropna().unique())
types = sorted(data["type_local"].dropna().unique())
col1, col2, col3 = st.columns(3)
selected_communes = col1.multiselect("Communes", communes)
selected_types = col2.multiselect("Type de logement", types, default=types)
date_range = col3.date_input(
    "Période",
    value=(data["mois"].min().date(), data["mois"].max().date()),
    min_value=data["mois"].min().date(),
    max_value=data["mois"].max().date(),
)

filtered = data[data["type_local"].isin(selected_types)]
if selected_communes:
    filtered = filtered[filtered["nom_commune"].isin(selected_communes)]
if isinstance(date_range, tuple) and len(date_range) == 2:
    filtered = filtered[
        filtered["mois"].between(pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1]))
    ]

if filtered.empty:
    st.warning("Aucun indicateur disponible pour les filtres sélectionnés.")
    st.stop()

metric1, metric2 = st.columns(2)
metric1.metric("Médiane affichée", f"{filtered['prix_m2_median'].median():,.0f} €/m²")
metric2.metric("Ventes agrégées", f"{int(filtered['nombre_ventes'].sum()):,}")

trend = (
    filtered.groupby(["mois", "type_local"], as_index=False)
    .agg(prix_m2_median=("prix_m2_median", "median"))
)
st.subheader("Évolution mensuelle")
st.plotly_chart(
    px.line(
        trend,
        x="mois",
        y="prix_m2_median",
        color="type_local",
        markers=True,
        labels={
            "mois": "Mois",
            "prix_m2_median": "Prix médian (€/m²)",
            "type_local": "Logement",
        },
    ),
    use_container_width=True,
)

st.subheader("Prix par commune")
latest_month = filtered["mois"].max()
latest = filtered[filtered["mois"] == latest_month]
geojson_path = Path(os.environ.get("COMMUNES_GEOJSON_PATH", "data/reference/communes.geojson"))
if geojson_path.exists():
    try:
        st.caption(
            "Contours communaux : source geo.api.gouv.fr. Le GeoJSON fourni couvre "
            "les trois communes de démonstration ; remplacez-le par un contour complet "
            "pour vos données réelles."
        )
        boundaries = gpd.read_file(geojson_path)
        code_column = next(
            (column for column in ("code", "INSEE_COM", "code_commune") if column in boundaries),
            None,
        )
        if code_column is None:
            raise ValueError("Le GeoJSON doit contenir un champ code, INSEE_COM ou code_commune.")
        boundaries["code_commune"] = boundaries[code_column].astype(str).str.zfill(5)
        type_placeholders = ", ".join("?" for _ in selected_types)
        selected_codes = (
            filtered.loc[filtered["mois"] == latest_month, "code_commune"]
            .dropna()
            .unique()
            .tolist()
        )
        code_filter = ""
        parameters = [latest_month.date(), *selected_types]
        if selected_codes:
            code_placeholders = ", ".join("?" for _ in selected_codes)
            code_filter = f"and code_commune in ({code_placeholders})"
            parameters.extend(selected_codes)
        map_query = f"""
            with monthly as (
                select sale_id, code_commune, nom_commune, type_local, prix_m2
                from staging.stg_transactions
                where date_trunc('month', date_mutation) = ?
                  and type_local in ({type_placeholders})
                  {code_filter}
            ),
            quartiles as (
                select
                    code_commune,
                    type_local,
                    quantile_cont(prix_m2, 0.25) as q1,
                    quantile_cont(prix_m2, 0.75) as q3
                from monthly
                group by code_commune, type_local
            ),
            filtered_month as (
                select monthly.*
                from monthly
                join quartiles using (code_commune, type_local)
                where monthly.prix_m2
                    between quartiles.q1 - 1.5 * (quartiles.q3 - quartiles.q1)
                    and quartiles.q3 + 1.5 * (quartiles.q3 - quartiles.q1)
            ),
            eligible_types as (
                select code_commune, type_local
                from filtered_month
                group by code_commune, type_local
                having count(distinct sale_id) >= 5
            ),
            eligible_sales as (
                select filtered_month.*
                from filtered_month
                join eligible_types using (code_commune, type_local)
            )
            select
                code_commune,
                any_value(nom_commune) as nom_commune,
                median(prix_m2) as prix_m2_median,
                count(distinct sale_id) as nombre_ventes
            from eligible_sales
            group by code_commune
            having count(distinct sale_id) >= 5
        """
        with duckdb.connect(str(database), read_only=True) as connection:
            map_data = connection.execute(map_query, parameters).fetchdf()
        map_frame = boundaries.merge(map_data, on="code_commune", how="inner").to_crs(4326)
        min_longitude, min_latitude, max_longitude, max_latitude = map_frame.total_bounds
        span = max(max_longitude - min_longitude, (max_latitude - min_latitude) * 2, 0.1)
        zoom = min(12, max(4, math.log2(360 / span) - 0.6))
        price_range = map_frame["prix_m2_median"].max() - map_frame["prix_m2_median"].min()
        normalized_price = (
            (map_frame["prix_m2_median"] - map_frame["prix_m2_median"].min()) / price_range
            if price_range
            else pd.Series(0.5, index=map_frame.index)
        )
        map_frame["fill_color"] = [
            [int(50 + 190 * value), int(170 - 110 * value), 65, 180]
            for value in normalized_price
        ]
        map_points = pd.DataFrame(
            {
                "nom_commune": map_frame["nom_commune"],
                "prix_m2_median": map_frame["prix_m2_median"],
                "nombre_ventes": map_frame["nombre_ventes"],
                "longitude": map_frame.geometry.representative_point().x,
                "latitude": map_frame.geometry.representative_point().y,
                "fill_color": map_frame["fill_color"],
                "prix_m2_affiche": [
                    f"{value:,.0f}".replace(",", " ")
                    for value in map_frame["prix_m2_median"]
                ],
                "ventes_affichees": [
                    f"{int(value):,}".replace(",", " ")
                    for value in map_frame["nombre_ventes"]
                ],
            }
        )
        layer = pdk.Layer(
            "GeoJsonLayer",
            data=map_frame.__geo_interface__,
            pickable=False,
            stroked=True,
            filled=True,
            get_fill_color="properties.fill_color",
            get_line_color=[80, 80, 80],
            get_line_width=100,
            line_width_min_pixels=1,
        )
        marker_layer = pdk.Layer(
            "ScatterplotLayer",
            data=map_points,
            get_position="[longitude, latitude]",
            get_radius=5000,
            radius_min_pixels=8,
            radius_max_pixels=18,
            get_fill_color="fill_color",
            get_line_color=[255, 255, 255, 230],
            line_width_min_pixels=2,
            stroked=True,
            pickable=True,
            auto_highlight=True,
        )
        st.pydeck_chart(
            pdk.Deck(
                layers=[layer, marker_layer],
                initial_view_state=pdk.ViewState(
                    latitude=(min_latitude + max_latitude) / 2,
                    longitude=(min_longitude + max_longitude) / 2,
                    zoom=zoom,
                ),
                tooltip={
                    "text": "{nom_commune}\nPrix médian : {prix_m2_affiche} €/m²\n"
                    "Ventes : {ventes_affichees}"
                },
            )
        )
    except (ValueError, OSError, KeyError) as error:
        st.warning(f"Carte indisponible : {error}")
else:
    st.info(
        "Ajoutez les contours communaux GeoJSON dans "
        "data/reference/communes.geojson pour activer la carte."
    )

st.dataframe(
    latest[["nom_commune", "code_commune", "type_local", "prix_m2_median", "nombre_ventes"]]
    .sort_values("prix_m2_median", ascending=False),
    use_container_width=True,
    hide_index=True,
)
