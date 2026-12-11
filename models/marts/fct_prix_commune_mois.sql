with monthly as (
    select
        code_commune,
        nom_commune,
        type_local,
        date_trunc('month', date_mutation)::date as mois,
        prix_m2,
        sale_id
    from {{ ref('stg_transactions') }}
),

quartiles as (
    select
        code_commune,
        type_local,
        mois,
        quantile_cont(prix_m2, 0.25) as q1,
        quantile_cont(prix_m2, 0.75) as q3
    from monthly
    group by code_commune, type_local, mois
),

filtered as (
    select monthly.*
    from monthly
    join quartiles using (code_commune, type_local, mois)
    where monthly.prix_m2 between q1 - 1.5 * (q3 - q1) and q3 + 1.5 * (q3 - q1)
)

select
    code_commune,
    any_value(nom_commune) as nom_commune,
    type_local,
    mois,
    median(prix_m2) as prix_m2_median,
    count(distinct sale_id) as nombre_ventes
from filtered
group by code_commune, type_local, mois
having count(distinct sale_id) >= 5
