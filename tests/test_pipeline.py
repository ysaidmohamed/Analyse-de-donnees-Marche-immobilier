import pandas as pd
import pytest

from immobilier.pipeline import ingest_dvf, prepare_transactions


def test_prepare_transactions_collapses_multilot_sale_and_deduplicates():
    source = pd.DataFrame(
        {
            "ID mutation": ["m1", "m1", "m1", "m2"],
            "Date mutation": ["2024-01-15"] * 4,
            "Valeur fonciere": ["300000", "300000", "300000", "0"],
            "Code commune": ["75056", "75056", "75056", "75056"],
            "Type local": ["Appartement", "Appartement", "Appartement", "Maison"],
            "Surface reelle bati": ["50", "30", "30", "80"],
            "Nombre pieces principales": ["2", "1", "1", "4"],
            "ID local": ["lot-a", "lot-b", "lot-b", "lot-c"],
        }
    )

    result = prepare_transactions([source])

    assert len(result) == 1
    assert result.iloc[0]["surface_m2"] == 80
    assert result.iloc[0]["valeur_fonciere"] == 300000
    assert result.iloc[0]["prix_m2"] == 3750


def test_prepare_transactions_requires_dvf_columns():
    with pytest.raises(ValueError, match="Colonnes DVF obligatoires absentes"):
        prepare_transactions([pd.DataFrame({"id_mutation": ["m1"]})])


def test_prepare_transactions_preserves_distinct_lots_without_local_id():
    source = pd.DataFrame(
        {
            "id_mutation": ["m1", "m1"],
            "date_mutation": ["15/01/2024", "15/01/2024"],
            "valeur_fonciere": ["300000", "300000"],
            "code_commune": ["75056", "75056"],
            "type_local": ["Appartement", "Appartement"],
            "surface_reelle_bati": ["50", "50"],
            "nombre_pieces_principales": ["2", "2"],
            "lot1_numero": ["a", "b"],
        }
    )

    result = prepare_transactions([source])

    assert len(result) == 1
    assert result.iloc[0]["surface_m2"] == 100


def test_ingest_dvf_writes_parquet(tmp_path):
    source_dir = tmp_path / "dvf"
    source_dir.mkdir()
    source = pd.DataFrame(
        {
            "id_mutation": ["m1"],
            "date_mutation": ["15/01/2024"],
            "valeur_fonciere": ["300000"],
            "code_commune": ["75056"],
            "type_local": ["Appartement"],
            "surface_reelle_bati": ["60"],
            "id_local": ["lot-a"],
        }
    )
    source.to_csv(source_dir / "dvf.csv", sep=";", index=False)
    output_path = tmp_path / "processed" / "transactions.parquet"

    count = ingest_dvf(source_dir, output_path)

    assert count == 1
    result = pd.read_parquet(output_path)
    assert result.iloc[0]["prix_m2"] == 5000
