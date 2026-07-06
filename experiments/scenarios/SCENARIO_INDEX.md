# Scenario Index

The 25 requested cases are represented by these scenario ids:

| # | Case | Scenario id |
|---|---|---|
| 1 | SQL syntax error in model | `C01_sql_syntax_model` |
| 2 | Wrong column name in model | `C02_wrong_column_name` |
| 3 | Wrong model name in `ref()` | `T01_wrong_ref_model` |
| 4 | Bad `source()` declaration | `C04_bad_source_declaration` |
| 5 | Malformed `schema.yml` | `C05_malformed_schema_yml` |
| 6 | YAML test points to missing column | `C06_test_missing_column` |
| 7 | `not_null` failure | `D01_null_customer_id` |
| 8 | `unique` failure | `D02_duplicate_customer_id` |
| 9 | `relationships` failure | `D04_broken_relationship_order_customer` |
| 10 | `accepted_values` failure | `D03_invalid_order_status` |
| 11 | Wrong data type | `C11_wrong_data_type` |
| 12 | Data cast failure | `C12_cast_failure` |
| 13 | Duplicate data in staging | `C13_duplicate_staging_data` |
| 14 | Null-like values not standardized | `C14_unstandardized_null_values` |
| 15 | Missing text normalization | `C15_text_normalization_missing` |
| 16 | Join fanout duplicates rows | `C16_join_fanout` |
| 17 | Inner join data loss | `C17_inner_join_data_loss` |
| 18 | Wrong model grain | `C18_wrong_model_grain` |
| 19 | Wrong metric logic | `C19_wrong_metric_logic` |
| 20 | Wrong time logic | `C20_wrong_time_logic` |
| 21 | Bad incremental config | `C21_bad_incremental_config` |
| 22 | Wrong materialization | `C22_wrong_materialization` |
| 23 | Bad snapshot config | `C23_bad_snapshot` |
| 24 | Source freshness failure | `C24_source_freshness_fail` |
| 25 | Bad `dbt_project.yml` config | `C25_bad_dbt_project_config` |

Historical scenario `S01_missing_column_order_date` is still retained as an extra missing-source-column case.
