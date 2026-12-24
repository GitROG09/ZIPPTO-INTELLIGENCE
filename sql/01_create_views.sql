CREATE OR REPLACE VIEW orders_cleaned AS
SELECT * FROM read_parquet('__PROJECT_ROOT__/data/processed/orders_cleaned.parquet');

CREATE OR REPLACE VIEW refunds_cleaned AS
SELECT * FROM read_parquet('__PROJECT_ROOT__/data/processed/refunds_cleaned.parquet');

CREATE OR REPLACE VIEW orders_delivered AS
SELECT * FROM read_parquet('__PROJECT_ROOT__/data/processed/orders_delivered.parquet');

CREATE OR REPLACE VIEW customers AS
SELECT * FROM read_csv_auto('__PROJECT_ROOT__/data/raw/customers.csv', header = true);

CREATE OR REPLACE VIEW stores AS
SELECT * FROM read_csv_auto('__PROJECT_ROOT__/data/raw/stores.csv', header = true);

CREATE OR REPLACE VIEW riders AS
SELECT * FROM read_csv_auto('__PROJECT_ROOT__/data/raw/riders.csv', header = true);

CREATE OR REPLACE VIEW experiment_assignments AS
SELECT * FROM read_csv_auto('__PROJECT_ROOT__/data/raw/experiment_assignment.csv', header = true);

CREATE OR REPLACE VIEW cost_rider_by_hour AS
SELECT * FROM read_csv_auto('__PROJECT_ROOT__/data/raw/cost_rider_by_hour.csv', header = true);

CREATE OR REPLACE VIEW cost_sheet AS
SELECT * FROM read_json_auto('__PROJECT_ROOT__/data/raw/cost_sheet.json');

CREATE OR REPLACE VIEW cleaning_audit AS
SELECT * FROM read_json_auto('__PROJECT_ROOT__/outputs/cleaning_audit.json');

CREATE OR REPLACE VIEW raw_orders AS
SELECT * FROM read_csv_auto(
    '__PROJECT_ROOT__/data/raw/orders.csv',
    header = true,
    all_varchar = true
);
