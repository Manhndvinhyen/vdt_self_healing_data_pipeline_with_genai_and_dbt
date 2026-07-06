# dbt fault taxonomy for LLM repair benchmark

This taxonomy contains 157 candidate faults for evaluating LLM-based dbt repair.
The source of truth is `fault_taxonomy.json`; this Markdown file is a readable
summary for review.

## Group summary

| Group | Count | Implementation mode |
|---|---:|---|
| SQL/model syntax | 10 | code scenario |
| Jinja/macro rendering | 7 | code scenario |
| macro/package integration | 8 | code/package scenario |
| ref/source dependency | 8 | code/config scenario |
| YAML/schema metadata | 7 | config scenario |
| dbt project/config | 10 | config scenario |
| incremental/snapshot detail | 10 | config/semantic scenario |
| model contract/schema stability | 8 | config/semantic scenario |
| schema drift/columns | 7 | data fault or config scenario |
| data quality tests | 10 | data fault |
| type/casting | 7 | data fault |
| normalization/cleaning | 7 | data fault |
| join/grain | 8 | code/semantic scenario |
| business/time logic | 18 | semantic scenario |
| performance/refactoring | 7 | code/static-analysis scenario |
| documentation/exposure/lineage | 5 | config/docs scenario |
| custom tests | 5 | code/config scenario |
| DuckDB-specific SQL | 6 | code/data scenario |
| ingestion/seed/source freshness | 9 | data/config/semantic scenario |
| **Total** | **157** |  |

## Key principle

`dbt validation pass` is necessary but not enough. A benchmark-correct repair
must also be consistent with the injected fault's ground truth and must not hide
the failure by weakening tests, editing source data, or hard-coding batch values.

## Fault groups

### SQL/model syntax

- `SQL_001`: Missing comma in SELECT list
- `SQL_002`: Unclosed parenthesis in expression
- `SQL_003`: Unclosed quote in string literal
- `SQL_004`: Invalid trailing comma before FROM
- `SQL_005`: Malformed CASE expression
- `SQL_006`: Invalid CTE separator or missing comma between CTEs
- `SQL_007`: Reserved keyword used without quoting
- `SQL_008`: Invalid SQL function name
- `SQL_009`: Invalid GROUP BY ordinal or expression
- `SQL_010`: Ambiguous column reference not qualified

### Jinja/macro rendering

- `JINJA_001`: Missing closing Jinja braces
- `JINJA_002`: Undefined Jinja variable
- `JINJA_003`: Macro called with wrong argument name
- `JINJA_004`: Macro missing required argument
- `JINJA_005`: Wrong adapter dispatch target
- `JINJA_006`: Invalid loop variable in Jinja block
- `JINJA_008`: Incorrect var() default type

### macro/package integration

- `MACRO_001`: Package macro called with deprecated argument
- `MACRO_002`: dbt_utils surrogate_key/signature mismatch
- `MACRO_003`: Package macro missing after package rename
- `MACRO_004`: Wrong namespace for package macro
- `MACRO_005`: Custom generic test macro returns invalid SQL
- `MACRO_006`: Macro returns relation name without adapter quoting
- `MACRO_007`: Adapter-specific macro lacks DuckDB implementation
- `MACRO_008`: Macro hides type conversion by casting everything to text

### ref/source dependency

- `DEP_001`: Wrong model name in ref()
- `DEP_002`: Wrong package-qualified ref()
- `DEP_003`: Wrong source name in source()
- `DEP_004`: Wrong source table name in source()
- `DEP_005`: Missing source declaration
- `DEP_006`: Wrong source database/schema config
- `DEP_007`: Disabled upstream model referenced downstream
- `DEP_008`: Cyclic model dependency

### YAML/schema metadata

- `YAML_001`: Malformed schema.yml indentation
- `YAML_002`: Invalid YAML list/map structure
- `YAML_003`: Test declared on missing column
- `YAML_004`: Accepted values test has wrong values key
- `YAML_005`: Relationships test points to wrong model
- `YAML_006`: Generic test has unsupported argument
- `YAML_008`: Wrong model version/latest_version declaration

### dbt project/config

- `CFG_001`: Malformed dbt_project.yml
- `CFG_002`: Wrong model path in dbt_project.yml
- `CFG_003`: Wrong materialization for model
- `CFG_004`: Incremental model missing unique_key
- `CFG_005`: Bad incremental predicate
- `CFG_006`: Bad snapshot unique_key
- `CFG_007`: Bad snapshot updated_at column
- `CFG_008`: Invalid seed column type config
- `CFG_009`: Wrong profile target or database path
- `CFG_010`: Invalid source freshness threshold

### incremental/snapshot detail

- `INCR_001`: Incremental filter uses wrong timestamp column
- `INCR_002`: Incremental predicate uses greater-than instead of greater-or-equal
- `INCR_003`: Incremental unique_key points to non-unique grain
- `INCR_004`: Incremental merge excludes updated columns
- `INCR_005`: Incremental model missing full-refresh compatibility
- `INCR_006`: Snapshot check_cols omits changing business column
- `INCR_007`: Snapshot strategy timestamp used with unstable updated_at
- `INCR_008`: Snapshot invalidates historical records with wrong unique key
- `INCR_009`: Incremental delete+insert strategy configured for unsupported adapter behavior
- `INCR_010`: Incremental model fails when target relation does not exist

### model contract/schema stability

- `CONTRACT_001`: Model contract missing required output column
- `CONTRACT_002`: Model contract output type mismatch
- `CONTRACT_003`: Model emits extra column while contract enforced
- `CONTRACT_004`: Column renamed in SQL but not schema contract
- `CONTRACT_005`: Downstream model depends on undocumented contract change
- `CONTRACT_006`: Contract allows text type after unsafe cast workaround
- `CONTRACT_007`: Model contract not updated after metric grain change
- `CONTRACT_008`: Seed column type conflicts with downstream contract

