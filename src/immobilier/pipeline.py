from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pandas as pd

ALIASES = {
    "id_mutation": ("id_mutation", "identifiant_mutation"),
    "id_local": ("id_local", "identifiant_local"),
    "date_mutation": ("date_mutation", "date_de_mutation"),
    "valeur_fonciere": ("valeur_fonciere", "valeur_fonciere_eur"),
    "code_commune": ("code_commune", "code_insee", "code_insee_commune"),
    "nom_commune": ("nom_commune", "commune"),
    "type_local": ("type_local", "libelle_type_local"),
    "surface_reelle_bati": ("surface_reelle_bati", "surface_batie"),
    "nombre_pieces_principales": ("nombre_pieces_principales", "nb_pieces"),
    "longitude": ("longitude", "lon"),
    "latitude": ("latitude", "lat"),
}
REQUIRED_COLUMNS = {
    "id_mutation",
    "date_mutation",
    "valeur_fonciere",
    "code_commune",
    "type_local",
    "surface_reelle_bati",
}
RESIDENTIAL_TYPES = {"maison", "appartement"}


def _normalize_name(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def normalize_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Map common DVF export headings to the pipeline's canonical column names."""
    normalized = frame.copy()
    normalized.columns = [_normalize_name(column) for column in normalized.columns]
    rename = {}
    for canonical, aliases in ALIASES.items():
        if canonical not in normalized.columns:
            match = next((alias for alias in aliases if alias in normalized.columns), None)
            if match:
                rename[match] = canonical
    return normalized.rename(columns=rename)


def _to_number(values: pd.Series) -> pd.Series:
    text = (
        values.astype("string")
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(text, errors="coerce")


def prepare_transactions(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Clean DVF rows and collapse multi-lot records to one row per mutation/commune."""
    if not frames:
        raise ValueError("Aucun fichier DVF CSV trouvé dans le répertoire source.")

    frame = pd.concat([normalize_columns(item) for item in frames], ignore_index=True)
    missing = sorted(REQUIRED_COLUMNS - set(frame.columns))
    if missing:
        raise ValueError(f"Colonnes DVF obligatoires absentes : {', '.join(missing)}")

    frame["id_mutation"] = frame["id_mutation"].astype("string").str.strip()
    frame["code_commune"] = frame["code_commune"].astype("string").str.strip().str.zfill(5)
    frame["type_local"] = frame["type_local"].astype("string").str.strip().str.lower()
    frame["date_mutation"] = pd.to_datetime(
        frame["date_mutation"], format="mixed", dayfirst=True, errors="coerce"
    )
    frame["valeur_fonciere"] = _to_number(frame["valeur_fonciere"])
    frame["surface_reelle_bati"] = _to_number(frame["surface_reelle_bati"])
    for column in ("nombre_pieces_principales", "longitude", "latitude"):
        if column in frame:
            frame[column] = _to_number(frame[column])
        else:
            frame[column] = pd.NA

    frame = frame[
        frame["type_local"].isin(RESIDENTIAL_TYPES)
        & frame["id_mutation"].notna()
        & frame["date_mutation"].notna()
        & frame["valeur_fonciere"].gt(0)
        & frame["surface_reelle_bati"].gt(0)
        & frame["code_commune"].notna()
    ].copy()

    row_signature = frame.astype("string").fillna("<NA>").agg("|".join, axis=1)
    if "id_local" in frame and frame["id_local"].notna().any():
        frame["_dedupe_key"] = frame["id_local"].astype("string")
        missing_local = frame["_dedupe_key"].isna()
        frame.loc[missing_local, "_dedupe_key"] = row_signature[missing_local]
    else:
        frame["_dedupe_key"] = row_signature

    frame = frame.drop_duplicates(
        subset=["id_mutation", "code_commune", "_dedupe_key"], keep="first"
    )
    grouping = ["id_mutation", "date_mutation", "code_commune"]
    grouped = frame.groupby(grouping, dropna=False, sort=False)

    def median_or_missing(values: pd.Series) -> float | None:
        return values.median() if values.notna().any() else None

    result = grouped.agg(
        valeur_fonciere=("valeur_fonciere", "max"),
        surface_m2=("surface_reelle_bati", "sum"),
        nom_commune=("nom_commune", "first")
        if "nom_commune" in frame
        else ("code_commune", "first"),
        type_local=(
            "type_local",
            lambda values: values.iloc[0] if values.nunique() == 1 else "mixte",
        ),
        nombre_pieces=("nombre_pieces_principales", "sum"),
        longitude=("longitude", median_or_missing),
        latitude=("latitude", median_or_missing),
    ).reset_index()
    result["prix_m2"] = result["valeur_fonciere"] / result["surface_m2"]
    result["sale_id"] = result.apply(
        lambda row: hashlib.sha256(
            f"{row.id_mutation}|{row.date_mutation.date()}|{row.code_commune}".encode()
        ).hexdigest(),
        axis=1,
    )
    result = result.rename(columns={"date_mutation": "date_mutation"})
    return result[
        [
            "sale_id",
            "id_mutation",
            "date_mutation",
            "code_commune",
            "nom_commune",
            "type_local",
            "valeur_fonciere",
            "surface_m2",
            "prix_m2",
            "nombre_pieces",
            "longitude",
            "latitude",
        ]
    ]


def _read_csv(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, sep=None, engine="python", dtype="string")
    except (OSError, pd.errors.ParserError, UnicodeDecodeError) as error:
        raise ValueError(f"Impossible de lire le fichier DVF {path.name}: {error}") from error


def ingest_dvf(source_dir: Path, output_path: Path) -> int:
    files = sorted(source_dir.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"Aucun fichier CSV DVF trouvé dans {source_dir}.")
    transactions = prepare_transactions([_read_csv(path) for path in files])
    if transactions.empty:
        raise ValueError("Aucune mutation résidentielle exploitable après nettoyage.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    transactions.to_parquet(output_path, index=False)
    return len(transactions)
