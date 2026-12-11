with source as (
    select * from read_parquet(
        '{{ env_var("PROCESSED_TRANSACTIONS_PATH", "data/processed/transactions.parquet") }}'
    )
),

valid as (
    select
        sale_id,
        cast(date_mutation as date) as date_mutation,
        code_commune,
        nom_commune,
        type_local,
        valeur_fonciere,
        surface_m2,
        prix_m2,
        nombre_pieces,
        longitude,
        latitude
    from source
    where valeur_fonciere between 1000 and 10000000
      and surface_m2 between 9 and 1000
      and prix_m2 between 100 and 50000
)

select * from valid