### schema drift/columns

- `SCHEMA_001`: Source column renamed
- `SCHEMA_002`: Required source column missing
- `SCHEMA_003`: Unexpected source column added and model uses select star
- `SCHEMA_004`: Column casing mismatch
- `SCHEMA_005`: Column semantic swapped with same type
- `SCHEMA_006`: Header delimiter or CSV parsing drift
- `SCHEMA_008`: Source declared column type no longer matches data

### data quality tests

- `DQ_001`: Primary key null
- `DQ_002`: Foreign key null where relationship is expected
- `DQ_003`: Duplicate primary key
- `DQ_004`: Duplicate natural key after normalization
- `DQ_005`: Invalid enum/status value
- `DQ_006`: Invalid payment or category value
- `DQ_007`: Orphan foreign key
- `DQ_008`: Multiple parent matches for one child key
- `DQ_009`: Negative amount where positive is required
- `DQ_010`: Future date where historical date is expected

### type/casting

- `TYPE_001`: Numeric string contains commas or currency symbol
- `TYPE_002`: Non-numeric value in integer column
- `TYPE_003`: Invalid date format
- `TYPE_004`: Mixed timestamp timezone format
- `TYPE_005`: Boolean encoded inconsistently
- `TYPE_006`: Decimal precision loss
- `TYPE_007`: Integer overflow or too-large id

### normalization/cleaning

- `NORM_001`: Empty string should be treated as null
- `NORM_002`: Whitespace-only value should be treated as null
- `NORM_003`: Null-like token such as N/A or unknown
- `NORM_004`: Casing mismatch in enum values
- `NORM_005`: Leading/trailing whitespace in enum values
- `NORM_006`: Unicode punctuation or accent normalization mismatch
- `NORM_007`: Phone/email/customer key normalization missing

### join/grain

- `JOIN_001`: Wrong join key selected
- `JOIN_002`: Missing join predicate causes cartesian product
- `JOIN_003`: Inner join drops valid child rows
- `JOIN_004`: Left join should be inner join for required dimension
- `JOIN_005`: Many-to-many join not pre-aggregated
- `JOIN_006`: Model grain changed by grouping on wrong columns
- `JOIN_007`: Missing deduplication before staging
- `JOIN_008`: Union branches have mismatched columns

### business/time logic

- `LOGIC_001`: Revenue excludes valid payment methods
- `LOGIC_002`: Refunds treated as positive revenue
- `LOGIC_003`: Order status filter includes canceled orders
- `LOGIC_004`: Wrong aggregation function such as count vs count distinct
- `LOGIC_005`: Wrong date truncation grain
- `LOGIC_006`: Timezone conversion missing
- `LOGIC_007`: Fiscal period offset wrong
- `LOGIC_008`: Late-arriving facts excluded incorrectly
- `LOGIC_009`: Window function partition key wrong
- `LOGIC_010`: Window function ordering wrong
- `LOGIC_011`: Cohort assignment uses order date instead of first order date
- `LOGIC_012`: Retention calculation counts orders instead of active customers
- `LOGIC_013`: SCD current record flag selects wrong effective row
- `LOGIC_014`: Revenue allocation double-counts split payments
- `LOGIC_015`: Refund window applied to order date instead of refund date
- `LOGIC_016`: Customer lifetime value excludes repeat purchases
- `LOGIC_017`: First-touch attribution incorrectly uses last-touch event
- `LOGIC_018`: Rolling-window metric includes current incomplete period

### performance/refactoring

- `PERF_001`: Model uses select star from wide upstream relation
- `PERF_002`: Filter predicate applied after expensive join
- `PERF_003`: Missing partition/date pruning filter
- `PERF_004`: Repeated subquery should be factored into CTE
- `PERF_005`: Non-deterministic function used in model output
- `PERF_006`: Unbounded cross join in mart model
- `PERF_007`: Ephemeral model expanded too many times

### documentation/exposure/lineage

- `DOC_001`: Exposure references missing model
- `DOC_002`: Metric or semantic model references renamed column
- `DOC_003`: Documentation block name does not match column docs reference
- `DOC_004`: Owner metadata missing for exposure
- `DOC_005`: Lineage hidden by disabled model config

### custom tests

- `TEST_001`: Singular test has stale column reference
- `TEST_002`: Singular test logic reversed
- `TEST_003`: Custom generic test returns passing rows instead of failing rows
- `TEST_004`: Custom test threshold configured with wrong unit
- `TEST_005`: Custom relationship test excludes nulls incorrectly

### DuckDB-specific SQL

- `DUCKDB_001`: DuckDB date_trunc unit argument quoted incorrectly
- `DUCKDB_002`: Timezone conversion uses unsupported syntax
- `DUCKDB_003`: Regex function uses non-DuckDB signature
- `DUCKDB_004`: String split/list extraction uses wrong index base
- `DUCKDB_005`: Struct/list field access syntax incompatible with DuckDB
- `DUCKDB_006`: try_cast needed instead of strict cast for dirty inputs

### ingestion/seed/source freshness

- `INGEST_001`: Incoming batch missing required file
- `INGEST_002`: Incoming CSV header misspelled
- `INGEST_003`: CSV delimiter changed
- `INGEST_004`: Quoted newline breaks CSV parsing
- `INGEST_005`: Duplicate batch ingested twice
- `INGEST_006`: Working raw not reset before ingest
- `INGEST_007`: Seed file not synchronized from working raw
- `INGEST_008`: Source freshness loaded_at field missing
- `INGEST_009`: Source freshness threshold too strict
