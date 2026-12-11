# Analyse du marché immobilier résidentiel français

Pipeline d'analyse des ventes résidentielles DVF : ingestion avec Dagster,
nettoyage et dédoublonnage vers Parquet, indicateurs agrégés avec dbt et DuckDB,
puis exploration dans un dashboard Streamlit.

## Architecture

```text
CSV DVF -> Dagster -> transactions.parquet -> dbt / DuckDB -> Streamlit
```

- `src/immobilier/pipeline.py` nettoie les exports et regroupe les lots d'une
  mutation par commune.
- `data/processed/transactions.parquet` contient les mutations nettoyées.
- `models/` définit les vues de staging et les indicateurs mensuels par commune
  et type de logement.
- `dashboards/app.py` présente les résultats agrégés ; les mutations
  individuelles ne sont pas affichées.
- `data/reference/communes.geojson` contient les contours de démonstration de
  Paris, Bordeaux et Lyon.

Les CSV `data/raw/dvf/dvf_demo_*.csv` sont des données synthétiques destinées
aux essais, pas des ventes DVF réelles. Les données réelles, les fichiers
Parquet et la base DuckDB restent locaux. Les résultats par groupe comptant
moins de cinq mutations sont exclus.

## Démarrage local (Windows / PowerShell)

Prérequis : Python 3.11 ou plus récent.

À la racine du projet, créez l'environnement et installez les dépendances :

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env
```

Le fichier `.env` est facultatif pour la configuration par défaut. Pour créer
les données de démonstration et les indicateurs :

```powershell
dagster asset materialize -m immobilier.definitions --select transactions_dvf
dbt run --project-dir . --profiles-dir .
dbt test --project-dir . --profiles-dir .
```

Démarrez ensuite le dashboard :

```powershell
streamlit run dashboards/app.py
```

Ouvrez `http://localhost:8501`. Le dashboard et Dagster peuvent être lancés
séparément. Pour ouvrir l'interface Dagster dans un autre terminal :

```powershell
.\.venv\Scripts\Activate.ps1
dagster dev -m immobilier.definitions
```

L'interface Dagster est disponible sur `http://localhost:3000`. Vous pouvez
aussi y matérialiser l'asset `transactions_dvf` plutôt que d'utiliser la
commande CLI ci-dessus.

Pour lancer les tests Python :

```powershell
pytest
```

### Charger des exports DVF

Placez les fichiers CSV géolocalisés dans `data/raw/dvf/`. Chaque export doit
contenir au minimum les champs suivants (les intitulés usuels avec accents sont
normalisés) :

- `id_mutation`
- `date_mutation`
- `valeur_fonciere`
- `code_commune`
- `type_local`
- `surface_reelle_bati`

Le schéma des exports peut varier : vérifiez les noms de colonnes avant
l'ingestion. Le GeoJSON fourni ne couvre que les trois communes de démonstration ;
remplacez-le par des contours couvrant vos communes pour afficher d'autres
zones sur la carte.

## Démarrage avec Docker

Prérequis : Docker Desktop démarré et `docker compose` disponible.

Depuis la racine du projet :

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose run --rm dagster dagster asset materialize -m immobilier.definitions --select transactions_dvf
docker compose run --rm dagster dbt run --project-dir . --profiles-dir .
docker compose run --rm dagster dbt test --project-dir . --profiles-dir .
```

Le dashboard est disponible sur `http://localhost:8501` et Dagster sur
`http://localhost:3000`. Les services partagent le dossier local `data/`.
Arrêtez les services avec `docker compose down`.

## Modèles et qualité

- `staging.stg_transactions` lit le Parquet et écarte les valeurs non plausibles.
- `marts.fct_prix_commune_mois` calcule les indicateurs mensuels par commune et
  type de logement, après filtrage des valeurs aberrantes par IQR.
- Les tests dbt vérifient les clés et mesures dérivées ; `tests/` couvre
  notamment le nettoyage, le dédoublonnage multi-lots et l'écriture Parquet.

Le périmètre des données DVF géolocalisées utilisé par le projet est juillet
2020 à décembre 2025. Les données DPE ADEME, INSEE, IGN et BAN sont des pistes
d'enrichissement : leurs jointures ne sont pas encore intégrées. Le rapprochement
DPE est laissé à une étape ultérieure, après validation des champs et de la
qualité de correspondance.

## Évolutions envisagées

1. Valider les schémas DVF réels et ajouter des contrôles de fraîcheur,
   couverture et volumes.
2. Intégrer le DPE et mesurer la qualité du rapprochement avec DVF.
3. Enrichir les données avec les sources INSEE, IGN et BAN.
4. Explorer un modèle de prix et son suivi.
5. Ajouter un assistant text-to-SQL limité aux vues agrégées et aux requêtes en
   lecture seule.
