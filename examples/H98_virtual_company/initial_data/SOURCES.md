# H98 data sources and transformations

## Order sample

Yijian Liu (2023), [Takeout Recommendation Dataset (TRD) from Meituan Takeout app, version 1.0](https://zenodo.org/records/8025855).
Zenodo, [doi:10.5281/zenodo.8025855](https://doi.org/10.5281/zenodo.8025855).
The source dataset is licensed under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).
Keep this credit and the change summary with the derived data.

The legacy H98 generator used the training inputs `orders_train.txt`,
`pois.txt` and `orders_poi_session.txt`. It selected a cohort, replaced
source users and merchants with local aliases, and assigned new order IDs.
The raw inputs and the mappings to source identifiers are excluded.

- **TRD平移** covers 7,990 sampled orders. The first three weeks of March 2021
  were shifted to September 14 through October 4, 2026. These rows retain
  time of day, price band and a pre-order view count when available.
- **仿真续写** covers 26,639 simulated orders on the other dates. The generator
  resampled by weekday, varied daily volume and perturbed times within each day.

Both groups use simulated amounts drawn within the price bands. The order
table uses integer fen, while the reconciliation reports use yuan.
A null `views` value indicates that a count was unavailable. Customer aliases
preserve repeated visits across orders. Treat them as pseudonymous data.

## Other business records

The company, employees, dates of birth, reporting lines, addresses under
`chengzhan.example`, merchants and expenses came from the legacy H98 templates.
Tickets, tasks, knowledge pages and chat messages were generated from the
same fictional business events. The shared files were calculated from this
fixed batch. The snapshot ends on December 11, 2026 and excludes later activity.

For this export, the legacy tables were split by application. Department names
were collected from the roster. References already present in the text were
made explicit in the `shop` field of expenses, `order` field of tickets,
`ticket` field of tasks and pages, and optional message references.
The shared files use LF line endings. No live service or account export is
required to read the data.
